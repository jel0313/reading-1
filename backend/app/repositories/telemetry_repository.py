"""観測データ（トラフィック・KPI）の SQL。表は月ごとのパーティション（003_monitoring.sql）。"""
from dataclasses import astuple
from datetime import datetime, timedelta

import asyncpg

from app.models.telemetry import KpiPoint, KpiRow, TopLink, TrafficPoint, TrafficRow, TrafficSummary


def _columns(rows: list) -> list[list]:
    """[(a, b), (c, d)] → [[a, c], [b, d]]: 行のリストを「列ごとの配列」にする（UNNEST に渡すため）。"""
    return [list(c) for c in zip(*(astuple(r) for r in rows), strict=True)]


# ---------------------------------------------------------------- 取り込み
async def upsert_traffic(conn: asyncpg.Connection, rows: list[TrafficRow]) -> int:
    """
    まとめて登録し、「もともと存在した（＝上書きした）件数」を返す。
    UNNEST: 7 本の配列を「7 列 × N 行」の表に展開して 1 回で INSERT する。
    ON CONFLICT DO UPDATE: 同じ (リンク, 時刻) を再送しても重複しない（冪等）。

    新規か上書きかの件数: 通常の表なら RETURNING (xmax = 0) で分かるが、
    パーティション表ではシステム列 xmax を RETURNING で読めない（エラーになる）。
    そこで同じ文の中で「INSERT 前から存在した件数」を数える。1 つの SQL 文の中の
    サブクエリはすべて「文の開始時点」のデータを見るので、INSERT の影響を受けない。
    """
    return await conn.fetchval(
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
        *_columns(rows))


async def upsert_kpis(conn: asyncpg.Connection, rows: list[KpiRow]) -> int:
    """upsert_traffic と同じ考え方。上書きした件数を返す。"""
    return await conn.fetchval(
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
        """,
        *_columns(rows))


# ---------------------------------------------------------------- 集計
async def traffic_series(conn: asyncpg.Connection, link_id: int, frm: datetime, to: datetime, bucket: timedelta,
                         capacity_mbps: int) -> list[TrafficPoint]:
    """
    date_bin: 時刻を指定間隔（5 分など）の箱に丸める。GROUP BY でバケットごとに集計する。
    パーティションのおかげで、期間に該当する月の表だけが読まれる（パーティションプルーニング）。
    asyncpg では interval 型のパラメーターに Python の timedelta を渡す。
    """
    return TrafficPoint.from_records(await conn.fetch(
        """
        SELECT date_bin($4::interval, ts, TIMESTAMPTZ '2000-01-01') AS t,
               AVG(in_bps)::bigint AS in_bps_avg, MAX(in_bps) AS in_bps_max,
               AVG(out_bps)::bigint AS out_bps_avg, MAX(out_bps) AS out_bps_max,
               ROUND(MAX(GREATEST(in_bps, out_bps)) * 100.0 / ($5 * 1000000.0), 2)::float AS utilization_max_pct,
               SUM(in_errors + out_errors)::bigint AS errors, COUNT(*) AS samples
        FROM traffic_samples
        WHERE link_id = $1 AND ts >= $2 AND ts < $3
        GROUP BY 1 ORDER BY 1
        """, link_id, frm, to, bucket, capacity_mbps))


async def traffic_summary(conn: asyncpg.Connection, link_id: int, frm: datetime, to: datetime) -> TrafficSummary:
    """95 パーセンタイル: 上位 5% の瞬間的なピークを除いた「実質的な最大値」。回線の増速判断や課金に使われる。"""
    return TrafficSummary.from_record(await conn.fetchrow(
        """
        SELECT COUNT(*) AS samples,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY GREATEST(in_bps, out_bps))::bigint AS p95_bps,
               MAX(GREATEST(in_bps, out_bps)) AS max_bps,
               AVG(GREATEST(in_bps, out_bps))::bigint AS avg_bps
        FROM traffic_samples WHERE link_id = $1 AND ts >= $2 AND ts < $3
        """, link_id, frm, to))


async def kpi_series(conn: asyncpg.Connection, node_id: int, frm: datetime, to: datetime, bucket: timedelta) -> list[KpiPoint]:
    return KpiPoint.from_records(await conn.fetch(
        """
        SELECT date_bin($4::interval, ts, TIMESTAMPTZ '2000-01-01') AS t,
               ROUND(AVG(cpu_pct), 2)::float AS cpu_pct, ROUND(AVG(mem_pct), 2)::float AS mem_pct,
               ROUND(MAX(temperature_c), 2)::float AS temperature_c, MAX(active_ues) AS active_ues,
               ROUND(AVG(prb_util_pct), 2)::float AS prb_util_pct
        FROM node_kpi_samples WHERE node_id = $1 AND ts >= $2 AND ts < $3
        GROUP BY 1 ORDER BY 1
        """, node_id, frm, to, bucket))


async def top_links(conn: asyncpg.Connection, minutes: int, limit: int, area_id: int | None) -> list[TopLink]:
    """直近 N 分の平均使用率が高いリンクのランキング（輻輳の早期発見）。"""
    return TopLink.from_records(await conn.fetch(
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
        """, minutes, limit, area_id))
