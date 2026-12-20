"""
アラームエンジン（このシステムの心臓部）。アラームの発報・復旧の「判断」だけを書き、SQL は alarm_repository に任せる。

【アラームが届いたときの流れ】（raise_alarm）

  EMS / しきい値判定 / オペレーター
        │  {node: TKY-GNB0001, type: NODE_DOWN, severity: critical}
        ▼
  ① 種別の検証       alarm_types に存在し、ノード用/リンク用が合っているか
  ② 重複の集約       同じ設備×同じ種別で「発生中」があれば、新しい行を作らず回数(occurrence_count)を +1
                     → INSERT ... ON CONFLICT（部分ユニークインデックス）で 1 文で行う
  ③ 障害マスク       工事などのマスクにかかっていれば mask_id を記録（画面には出さない）
  ④ 根本原因の抑止   上流で根本原因アラーム（装置ダウン・リンク断）が出ていて、
                     そのせいでこの設備が圏外になっているなら「派生アラーム」として suppressed_by に根本原因を記録
  ⑤ 逆方向の抑止     新しいアラームが根本原因なら、すでに出ている下流のアラームをまとめて抑止

  ※ オペレーターの画面には「マスクされておらず、抑止もされていない」アラームだけが出る
     → 集約局のルーターが 1 台落ちて、配下の基地局 100 台分のアラームが一斉に鳴る「アラームストーム」を防ぐ

【復旧したとき】（clear_alarm）
  根本原因が復旧したら、それに抑止されていたアラームの抑止を外し、別の根本原因がないか再判定する。

どの関数も、呼び出し側のトランザクションの中で使う（途中で失敗したら全部取り消すため）。
"""
from datetime import datetime, timezone

import asyncpg

from app.core.errors import AppError, ErrorCode
from app.infra.metrics import ALARMS_MASKED, ALARMS_RAISED, ALARMS_SUPPRESSED
from app.models.alarm import AlarmType, RaiseResult
from app.repositories import alarm_repository, link_repository, node_repository


async def resolve_source(conn: asyncpg.Connection, *, node_id: int | None = None, hostname: str | None = None,
                         link_id: int | None = None, link_name: str | None = None) -> tuple[int | None, int | None]:
    """ID でも名前でも設備を指定できるようにする（EMS は ID を知らないことが多い）。(node_id, link_id) を返す。"""
    if node_id or hostname:
        nid = await node_repository.find_id(conn, node_id=node_id, hostname=hostname)
        if nid is None:
            raise AppError(ErrorCode.NODE_NOT_FOUND, details=[{"node_id": node_id, "hostname": hostname}])
        return nid, None
    if link_id or link_name:
        lid = await link_repository.find_id(conn, link_id=link_id, name=link_name)
        if lid is None:
            raise AppError(ErrorCode.LINK_NOT_FOUND, details=[{"link_id": link_id, "link_name": link_name}])
        return None, lid
    raise AppError(ErrorCode.VALIDATION_ERROR, "node_id / hostname / link_id / link_name のいずれかを指定してください。")


async def _check_type(conn: asyncpg.Connection, alarm_type: str, node_id: int | None) -> AlarmType:
    t = await alarm_repository.find_type(conn, alarm_type)
    if t is None:
        raise AppError(ErrorCode.ALARM_TYPE_UNKNOWN, details=[{"alarm_type": alarm_type}])
    if (t.source_type == "node") != (node_id is not None):
        raise AppError(ErrorCode.ALARM_SOURCE_MISMATCH, details=[{"alarm_type": alarm_type, "expected_source": t.source_type}])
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
        _, upstream_ok = await alarm_repository.node_reachability(conn, node_id)
        if upstream_ok:
            return None              # コアまで届いている＝上流の障害とは無関係
        start, include_start = node_id, False
    else:
        _, z_node = await alarm_repository.link_ends(conn, link_id)
        is_down, upstream_ok = await alarm_repository.node_reachability(conn, z_node)
        if not is_down and upstream_ok:
            return None
        start, include_start = z_node, True
    return await alarm_repository.find_upstream_root_cause(conn, start_node_id=start, include_start=include_start,
                                                           exclude_alarm_id=alarm_id)


