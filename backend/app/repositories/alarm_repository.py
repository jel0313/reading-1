"""
アラームの SQL。

アラームエンジン（app/services/alarm_engine.py）が使う「根本原因を探す」「下流を抑止する」再帰 CTE もここにある。
"""
from datetime import datetime

import asyncpg

from app.models.alarm import Alarm, AlarmEvent, AlarmFilter, AlarmSource, AlarmType, UpsertedAlarm
from app.repositories.sql_builder import Where

# 一覧・詳細で共通の SELECT。masked は「今」有効なマスクがあるかを毎回計算する（期限切れは自動で外れる）
ALARM_SELECT = """
    SELECT a.id, a.node_id, a.link_id, CASE WHEN a.node_id IS NULL THEN 'link' ELSE 'node' END AS source_type,
           COALESCE(n.hostname, l.name) AS source_name, s.code AS site_code, ar.code AS area_code, s.area_id, s.id AS site_id,
           a.alarm_type, t.description AS type_description, t.is_root_cause, a.severity, a.state, a.message, a.origin,
           a.first_seen_at, a.last_seen_at, a.occurrence_count, a.cleared_at, a.acknowledged_at,
           u.display_name AS acknowledged_by_name, a.suppressed_by,
           m.mask_id AS active_mask_id, (m.mask_id IS NOT NULL) AS masked,
           (SELECT COUNT(*) FROM alarms c WHERE c.suppressed_by = a.id AND c.state = 'active') AS child_count,
           severity_rank(a.severity) AS sev_rank
    FROM alarms a
    JOIN alarm_types t ON t.code = a.alarm_type
    LEFT JOIN nodes n ON n.id = a.node_id
    LEFT JOIN links l ON l.id = a.link_id
    JOIN nodes src ON src.id = COALESCE(a.node_id, l.a_node_id)      -- リンクは下流側ノードの局舎で表示
    JOIN sites s ON s.id = src.site_id
    JOIN areas ar ON ar.id = s.area_id
    LEFT JOIN users u ON u.id = a.acknowledged_by
    CROSS JOIN LATERAL (SELECT matching_mask(a.node_id, a.link_id, a.alarm_type, a.severity, now()) AS mask_id) m
"""


def source_key(node_id: int | None, link_id: int | None) -> str:
    """alarms.source_key（生成列）と同じ形: 'node:12' / 'link:5'。"""
    return f"node:{node_id}" if node_id else f"link:{link_id}"


# ---------------------------------------------------------------- 種別
async def find_type(conn: asyncpg.Connection, code: str) -> AlarmType | None:
    return AlarmType.from_optional(await conn.fetchrow(
        "SELECT code, description, source_type, default_severity, is_root_cause FROM alarm_types WHERE code = $1", code))


async def list_types(conn: asyncpg.Connection) -> list[AlarmType]:
    return AlarmType.from_records(await conn.fetch("SELECT * FROM alarm_types ORDER BY source_type, code"))


async def known_type_codes(conn: asyncpg.Connection, codes: list[str]) -> set[str]:
    return {r["code"] for r in await conn.fetch("SELECT code FROM alarm_types WHERE code = ANY($1::text[])", codes)}


# ---------------------------------------------------------------- 参照
def _where(f: AlarmFilter) -> Where:
    w = Where()
    if f.state:
        w.add("x.state = {}", f.state)
    if f.min_severity:
        w.add("x.sev_rank >= severity_rank({})", f.min_severity)
    if f.alarm_type:
        w.add("x.alarm_type = {}", f.alarm_type)
    if f.source_type:
        w.add("x.source_type = {}", f.source_type)
    if f.node_id:
        w.add("x.node_id = {}", f.node_id)
    if f.link_id:
        w.add("x.link_id = {}", f.link_id)
    if f.area_id:
        w.add("x.area_id = {}", f.area_id)
    if f.site_id:
        w.add("x.site_id = {}", f.site_id)
    if f.origin:
        w.add("x.origin = {}", f.origin)
    if not f.include_masked:
        w.add("NOT x.masked")
    if not f.include_suppressed:
        w.add("x.suppressed_by IS NULL")
    if f.unacked_only:
        w.add("x.acknowledged_at IS NULL")
    if f.since:
        w.add("x.first_seen_at >= {}", f.since)
    if f.q:
        w.add("x.source_name ILIKE {}", f"%{f.q}%")
    return w


