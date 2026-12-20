"""
トラフィック・KPI の観測 API。

【取り込み（収集装置 → このシステム）】
  POST /telemetry/traffic     リンクのトラフィック（in/out bps・エラー数）
  POST /telemetry/node-kpis   ノードの KPI（CPU・メモリ・温度・接続端末数・PRB 使用率）

  ① 1 リクエストで最大 5000 件をまとめて受け取る（1 件ずつ送ると HTTP の往復だけで遅くなる）
  ② UNNEST で配列を表に展開し、1 回の INSERT で全件登録
  ③ ON CONFLICT (link_id, ts) DO UPDATE → 同じデータを再送しても重複しない（冪等）
     収集装置は「タイムアウトしたら再送」してよい
  ④ その場でしきい値判定し、超えていればアラームを発報・下回れば自動復旧（同じリクエストの中で完結）
  ⑤ 結果（登録件数・拒否した行・発報/復旧したアラーム）をレスポンスで返す

【参照（画面 → このシステム）】
  GET /links/{id}/traffic?from=...&to=...&bucket=5m   時系列（バケットごとの平均・最大）＋ 95 パーセンタイル
  GET /nodes/{id}/kpis?...                            KPI の時系列
  GET /telemetry/top-links?minutes=15                 輻輳しているリンクのランキング
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field, model_validator

from app.api.deps import Conn, Reader, TelemetryIngest, limit_by_actor
from app.api.schemas import InputModel, errors
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra.metrics import SAMPLES_INGESTED
from app.modules.alarms import engine

router = APIRouter(tags=["telemetry"])
Id = Annotated[int, Path(ge=1)]
Bucket = Literal["1m", "5m", "15m", "1h", "1d"]
# asyncpg では interval 型のパラメーターに Python の timedelta を渡す（文字列 "5 minutes" は受け付けない）
BUCKETS = {"1m": timedelta(minutes=1), "5m": timedelta(minutes=5), "15m": timedelta(minutes=15),
           "1h": timedelta(hours=1), "1d": timedelta(days=1)}
# 復旧は「警告値の 90% を下回ったら」。発報と同じ値で復旧すると、値が境目を行き来するたびに
# 発報 → 復旧 → 発報 …を繰り返す（フラッピング）。少しずらして防ぐ（ヒステリシス）
CLEAR_RATIO = Decimal("0.9")


# ---------------------------------------------------------------- スキーマ
class TrafficSample(InputModel):
    link_id: int | None = Field(default=None, ge=1)
    link_name: str | None = Field(default=None, max_length=120)
    ts: datetime
    in_bps: int = Field(ge=0)
    out_bps: int = Field(ge=0)
    in_errors: int = Field(default=0, ge=0)
    out_errors: int = Field(default=0, ge=0)
    packets: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check(self) -> "TrafficSample":
        if (self.link_id is None) == (self.link_name is None):
            raise ValueError("link_id か link_name のどちらか一方を指定してください。")
        if self.ts.tzinfo is None:
            raise ValueError("ts はタイムゾーン付きで指定してください（例: 2026-12-20T10:00:00Z）。")
        return self


class TrafficBatch(InputModel):
    samples: list[TrafficSample] = Field(min_length=1)


class KpiSample(InputModel):
    node_id: int | None = Field(default=None, ge=1)
    hostname: str | None = Field(default=None, max_length=30)
    ts: datetime
    cpu_pct: Decimal | None = Field(default=None, ge=0, le=100)
    mem_pct: Decimal | None = Field(default=None, ge=0, le=100)
    temperature_c: Decimal | None = Field(default=None, ge=-50, le=150)
    active_ues: int | None = Field(default=None, ge=0)
    prb_util_pct: Decimal | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def check(self) -> "KpiSample":
        if (self.node_id is None) == (self.hostname is None):
            raise ValueError("node_id か hostname のどちらか一方を指定してください。")
        if self.ts.tzinfo is None:
            raise ValueError("ts はタイムゾーン付きで指定してください。")
        return self


class KpiBatch(InputModel):
    samples: list[KpiSample] = Field(min_length=1)


class IngestResult(BaseModel):
    accepted: int
    inserted: int
    updated: int            # 同じ (対象, 時刻) の再送で上書きされた件数
    rejected: list[dict]    # 受け付けなかった行（存在しない設備など）
    alarms_raised: list[int]
    alarms_cleared: list[int]


class SeriesPoint(BaseModel):
    t: datetime
    in_bps_avg: int
    in_bps_max: int
    out_bps_avg: int
    out_bps_max: int
    utilization_max_pct: float
    errors: int
    samples: int            # バケット内のサンプル数。少ない＝収集が抜けている（グラフの「欠け」の判断に使う）


class TrafficSeries(BaseModel):
    link_id: int
    capacity_mbps: int
    bucket: str
    points: list[SeriesPoint]
    summary: dict


class KpiPoint(BaseModel):
    t: datetime
    cpu_pct: float | None
    mem_pct: float | None
    temperature_c: float | None
    active_ues: int | None
    prb_util_pct: float | None


# ---------------------------------------------------------------- しきい値判定
async def _thresholds(conn: asyncpg.Connection) -> dict[str, asyncpg.Record]:
    return {r["metric"]: r for r in await conn.fetch("SELECT metric, alarm_type, warning, critical FROM threshold_rules")}


async def _evaluate(conn: asyncpg.Connection, rule: asyncpg.Record, value: Decimal | float | None, *, node_id: int | None,
                    link_id: int | None, label: str, at: datetime, raised: list[int], cleared: list[int]) -> None:
    if value is None:
        return
    v = Decimal(str(value))
    if v >= rule["warning"]:
        severity = "critical" if v >= rule["critical"] else "major"
        aid, new = await engine.raise_alarm(
            conn, node_id=node_id, link_id=link_id, alarm_type=rule["alarm_type"], severity=severity, origin="threshold",
            message=f"{label} = {v:.1f}（しきい値 警告 {rule['warning']} / 重大 {rule['critical']}）", observed_at=at, actor_id=None)
        if new:
            raised.append(aid)
    elif v < rule["warning"] * CLEAR_RATIO:
        aid = await engine.clear_by_source(conn, node_id=node_id, link_id=link_id, alarm_type=rule["alarm_type"],
                                           actor_id=None, note=f"{label} = {v:.1f} に回復（自動復旧）", cleared_at=at)
        if aid:
            cleared.append(aid)


def _check_batch_size(n: int) -> None:
    limit = get_settings().max_ingest_batch
    if n > limit:
        raise AppError(ErrorCode.BATCH_TOO_LARGE, details=[{"max": limit, "given": n}])


# ---------------------------------------------------------------- 取り込み
def _dedupe(rows: list[tuple]) -> list[tuple]:
    """
    同じ (対象, 時刻) がバッチ内に 2 回あると、ON CONFLICT DO UPDATE は
    「同じ行を 1 文で 2 回更新できない」というエラーになる。後に来た方を採用して 1 件にまとめる。
    """
    return list({(r[0], r[1]): r for r in rows}.values())


@router.post("/telemetry/traffic", response_model=IngestResult,
             dependencies=[Depends(limit_by_actor("ingest", 600, 60))], responses=errors(401, 403, 413, 422))
async def ingest_traffic(data: TrafficBatch, _: TelemetryIngest, conn: Conn):
    _check_batch_size(len(data.samples))
    names = {s.link_name for s in data.samples if s.link_name}
    ids = {s.link_id for s in data.samples if s.link_id}
    links = {r["id"]: r for r in await conn.fetch(
        "SELECT id, name, capacity_mbps FROM links WHERE id = ANY($1::bigint[]) OR name = ANY($2::text[])", list(ids), list(names))}
    by_name = {r["name"]: r["id"] for r in links.values()}

    rows, rejected = [], []
    for i, s in enumerate(data.samples):
        lid = s.link_id if s.link_id in links else by_name.get(s.link_name or "")
        if lid is None:
            rejected.append({"index": i, "code": "LINK_NOT_FOUND", "link_id": s.link_id, "link_name": s.link_name})
            continue
        rows.append((lid, s.ts, s.in_bps, s.out_bps, s.in_errors, s.out_errors, s.packets))

    raised: list[int] = []
    cleared: list[int] = []
    inserted = 0
    rows = _dedupe(rows)
    if rows:
        cols = list(zip(*rows, strict=True))
        async with conn.transaction():
            # UNNEST: 7 本の配列を「7 列 × N 行」の表に展開して 1 回で INSERT する。
            # 「新規か上書きか」の件数: 通常の表なら RETURNING (xmax = 0) で分かるが、
            # パーティション表ではシステム列 xmax を RETURNING で読めない（エラーになる）。
            # そこで同じ文の中で「INSERT 前から存在した件数」を数える。1 つの SQL 文の中の
            # サブクエリはすべて「文の開始時点」のデータを見るので、INSERT の影響を受けない。
            existed = await conn.fetchval(
                """
                WITH input AS (
                    SELECT * FROM UNNEST($1::bigint[], $2::timestamptz[], $3::bigint[], $4::bigint[], $5::int[], $6::int[], $7::bigint[])
                        AS u(link_id, ts, in_bps, out_bps, in_errors, out_errors, packets)
                ), ins AS (
                    INSERT INTO traffic_samples (link_id, ts, in_bps, out_bps, in_errors, out_errors, packets)
                    SELECT * FROM input
                    ON CONFLICT (link_id, ts) DO UPDATE
                        SET in_bps = EXCLUDED.in_bps, out_bps = EXCLUDED.out_bps, in_errors = EXCLUDED.in_errors,
                            out_errors = EXCLUDED.out_errors, packets = EXCLUDED.packets
                    RETURNING 1
                )
                SELECT COUNT(*) FROM input i
                WHERE EXISTS (SELECT 1 FROM traffic_samples t WHERE t.link_id = i.link_id AND t.ts = i.ts)
                  AND (SELECT COUNT(*) FROM ins) >= 0   -- ins を必ず実行させるための参照
                """,
                *[list(c) for c in cols])
            inserted = len(rows) - existed
            # しきい値判定は「各リンクの、このバッチ内で最新のサンプル」だけで行う
            th = await _thresholds(conn)
            latest: dict[int, tuple] = {}
            for r in rows:
                if r[0] not in latest or r[1] > latest[r[0]][1]:
                    latest[r[0]] = r
            for lid, ts, in_bps, out_bps, in_err, out_err, packets in latest.values():
                cap_bps = links[lid]["capacity_mbps"] * 1_000_000
                util = Decimal(max(in_bps, out_bps) * 100) / cap_bps
                await _evaluate(conn, th["link_utilization_pct"], util, node_id=None, link_id=lid, label="使用率(%)",
                                at=ts, raised=raised, cleared=cleared)
                if packets:
                    ppm = Decimal((in_err + out_err) * 1_000_000) / packets
                    await _evaluate(conn, th["link_error_rate_ppm"], ppm, node_id=None, link_id=lid, label="エラー率(ppm)",
                                    at=ts, raised=raised, cleared=cleared)
    SAMPLES_INGESTED.labels("traffic").inc(len(rows))
    return IngestResult(accepted=len(rows), inserted=inserted, updated=len(rows) - inserted, rejected=rejected,
                        alarms_raised=raised, alarms_cleared=cleared)


@router.post("/telemetry/node-kpis", response_model=IngestResult,
             dependencies=[Depends(limit_by_actor("ingest", 600, 60))], responses=errors(401, 403, 413, 422))
async def ingest_kpis(data: KpiBatch, _: TelemetryIngest, conn: Conn):
    _check_batch_size(len(data.samples))
    nodes = {r["id"]: r["hostname"] for r in await conn.fetch(
        "SELECT id, hostname FROM nodes WHERE id = ANY($1::bigint[]) OR hostname = ANY($2::text[])",
        [s.node_id for s in data.samples if s.node_id], [s.hostname for s in data.samples if s.hostname])}
    by_host = {h: i for i, h in nodes.items()}
    rows, rejected = [], []
    for i, s in enumerate(data.samples):
        nid = s.node_id if s.node_id in nodes else by_host.get(s.hostname or "")
        if nid is None:
            rejected.append({"index": i, "code": "NODE_NOT_FOUND", "node_id": s.node_id, "hostname": s.hostname})
            continue
        rows.append((nid, s.ts, s.cpu_pct, s.mem_pct, s.temperature_c, s.active_ues, s.prb_util_pct))
    raised: list[int] = []
    cleared: list[int] = []
    inserted = 0
    rows = _dedupe(rows)
    if rows:
        cols = [list(c) for c in zip(*rows, strict=True)]
        async with conn.transaction():
            existed = await conn.fetchval(     # 件数の数え方は ingest_traffic と同じ
                """
                WITH input AS (
                    SELECT * FROM UNNEST($1::bigint[], $2::timestamptz[], $3::numeric[], $4::numeric[], $5::numeric[], $6::int[], $7::numeric[])
                        AS u(node_id, ts, cpu_pct, mem_pct, temperature_c, active_ues, prb_util_pct)
                ), ins AS (
                    INSERT INTO node_kpi_samples (node_id, ts, cpu_pct, mem_pct, temperature_c, active_ues, prb_util_pct)
                    SELECT * FROM input
                    ON CONFLICT (node_id, ts) DO UPDATE
                        SET cpu_pct = EXCLUDED.cpu_pct, mem_pct = EXCLUDED.mem_pct, temperature_c = EXCLUDED.temperature_c,
                            active_ues = EXCLUDED.active_ues, prb_util_pct = EXCLUDED.prb_util_pct
                    RETURNING 1
                )
                SELECT COUNT(*) FROM input i
                WHERE EXISTS (SELECT 1 FROM node_kpi_samples k WHERE k.node_id = i.node_id AND k.ts = i.ts)
                  AND (SELECT COUNT(*) FROM ins) >= 0
                """, *cols)
            inserted = len(rows) - existed
            th = await _thresholds(conn)
            latest: dict[int, tuple] = {}
            for r in rows:
                if r[0] not in latest or r[1] > latest[r[0]][1]:
                    latest[r[0]] = r
            for nid, ts, cpu, mem, temp, _ues, prb in latest.values():
                for metric, value, label in (("node_cpu_pct", cpu, "CPU(%)"), ("node_mem_pct", mem, "メモリ(%)"),
                                             ("node_temperature_c", temp, "温度(℃)"), ("node_prb_util_pct", prb, "PRB使用率(%)")):
                    await _evaluate(conn, th[metric], value, node_id=nid, link_id=None, label=label, at=ts,
                                    raised=raised, cleared=cleared)
    SAMPLES_INGESTED.labels("node_kpi").inc(len(rows))
    return IngestResult(accepted=len(rows), inserted=inserted, updated=len(rows) - inserted, rejected=rejected,
                        alarms_raised=raised, alarms_cleared=cleared)


# ---------------------------------------------------------------- 参照
def _range(time_from: datetime | None, time_to: datetime | None, max_days: int = 31) -> tuple[datetime, datetime]:
    to = time_to or datetime.now(timezone.utc)
    frm = time_from or to - timedelta(hours=24)
    if frm >= to or to - frm > timedelta(days=max_days):
        raise AppError(ErrorCode.INVALID_TIME_RANGE, details=[{"max_days": max_days}])
    return frm, to


@router.get("/links/{link_id}/traffic", response_model=TrafficSeries, responses=errors(404, 422))
async def link_traffic(link_id: Id, _: Reader, conn: Conn,
                       time_from: Annotated[datetime | None, Query(alias="from")] = None,
                       time_to: Annotated[datetime | None, Query(alias="to")] = None,
                       bucket: Bucket = "5m"):
    cap = await conn.fetchval("SELECT capacity_mbps FROM links WHERE id = $1", link_id)
    if cap is None:
        raise AppError(ErrorCode.LINK_NOT_FOUND)
    frm, to = _range(time_from, time_to)
    # date_bin: 時刻を指定間隔（5 分など）の箱に丸める。GROUP BY でバケットごとに集計する
    # パーティションのおかげで、期間に該当する月の表だけが読まれる（パーティションプルーニング）
    points = await conn.fetch(
        """
        SELECT date_bin($4::interval, ts, TIMESTAMPTZ '2000-01-01') AS t,
               AVG(in_bps)::bigint AS in_bps_avg, MAX(in_bps) AS in_bps_max,
               AVG(out_bps)::bigint AS out_bps_avg, MAX(out_bps) AS out_bps_max,
               ROUND(MAX(GREATEST(in_bps, out_bps)) * 100.0 / ($5 * 1000000.0), 2)::float AS utilization_max_pct,
               SUM(in_errors + out_errors)::bigint AS errors, COUNT(*) AS samples
        FROM traffic_samples
        WHERE link_id = $1 AND ts >= $2 AND ts < $3
        GROUP BY 1 ORDER BY 1
        """, link_id, frm, to, BUCKETS[bucket], cap)
    # 95 パーセンタイル: 上位 5% の瞬間的なピークを除いた「実質的な最大値」。回線の増速判断や課金に使われる
    summary = await conn.fetchrow(
        """
        SELECT COUNT(*) AS samples,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY GREATEST(in_bps, out_bps))::bigint AS p95_bps,
               MAX(GREATEST(in_bps, out_bps)) AS max_bps,
               AVG(GREATEST(in_bps, out_bps))::bigint AS avg_bps
        FROM traffic_samples WHERE link_id = $1 AND ts >= $2 AND ts < $3
        """, link_id, frm, to)
    s = dict(summary)
    s["p95_utilization_pct"] = round(s["p95_bps"] * 100 / (cap * 1_000_000), 2) if s["p95_bps"] is not None else None
    return {"link_id": link_id, "capacity_mbps": cap, "bucket": bucket, "points": [dict(p) for p in points], "summary": s}


@router.get("/nodes/{node_id}/kpis", response_model=list[KpiPoint], responses=errors(404, 422))
async def node_kpis(node_id: Id, _: Reader, conn: Conn,
                    time_from: Annotated[datetime | None, Query(alias="from")] = None,
                    time_to: Annotated[datetime | None, Query(alias="to")] = None,
                    bucket: Bucket = "5m"):
    if not await conn.fetchval("SELECT 1 FROM nodes WHERE id = $1", node_id):
        raise AppError(ErrorCode.NODE_NOT_FOUND)
    frm, to = _range(time_from, time_to)
    rows = await conn.fetch(
        """
        SELECT date_bin($4::interval, ts, TIMESTAMPTZ '2000-01-01') AS t,
               ROUND(AVG(cpu_pct), 2)::float AS cpu_pct, ROUND(AVG(mem_pct), 2)::float AS mem_pct,
               ROUND(MAX(temperature_c), 2)::float AS temperature_c, MAX(active_ues) AS active_ues,
               ROUND(AVG(prb_util_pct), 2)::float AS prb_util_pct
        FROM node_kpi_samples WHERE node_id = $1 AND ts >= $2 AND ts < $3
        GROUP BY 1 ORDER BY 1
        """, node_id, frm, to, BUCKETS[bucket])
    return [dict(r) for r in rows]


class TopLink(BaseModel):
    link_id: int
    name: str
    link_type: str
    capacity_mbps: int
    avg_utilization_pct: float
    max_utilization_pct: float
    errors: int


@router.get("/telemetry/top-links", response_model=list[TopLink])
async def top_links(_: Reader, conn: Conn, minutes: Annotated[int, Query(ge=5, le=1440)] = 15,
                    limit: Annotated[int, Query(ge=1, le=100)] = 10, area_id: Annotated[int | None, Query(ge=1)] = None):
    """直近 N 分の平均使用率が高いリンクのランキング（輻輳の早期発見）。"""
    rows = await conn.fetch(
        """
        SELECT l.id AS link_id, l.name, l.link_type, l.capacity_mbps,
               ROUND(AVG(GREATEST(t.in_bps, t.out_bps)) * 100.0 / (l.capacity_mbps * 1000000.0), 2)::float AS avg_utilization_pct,
               ROUND(MAX(GREATEST(t.in_bps, t.out_bps)) * 100.0 / (l.capacity_mbps * 1000000.0), 2)::float AS max_utilization_pct,
               SUM(t.in_errors + t.out_errors)::bigint AS errors
        FROM traffic_samples t
        JOIN links l ON l.id = t.link_id
        JOIN nodes n ON n.id = l.a_node_id JOIN sites s ON s.id = n.site_id
        WHERE t.ts >= now() - make_interval(mins => $1) AND ($3::bigint IS NULL OR s.area_id = $3)
        GROUP BY l.id
        ORDER BY avg_utilization_pct DESC
        LIMIT $2
        """, minutes, limit, area_id)
    return [dict(r) for r in rows]