async def _suppress(conn: asyncpg.Connection, alarm_id: int, root_id: int) -> None:
    await alarm_repository.set_suppressed_by(conn, alarm_id, root_id)
    await alarm_repository.add_event(conn, alarm_id, "suppressed", note=f"根本原因アラーム #{root_id}")
    ALARMS_SUPPRESSED.inc()


async def _suppress_downstream(conn: asyncpg.Connection, root_id: int, node_id: int | None, link_id: int | None) -> None:
    """新しい根本原因アラームの下流で、すでに出ているアラームをまとめて抑止する。"""
    start = node_id if node_id is not None else (await alarm_repository.link_ends(conn, link_id))[0]
    for child_id in await alarm_repository.suppress_downstream(conn, start_node_id=start, root_id=root_id):
        await alarm_repository.add_event(conn, child_id, "suppressed", note=f"根本原因アラーム #{root_id}")
        ALARMS_SUPPRESSED.inc()


# ---------------------------------------------------------------- 発生
async def raise_alarm(conn: asyncpg.Connection, *, node_id: int | None, link_id: int | None, alarm_type: str,
                      severity: str | None, message: str, origin: str, observed_at: datetime | None,
                      actor_id: int | None) -> RaiseResult:
    t = await _check_type(conn, alarm_type, node_id)                                       # ①
    severity = severity or t.default_severity
    previous = await alarm_repository.find_active(conn, node_id, link_id, alarm_type)
    row = await alarm_repository.upsert_active(                                            # ② ③
        conn, node_id=node_id, link_id=link_id, alarm_type=alarm_type, severity=severity, message=message,
        origin=origin, at=observed_at or datetime.now(timezone.utc))

    if not row.inserted:                                                                   # 集約された
        await alarm_repository.add_event(conn, row.id, "repeated", actor_id)
        if previous and previous[1] != severity:
            await alarm_repository.add_event(conn, row.id, "severity_changed", actor_id, f"{previous[1]} → {severity}")
        return RaiseResult(row.id, is_new=False)

    await alarm_repository.add_event(conn, row.id, "raised", actor_id, message)
    ALARMS_RAISED.labels(alarm_type, severity, origin).inc()
    if row.mask_id:
        ALARMS_MASKED.inc()
    root_id = await find_root_cause(conn, row.id, node_id, link_id)                        # ④
    if root_id:
        await _suppress(conn, row.id, root_id)
    if t.is_root_cause:                                                                    # ⑤
        await _suppress_downstream(conn, row.id, node_id, link_id)
    return RaiseResult(row.id, is_new=True)


# ---------------------------------------------------------------- 復旧
async def clear_alarm(conn: asyncpg.Connection, alarm_id: int, *, actor_id: int | None, note: str = "",
                      cleared_at: datetime | None = None) -> None:
    if not await alarm_repository.mark_cleared(conn, alarm_id, cleared_at or datetime.now(timezone.utc)):
        exists = await alarm_repository.exists(conn, alarm_id)
        raise AppError(ErrorCode.ALARM_ALREADY_CLEARED if exists else ErrorCode.ALARM_NOT_FOUND)
    await alarm_repository.add_event(conn, alarm_id, "cleared", actor_id, note)

    # 根本原因が直った → 抑止していたアラームを解放し、まだ別の原因で圏外なら付け替える
    for child in await alarm_repository.release_children(conn, alarm_id):
        new_root = await find_root_cause(conn, child.id, child.node_id, child.link_id)
        if new_root:
            await alarm_repository.set_suppressed_by(conn, child.id, new_root)
        else:
            await alarm_repository.add_event(conn, child.id, "unsuppressed", note=f"根本原因 #{alarm_id} が復旧")


async def clear_by_source(conn: asyncpg.Connection, *, node_id: int | None, link_id: int | None, alarm_type: str,
                          actor_id: int | None, note: str = "", cleared_at: datetime | None = None) -> int | None:
    """設備＋種別で発生中のアラームを探して復旧させる（EMS からの復旧通知・しきい値の自動復旧）。"""
    active = await alarm_repository.find_active(conn, node_id, link_id, alarm_type)
    if active is None:
        return None
    await clear_alarm(conn, active[0], actor_id=actor_id, note=note, cleared_at=cleared_at)
    return active[0]