async def find_by_id(conn: asyncpg.Connection, alarm_id: int) -> Alarm | None:
    return Alarm.from_optional(await conn.fetchrow(f"SELECT * FROM ({ALARM_SELECT}) x WHERE x.id = $1", alarm_id))


async def exists(conn: asyncpg.Connection, alarm_id: int) -> bool:
    return bool(await conn.fetchval("SELECT 1 FROM alarms WHERE id = $1", alarm_id))


async def list_page(conn: asyncpg.Connection, f: AlarmFilter, *, by_severity: bool,
                    after: tuple[int, datetime, int] | None, limit: int) -> list[Alarm]:
    """
    カーソル方式のページング。並び順は (重要度, 最終検知時刻, id) の降順。
    after=(重要度, 時刻, id) を渡すと、その行より後ろ（行値比較 (a, b, c) < (x, y, z)）を返す。
    by_severity=False（新しい順）のときは重要度の位置に 0 を置いて、同じ式で扱う。
    """
    w = _where(f)
    rank = "x.sev_rank" if by_severity else "0"
    if after:
        w.add(f"({rank}, x.last_seen_at, x.id) < ({{}}, {{}}, {{}})", after[0], after[1], after[2])
    lim = w.param(limit)
    rows = await conn.fetch(
        f"SELECT * FROM ({ALARM_SELECT}) x WHERE {w.sql} ORDER BY {rank} DESC, x.last_seen_at DESC, x.id DESC LIMIT {lim}",
        *w.params)
    return Alarm.from_records(rows)


async def list_for_export(conn: asyncpg.Connection, f: AlarmFilter, limit: int = 10000) -> list[Alarm]:
    w = _where(f)
    lim = w.param(limit)
    return Alarm.from_records(await conn.fetch(
        f"SELECT * FROM ({ALARM_SELECT}) x WHERE {w.sql} ORDER BY x.first_seen_at DESC LIMIT {lim}", *w.params))


async def list_children(conn: asyncpg.Connection, root_id: int, limit: int = 100) -> list[Alarm]:
    """このアラームを根本原因として抑止されている、発生中の派生アラーム。"""
    return Alarm.from_records(await conn.fetch(
        f"SELECT * FROM ({ALARM_SELECT}) x WHERE x.suppressed_by = $1 AND x.state = 'active' ORDER BY x.sev_rank DESC, x.id LIMIT $2",
        root_id, limit))


# ---------------------------------------------------------------- 履歴（追記だけ）
async def list_events(conn: asyncpg.Connection, alarm_id: int) -> list[AlarmEvent]:
    return AlarmEvent.from_records(await conn.fetch(
        """SELECT e.event, u.display_name AS actor_name, e.note, e.created_at FROM alarm_events e
           LEFT JOIN users u ON u.id = e.actor_id WHERE e.alarm_id = $1 ORDER BY e.created_at, e.id""", alarm_id))


async def add_event(conn: asyncpg.Connection, alarm_id: int, event: str, actor_id: int | None = None, note: str = "") -> None:
    await conn.execute("INSERT INTO alarm_events (alarm_id, event, actor_id, note) VALUES ($1, $2, $3, $4)",
                       alarm_id, event, actor_id, note)


async def add_events(conn: asyncpg.Connection, alarm_ids: list[int], event: str, actor_id: int | None) -> None:
    await conn.executemany("INSERT INTO alarm_events (alarm_id, event, actor_id) VALUES ($1, $2, $3)",
                           [(i, event, actor_id) for i in alarm_ids])


