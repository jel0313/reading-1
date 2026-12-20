"""
観測データ（トラフィック・KPI）の業務ロジック。

【取り込み（収集装置 → このシステム）】
  ① 1 リクエストで最大 5000 件をまとめて受け取る（1 件ずつ送ると HTTP の往復だけで遅くなる）
  ② 存在しない設備の行は rejected に入れて除外（部分的な失敗を行ごとに返す）
  ③ まとめて登録。同じデータを再送しても重複しない（冪等）→ 収集装置は「タイムアウトしたら再送」してよい
  ④ その場でしきい値判定し、超えていればアラームを発報・下回れば自動復旧（同じリクエストの中で完結）
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import asyncpg

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra.metrics import SAMPLES_INGESTED
from app.models.telemetry import IngestResult, KpiPoint, KpiRow, Threshold, TopLink, TrafficRow, TrafficSeries
from app.repositories import link_repository, node_repository, telemetry_repository, threshold_repository
from app.schemas.telemetry import KpiSample, TrafficSample
from app.services import alarm_engine

BUCKETS = {"1m": timedelta(minutes=1), "5m": timedelta(minutes=5), "15m": timedelta(minutes=15),
           "1h": timedelta(hours=1), "1d": timedelta(days=1)}
# 復旧は「警告値の 90% を下回ったら」。発報と同じ値で復旧すると、値が境目を行き来するたびに
# 発報 → 復旧 → 発報 …を繰り返す（フラッピング）。少しずらして防ぐ（ヒステリシス）
CLEAR_RATIO = Decimal("0.9")


def _check_batch_size(n: int) -> None:
    limit = get_settings().max_ingest_batch
    if n > limit:
        raise AppError(ErrorCode.BATCH_TOO_LARGE, details=[{"max": limit, "given": n}])


def _dedupe(rows: list) -> list:
    """
    同じ (対象, 時刻) がバッチ内に 2 回あると、ON CONFLICT DO UPDATE は
    「同じ行を 1 文で 2 回更新できない」というエラーになる。後に来た方を採用して 1 件にまとめる。
    """
    return list({(r.link_id if isinstance(r, TrafficRow) else r.node_id, r.ts): r for r in rows}.values())


def _latest_per_target(rows: list, key: str) -> list:
    """しきい値判定は「各設備の、このバッチ内で最新のサンプル」だけで行う。"""
    latest: dict[int, object] = {}
    for r in rows:
        k = getattr(r, key)
        if k not in latest or r.ts > latest[k].ts:  # type: ignore[attr-defined]
            latest[k] = r
    return list(latest.values())


async def _evaluate(conn: asyncpg.Connection, rule: Threshold, value: Decimal | float | None, *, node_id: int | None,
                    link_id: int | None, label: str, at: datetime, result: IngestResult) -> None:
    if value is None:
        return
    v = Decimal(str(value))
    if v >= rule.warning:
        severity = "critical" if v >= rule.critical else "major"
        r = await alarm_engine.raise_alarm(
            conn, node_id=node_id, link_id=link_id, alarm_type=rule.alarm_type, severity=severity, origin="threshold",
            message=f"{label} = {v:.1f}（しきい値 警告 {rule.warning} / 重大 {rule.critical}）", observed_at=at, actor_id=None)
        if r.is_new:
            result.alarms_raised.append(r.alarm_id)
    elif v < rule.warning * CLEAR_RATIO:
        aid = await alarm_engine.clear_by_source(conn, node_id=node_id, link_id=link_id, alarm_type=rule.alarm_type,
                                                 actor_id=None, note=f"{label} = {v:.1f} に回復（自動復旧）", cleared_at=at)
        if aid:
            result.alarms_cleared.append(aid)


# ---------------------------------------------------------------- 取り込み
async def ingest_traffic(conn: asyncpg.Connection, samples: list[TrafficSample]) -> IngestResult:
    _check_batch_size(len(samples))
    links = await link_repository.find_capacities(
        conn, ids=[s.link_id for s in samples if s.link_id], names=[s.link_name for s in samples if s.link_name])
    by_name = {name: lid for lid, (name, _) in links.items()}

    rows: list[TrafficRow] = []
    rejected: list[dict] = []
    for i, s in enumerate(samples):
        lid = s.link_id if s.link_id in links else by_name.get(s.link_name or "")
        if lid is None:
            rejected.append({"index": i, "code": "LINK_NOT_FOUND", "link_id": s.link_id, "link_name": s.link_name})
            continue
        rows.append(TrafficRow(lid, s.ts, s.in_bps, s.out_bps, s.in_errors, s.out_errors, s.packets))
    rows = _dedupe(rows)
    result = IngestResult(accepted=len(rows), inserted=0, updated=0, rejected=rejected)
    if rows:
        async with conn.transaction():
            result.updated = await telemetry_repository.upsert_traffic(conn, rows)
            result.inserted = len(rows) - result.updated
            th = await threshold_repository.by_metric(conn)
            for r in _latest_per_target(rows, "link_id"):
                util = Decimal(max(r.in_bps, r.out_bps) * 100) / (links[r.link_id][1] * 1_000_000)
                await _evaluate(conn, th["link_utilization_pct"], util, node_id=None, link_id=r.link_id,
                                label="使用率(%)", at=r.ts, result=result)
                if r.packets:
                    ppm = Decimal((r.in_errors + r.out_errors) * 1_000_000) / r.packets
                    await _evaluate(conn, th["link_error_rate_ppm"], ppm, node_id=None, link_id=r.link_id,
                                    label="エラー率(ppm)", at=r.ts, result=result)
    SAMPLES_INGESTED.labels("traffic").inc(len(rows))
    return result


async def ingest_kpis(conn: asyncpg.Connection, samples: list[KpiSample]) -> IngestResult:
    _check_batch_size(len(samples))
    nodes = await node_repository.find_ids(
        conn, ids=[s.node_id for s in samples if s.node_id], hostnames=[s.hostname for s in samples if s.hostname])
    by_host = {h: i for i, h in nodes.items()}

    rows: list[KpiRow] = []
    rejected: list[dict] = []
    for i, s in enumerate(samples):
        nid = s.node_id if s.node_id in nodes else by_host.get(s.hostname or "")
        if nid is None:
            rejected.append({"index": i, "code": "NODE_NOT_FOUND", "node_id": s.node_id, "hostname": s.hostname})
            continue
        rows.append(KpiRow(nid, s.ts, s.cpu_pct, s.mem_pct, s.temperature_c, s.active_ues, s.prb_util_pct))
    rows = _dedupe(rows)
    result = IngestResult(accepted=len(rows), inserted=0, updated=0, rejected=rejected)
    if rows:
        async with conn.transaction():
            result.updated = await telemetry_repository.upsert_kpis(conn, rows)
            result.inserted = len(rows) - result.updated
            th = await threshold_repository.by_metric(conn)
            for r in _latest_per_target(rows, "node_id"):
                for metric, value, label in (("node_cpu_pct", r.cpu_pct, "CPU(%)"), ("node_mem_pct", r.mem_pct, "メモリ(%)"),
                                             ("node_temperature_c", r.temperature_c, "温度(℃)"),
                                             ("node_prb_util_pct", r.prb_util_pct, "PRB使用率(%)")):
                    await _evaluate(conn, th[metric], value, node_id=r.node_id, link_id=None, label=label, at=r.ts,
                                    result=result)
    SAMPLES_INGESTED.labels("node_kpi").inc(len(rows))
    return result


# ---------------------------------------------------------------- 参照
def _range(time_from: datetime | None, time_to: datetime | None, max_days: int = 31) -> tuple[datetime, datetime]:
    to = time_to or datetime.now(timezone.utc)
    frm = time_from or to - timedelta(hours=24)
    if frm >= to or to - frm > timedelta(days=max_days):
        raise AppError(ErrorCode.INVALID_TIME_RANGE, details=[{"max_days": max_days}])
    return frm, to


async def link_traffic(conn: asyncpg.Connection, link_id: int, time_from: datetime | None, time_to: datetime | None,
                       bucket: str) -> TrafficSeries:
    cap = await link_repository.capacity(conn, link_id)
    if cap is None:
        raise AppError(ErrorCode.LINK_NOT_FOUND)
    frm, to = _range(time_from, time_to)
    points = await telemetry_repository.traffic_series(conn, link_id, frm, to, BUCKETS[bucket], cap)
    summary = await telemetry_repository.traffic_summary(conn, link_id, frm, to)
    if summary.p95_bps is not None:
        summary.p95_utilization_pct = round(summary.p95_bps * 100 / (cap * 1_000_000), 2)
    return TrafficSeries(link_id=link_id, capacity_mbps=cap, bucket=bucket, points=points, summary=summary)


async def node_kpis(conn: asyncpg.Connection, node_id: int, time_from: datetime | None, time_to: datetime | None,
                    bucket: str) -> list[KpiPoint]:
    if not await node_repository.exists(conn, node_id):
        raise AppError(ErrorCode.NODE_NOT_FOUND)
    frm, to = _range(time_from, time_to)
    return await telemetry_repository.kpi_series(conn, node_id, frm, to, BUCKETS[bucket])


async def top_links(conn: asyncpg.Connection, minutes: int, limit: int, area_id: int | None) -> list[TopLink]:
    return await telemetry_repository.top_links(conn, minutes, limit, area_id)
