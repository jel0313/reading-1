"""
アラームエンジン（このシステムの心臓部）。

【アラームが届いたときの流れ】（raise_alarm）

  EMS / しきい値判定 / オペレーター
        │  POST /alarms {node: TKY-GNB0001, type: NODE_DOWN, severity: critical}
        ▼
  ① 種別の検証       alarm_types に存在し、ノード用/リンク用が合っているか
  ② 重複の集約       同じ設備×同じ種別で「発生中」があれば、新しい行を作らず回数(occurrence_count)を +1
                     → INSERT ... ON CONFLICT（部分ユニークインデックス）で 1 文で行う
                     → 新規なら 201 Created、重複なら 200 OK を返す
  ③ 障害マスク       工事などのマスクにかかっていれば mask_id を記録（画面には出さない）
  ④ 根本原因の抑止   上流で根本原因アラーム（装置ダウン・リンク断）が出ていて、
                     そのせいでこの設備が圏外になっているなら「派生アラーム」として suppressed_by に根本原因を記録
  ⑤ 逆方向の抑止     新しいアラームが根本原因なら、すでに出ている下流のアラームをまとめて抑止

  ※ オペレーターの画面には「マスクされておらず、抑止もされていない」アラームだけが出る
     → 集約局のルーターが 1 台落ちて、配下の基地局 100 台分のアラームが一斉に鳴る「アラームストーム」を防ぐ

【復旧したとき】（clear_alarm）
  根本原因が復旧したら、それに抑止されていたアラームの抑止を外し、別の根本原因がないか再判定する。
"""
from datetime import datetime, timezone

import asyncpg

from app.core.errors import AppError, ErrorCode
from app.infra.metrics import ALARMS_MASKED, ALARMS_RAISED, ALARMS_SUPPRESSED


async def add_event(conn: asyncpg.Connection, alarm_id: int, event: str, actor_id: int | None = None, note: str = "") -> None:
    await conn.execute("INSERT INTO alarm_events (alarm_id, event, actor_id, note) VALUES ($1, $2, $3, $4)",
                       alarm_id, event, actor_id, note)


async def resolve_source(conn: asyncpg.Connection, *, node_id: int | None = None, hostname: str | None = None,
                         link_id: int | None = None, link_name: str | None = None) -> tuple[int | None, int | None]:
    """ID でも名前でも設備を指定できるようにする（EMS は ID を知らないことが多い）。"""
    if node_id or hostname:
        nid = await conn.fetchval("SELECT id FROM nodes WHERE id = $1 OR hostname = $2", node_id, hostname)
        if nid is None:
            raise AppError(ErrorCode.NODE_NOT_FOUND, details=[{"node_id": node_id, "hostname": hostname}])
        return nid, None
    if link_id or link_name:
        lid = await conn.fetchval("SELECT id FROM links WHERE id = $1 OR name = $2", link_id, link_name)
        if lid is None:
            raise AppError(ErrorCode.LINK_NOT_FOUND, details=[{"link_id": link_id, "link_name": link_name}])
        return None, lid
    raise AppError(ErrorCode.VALIDATION_ERROR, "node_id / hostname / link_id / link_name のいずれかを指定してください。")


async def _check_type(conn: asyncpg.Connection, alarm_type: str, node_id: int | None) -> asyncpg.Record:
    t = await conn.fetchrow("SELECT code, source_type, default_severity, is_root_cause FROM alarm_types WHERE code = $1", alarm_type)
    if t is None:
        raise AppError(ErrorCode.ALARM_TYPE_UNKNOWN, details=[{"alarm_type": alarm_type}])
    if (t["source_type"] == "node") != (node_id is not None):
        raise AppError(ErrorCode.ALARM_SOURCE_MISMATCH, details=[{"alarm_type": alarm_type, "expected_source": t["source_type"]}])
    return t


# ---------------------------------------------------------------- 根本原因の判定
async def find_root_cause(conn: asyncpg.Connection, alarm_id: int, node_id: int | None, link_id: int | None) -> int | None:
    """
    このアラームが「上流の障害による派生」なら、根本原因のアラーム ID を返す。

    派生とみなす条件（冗長構成を考慮するため、node_status ビューの到達可能性で判定）:
      ノードのアラーム : そのノードの上流がすべて切れている（upstream_ok = false）
      リンクのアラーム : 上流側(z)のノードがダウン、または z の上流がすべて切れている
    """
    if node_id is not None:
        start, include_start = node_id, False
        ok = await conn.fetchval("SELECT upstream_ok FROM node_status WHERE node_id = $1", node_id)
        if ok:
            return None
    else:
        start = await conn.fetchval("SELECT z_node_id FROM links WHERE id = $1", link_id)
        include_start = True
        st = await conn.fetchrow("SELECT is_down, upstream_ok FROM node_status WHERE node_id = $1", start)
        if not st["is_down"] and st["upstream_ok"]:
            return None
    # 上流へ再帰的にたどり、いちばん近い根本原因アラームを探す。
    # CYCLE 句（PostgreSQL 14+）: 同じノードに戻ってきたら探索を打ち切る（ループ構成でも無限に回らない）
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
        start, include_start, alarm_id,
    )