async def add_comment(conn: asyncpg.Connection, alarm_id: int, actor_id: int, note: str) -> AlarmEvent:
    """INSERT した行に利用者名を付けて返す（CTE の中で INSERT ... RETURNING）。"""
    return AlarmEvent.from_record(await conn.fetchrow(
        """WITH e AS (INSERT INTO alarm_events (alarm_id, event, actor_id, note) VALUES ($1, 'commented', $2, $3) RETURNING *)
           SELECT e.event, u.display_name AS actor_name, e.note, e.created_at FROM e LEFT JOIN users u ON u.id = e.actor_id""",
        alarm_id, actor_id, note))


# ---------------------------------------------------------------- 発生・復旧
async def find_active(conn: asyncpg.Connection, node_id: int | None, link_id: int | None,
                      alarm_type: str) -> tuple[int, str] | None:
    """この設備・種別で発生中のアラーム (id, 重要度)。"""
    row = await conn.fetchrow("SELECT id, severity FROM alarms WHERE source_key = $1 AND alarm_type = $2 AND state = 'active'",
                              source_key(node_id, link_id), alarm_type)
    return (row["id"], row["severity"]) if row else None


async def upsert_active(conn: asyncpg.Connection, *, node_id: int | None, link_id: int | None, alarm_type: str,
                        severity: str, message: str, origin: str, at: datetime) -> UpsertedAlarm:
    """
    同じ設備×種別の「発生中」があれば回数を +1、なければ新しく作る（1 文で）。
    ON CONFLICT の対象に「部分ユニークインデックス」を使うときは、WHERE 条件も同じものを書く。
    RETURNING (xmax = 0): PostgreSQL の内部列。新しく INSERT された行なら 0、UPDATE された行なら 0 以外
    """
    return UpsertedAlarm.from_record(await conn.fetchrow(
        """
        INSERT INTO alarms (node_id, link_id, alarm_type, severity, message, origin, first_seen_at, last_seen_at, mask_id)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $7, matching_mask($1, $2, $3, $4, $7))
        ON CONFLICT (source_key, alarm_type) WHERE state = 'active'
        DO UPDATE SET occurrence_count = alarms.occurrence_count + 1,
                      last_seen_at = GREATEST(alarms.last_seen_at, EXCLUDED.last_seen_at),
                      severity = EXCLUDED.severity,
                      message = EXCLUDED.message,
                      version = alarms.version + 1
        RETURNING id, node_id, link_id, mask_id, (xmax = 0) AS inserted
        """,
        node_id, link_id, alarm_type, severity, message, origin, at))


async def mark_cleared(conn: asyncpg.Connection, alarm_id: int, at: datetime) -> bool:
    """発生中なら復旧にする。すでに復旧済み・存在しなければ False。"""
    return await conn.fetchval(
        """UPDATE alarms SET state = 'cleared', cleared_at = $2, version = version + 1
           WHERE id = $1 AND state = 'active' RETURNING id""", alarm_id, at) is not None


async def set_suppressed_by(conn: asyncpg.Connection, alarm_id: int, root_id: int) -> None:
    await conn.execute("UPDATE alarms SET suppressed_by = $2 WHERE id = $1", alarm_id, root_id)


async def release_children(conn: asyncpg.Connection, root_id: int) -> list[AlarmSource]:
    """根本原因が復旧したので、抑止していた発生中アラームの抑止を外す。外したものを返す。"""
    return AlarmSource.from_records(await conn.fetch(
        "UPDATE alarms SET suppressed_by = NULL WHERE suppressed_by = $1 AND state = 'active' RETURNING id, node_id, link_id",
        root_id))


# ---------------------------------------------------------------- 根本原因の判定に使う SQL
async def node_reachability(conn: asyncpg.Connection, node_id: int) -> tuple[bool, bool]:
    """(ダウンしているか, コアまで届くか)。ビュー node_status（004_status_views.sql）から。"""
    row = await conn.fetchrow("SELECT is_down, upstream_ok FROM node_status WHERE node_id = $1", node_id)
    return row["is_down"], row["upstream_ok"]


async def link_ends(conn: asyncpg.Connection, link_id: int) -> tuple[int, int]:
    """(a 端ノード = 下流, z 端ノード = 上流)。"""
    row = await conn.fetchrow("SELECT a_node_id, z_node_id FROM links WHERE id = $1", link_id)
    return row["a_node_id"], row["z_node_id"]


async def find_upstream_root_cause(conn: asyncpg.Connection, *, start_node_id: int, include_start: bool,
                                   exclude_alarm_id: int) -> int | None:
    """
    上流へ再帰的にたどり、いちばん近い根本原因アラームを探す。
    CYCLE 句（PostgreSQL 14+）: 同じノードに戻ってきたら探索を打ち切る（ループ構成でも無限に回らない）
    """
    return await conn.fetchval(
        """
        WITH RECURSIVE up (node_id, depth, via_link) AS (
            SELECT $1::bigint, 0, NULL::bigint
            UNION ALL
            SELECT l.z_node_id, up.depth + 1, l.id
            FROM links l JOIN up ON l.a_node_id = up.node_id
            WHERE is_transport_link(l.link_type) AND up.depth < 30
        ) CYCLE node_id SET is_cycle USING path
        SELECT a.id
        FROM up
        JOIN alarms a ON a.state = 'active'
                     AND ((a.node_id = up.node_id AND (up.depth > 0 OR $2)) OR a.link_id = up.via_link)
        JOIN alarm_types t ON t.code = a.alarm_type AND t.is_root_cause
        WHERE NOT up.is_cycle AND a.id <> $3
        ORDER BY (a.suppressed_by IS NOT NULL), up.depth, a.first_seen_at   -- 「本当の」根本原因を優先
        LIMIT 1
        """,
        start_node_id, include_start, exclude_alarm_id)


async def suppress_downstream(conn: asyncpg.Connection, *, start_node_id: int, root_id: int) -> list[int]:
    """根本原因の下流で、すでに出ている（まだ抑止されていない）アラームをまとめて抑止する。抑止した ID を返す。"""
    rows = await conn.fetch(
        """
        WITH RECURSIVE down (node_id) AS (
            SELECT $1::bigint
            UNION
            SELECT l.a_node_id FROM links l JOIN down d ON l.z_node_id = d.node_id WHERE is_transport_link(l.link_type)
        )
        UPDATE alarms a SET suppressed_by = $2, version = a.version + 1
        WHERE a.state = 'active' AND a.suppressed_by IS NULL AND a.id <> $2
          AND (
                -- 下流ノードのアラーム（そのノードが実際に圏外になっている場合だけ）
                (a.node_id IN (SELECT node_id FROM down) AND a.node_id <> $1
                 AND a.node_id IN (SELECT node_id FROM node_status WHERE NOT upstream_ok))
                -- 上流側が落ちた/圏外になったリンクのアラーム
             OR (a.link_id IN (SELECT l.id FROM links l JOIN node_status s ON s.node_id = l.z_node_id
                               WHERE l.z_node_id IN (SELECT node_id FROM down) AND (s.is_down OR NOT s.upstream_ok)))
          )
        RETURNING a.id
        """,
        start_node_id, root_id)
    return [r["id"] for r in rows]


# ---------------------------------------------------------------- 確認（ACK）
async def acknowledge(conn: asyncpg.Connection, alarm_id: int, user_id: int) -> bool:
    return await conn.fetchval(
        """UPDATE alarms SET acknowledged_at = now(), acknowledged_by = $2, version = version + 1
           WHERE id = $1 AND acknowledged_at IS NULL RETURNING id""", alarm_id, user_id) is not None


async def unacknowledge(conn: asyncpg.Connection, alarm_id: int) -> bool:
    return await conn.fetchval(
        """UPDATE alarms SET acknowledged_at = NULL, acknowledged_by = NULL, version = version + 1
           WHERE id = $1 AND acknowledged_at IS NOT NULL RETURNING id""", alarm_id) is not None


async def acknowledge_many(conn: asyncpg.Connection, alarm_ids: list[int], user_id: int) -> list[int]:
    rows = await conn.fetch(
        """UPDATE alarms SET acknowledged_at = now(), acknowledged_by = $2, version = version + 1
           WHERE id = ANY($1::bigint[]) AND acknowledged_at IS NULL AND state = 'active' RETURNING id""",
        alarm_ids, user_id)
    return [r["id"] for r in rows]