async def _suppress_downstream(conn: asyncpg.Connection, root: asyncpg.Record) -> int:
    """新しい根本原因アラームの下流で、すでに出ているアラームをまとめて抑止する。"""
    start = root["node_id"] or await conn.fetchval("SELECT a_node_id FROM links WHERE id = $1", root["link_id"])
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
        start, root["id"],
    )
    for r in rows:
        await add_event(conn, r["id"], "suppressed", note=f"根本原因アラーム #{root['id']}")
    ALARMS_SUPPRESSED.inc(len(rows))
    return len(rows)


# ---------------------------------------------------------------- 発生
async def raise_alarm(conn: asyncpg.Connection, *, node_id: int | None, link_id: int | None, alarm_type: str,
                      severity: str | None, message: str, origin: str, observed_at: datetime | None,
                      actor_id: int | None) -> tuple[int, bool]:
    """(アラーム ID, 新規作成されたか) を返す。必ずトランザクションの中で呼ぶ。"""
    t = await _check_type(conn, alarm_type, node_id)
    severity = severity or t["default_severity"]
    at = observed_at or datetime.now(timezone.utc)
    prev_severity = await conn.fetchval(
        "SELECT severity FROM alarms WHERE source_key = $1 AND alarm_type = $2 AND state = 'active'",
        f"node:{node_id}" if node_id else f"link:{link_id}", alarm_type)

    # ON CONFLICT の対象に「部分ユニークインデックス」を使うときは、WHERE 条件も同じものを書く。
    # RETURNING (xmax = 0): PostgreSQL の内部列。新しく INSERT された行なら 0、UPDATE された行なら 0 以外
    row = await conn.fetchrow(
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
        node_id, link_id, alarm_type, severity, message, origin, at,
    )
    alarm_id, inserted = row["id"], row["inserted"]
    if not inserted:
        await add_event(conn, alarm_id, "repeated", actor_id)
        if prev_severity and prev_severity != severity:
            await add_event(conn, alarm_id, "severity_changed", actor_id, f"{prev_severity} → {severity}")
        return alarm_id, False

    await add_event(conn, alarm_id, "raised", actor_id, message)
    ALARMS_RAISED.labels(alarm_type, severity, origin).inc()
    if row["mask_id"]:
        ALARMS_MASKED.inc()
    root_id = await find_root_cause(conn, alarm_id, node_id, link_id)
    if root_id:
        await conn.execute("UPDATE alarms SET suppressed_by = $2 WHERE id = $1", alarm_id, root_id)
        await add_event(conn, alarm_id, "suppressed", note=f"根本原因アラーム #{root_id}")
        ALARMS_SUPPRESSED.inc()
    if t["is_root_cause"]:
        await _suppress_downstream(conn, row)
    return alarm_id, True


# ---------------------------------------------------------------- 復旧
async def clear_alarm(conn: asyncpg.Connection, alarm_id: int, *, actor_id: int | None, note: str = "",
                      cleared_at: datetime | None = None) -> None:
    """必ずトランザクションの中で呼ぶ。"""
    updated = await conn.fetchval(
        """UPDATE alarms SET state = 'cleared', cleared_at = $2, version = version + 1
           WHERE id = $1 AND state = 'active' RETURNING id""",
        alarm_id, cleared_at or datetime.now(timezone.utc))
    if updated is None:
        exists = await conn.fetchval("SELECT 1 FROM alarms WHERE id = $1", alarm_id)
        raise AppError(ErrorCode.ALARM_ALREADY_CLEARED if exists else ErrorCode.ALARM_NOT_FOUND)
    await add_event(conn, alarm_id, "cleared", actor_id, note)

    # 根本原因が直った → 抑止していたアラームを解放し、まだ別の原因で圏外なら付け替える
    children = await conn.fetch(
        "UPDATE alarms SET suppressed_by = NULL WHERE suppressed_by = $1 AND state = 'active' RETURNING id, node_id, link_id",
        alarm_id)
    for c in children:
        new_root = await find_root_cause(conn, c["id"], c["node_id"], c["link_id"])
        if new_root:
            await conn.execute("UPDATE alarms SET suppressed_by = $2 WHERE id = $1", c["id"], new_root)
        else:
            await add_event(conn, c["id"], "unsuppressed", note=f"根本原因 #{alarm_id} が復旧")


async def clear_by_source(conn: asyncpg.Connection, *, node_id: int | None, link_id: int | None, alarm_type: str,
                          actor_id: int | None, note: str = "", cleared_at: datetime | None = None) -> int | None:
    """設備＋種別で発生中のアラームを探して復旧させる（EMS からの復旧通知・しきい値の自動復旧）。"""
    alarm_id = await conn.fetchval(
        "SELECT id FROM alarms WHERE source_key = $1 AND alarm_type = $2 AND state = 'active'",
        f"node:{node_id}" if node_id else f"link:{link_id}", alarm_type)
    if alarm_id is not None:
        await clear_alarm(conn, alarm_id, actor_id=actor_id, note=note, cleared_at=cleared_at)
    return alarm_id
