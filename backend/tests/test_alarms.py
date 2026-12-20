"""
アラームのテスト: 集約・根本原因の抑止（冗長構成を考慮）・稼働状態・オペレーター操作・障害マスク。
ネットワーク構成は conftest.py の図を参照。
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.db.pool import get_pool
from tests.conftest import build_topo, make_api_key, make_user, raise_alarm

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _state(client, h, node_id: int) -> str:
    return (await client.get(f"/api/v1/nodes/{node_id}", headers=h)).json()["oper_state"]


async def test_raise_dedupe_and_events(client):
    t = await build_topo(client)
    op = await make_user(client, "operator")
    r1 = await raise_alarm(client, op, hostname="TKY-GNB0001", alarm_type="SYNC_LOSS", message="GPS lost")
    assert r1.status_code == 201 and r1.headers["location"] == f"/api/v1/alarms/{r1.json()['id']}"
    r2 = await raise_alarm(client, op, node_id=t.nodes["GNB0001"], alarm_type="SYNC_LOSS", severity="critical")
    assert r2.status_code == 200  # 同じ設備×種別の発生中アラームに集約（新しい行は作らない）
    a = r2.json()
    assert a["id"] == r1.json()["id"] and a["occurrence_count"] == 2 and a["severity"] == "critical"
    detail = (await client.get(f"/api/v1/alarms/{a['id']}", headers=op)).json()
    assert [e["event"] for e in detail["events"]] == ["raised", "repeated", "severity_changed"]
    assert detail["origin"] == "manual" and detail["site_code"] == "TKY-BS0001"


async def test_alarm_validation(client):
    t = await build_topo(client)
    op = await make_user(client, "operator")
    assert (await raise_alarm(client, op, hostname="TKY-GNB0001", alarm_type="ALIENS")).json()["error"]["code"] == "ALARM_TYPE_UNKNOWN"
    r = await raise_alarm(client, op, hostname="TKY-GNB0001", alarm_type="LINK_DOWN")
    assert r.json()["error"]["code"] == "ALARM_SOURCE_MISMATCH"  # LINK_DOWN はリンク用
    assert (await raise_alarm(client, op, hostname="TKY-XXX0001", alarm_type="NODE_DOWN")).json()["error"]["code"] == "NODE_NOT_FOUND"
    r = await raise_alarm(client, op, hostname="TKY-GNB0001", link_id=t.links["GNB0001>AGR01"], alarm_type="NODE_DOWN")
    assert r.status_code == 422  # 両方指定は不可
    viewer = await make_user(client, "viewer")
    assert (await raise_alarm(client, viewer, hostname="TKY-GNB0001", alarm_type="NODE_DOWN")).status_code == 403


async def test_root_cause_suppression_with_redundancy(client):
    """AGR01 がダウン → 配下の GNB0001 は派生として抑止。GNB0002 は AGR02 経由で生きているので抑止しない。"""
    t = await build_topo(client)
    ems = await make_api_key(client, ["alarm:ingest", "read"])
    root = (await raise_alarm(client, ems, hostname="TKY-AGR01", alarm_type="NODE_DOWN")).json()
    assert root["origin"] == "ems" and root["suppressed_by"] is None

    gnb1 = (await raise_alarm(client, ems, hostname="TKY-GNB0001", alarm_type="NODE_DOWN")).json()
    gnb2 = (await raise_alarm(client, ems, hostname="TKY-GNB0002", alarm_type="CELL_OUTAGE")).json()
    link = (await raise_alarm(client, ems, link_id=t.links["GNB0001>AGR01"], alarm_type="LINK_DOWN")).json()
    assert gnb1["suppressed_by"] == root["id"]
    assert gnb2["suppressed_by"] is None  # 冗長経路あり → 独立した障害として扱う
    assert link["suppressed_by"] == root["id"]

    # 稼働状態: 根本はダウン、配下は圏外、冗長構成の GNB0002 は degraded（自分の critical アラームのため）
    assert await _state(client, ems, t.nodes["AGR01"]) == "down"
    assert await _state(client, ems, t.nodes["RU0001"]) == "unreachable"   # 3 段下（CU → DU → RU）まで伝わる
    assert await _state(client, ems, t.nodes["GNB0002"]) == "degraded"

    # 既定の一覧は「対応が必要なもの」だけ（派生アラームは出ない）
    ids = {a["id"] for a in (await client.get("/api/v1/alarms", headers=ems)).json()["items"]}
    assert ids == {root["id"], gnb2["id"]}
    detail = (await client.get(f"/api/v1/alarms/{root['id']}", headers=ems)).json()
    assert detail["child_count"] == 2 and {c["id"] for c in detail["children"]} == {gnb1["id"], link["id"]}

    # 根本原因が復旧 → 抑止が外れ、残ったアラームで根本原因を「付け直す」。
    # GNB0001 の上りリンク断はまだ続いているので、GNB0001 のアラームは今度はリンク断の派生になる。
    op = await make_user(client, "operator")
    r = await client.post(f"/api/v1/alarms/{root['id']}/clear", headers=op, json={"note": "装置再起動で復旧"})
    assert r.json()["state"] == "cleared"
    lk = (await client.get(f"/api/v1/alarms/{link['id']}", headers=op)).json()
    assert lk["suppressed_by"] is None and lk["events"][-1]["event"] == "unsuppressed"
    g = (await client.get(f"/api/v1/alarms/{gnb1['id']}", headers=op)).json()
    assert g["suppressed_by"] == link["id"]
    assert await _state(client, op, t.nodes["RU0001"]) == "up"
    assert await _state(client, op, t.nodes["GNB0001"]) == "down"   # 自分の NODE_DOWN があるので「圏外」より「ダウン」が優先
    # リンクも復旧 → GNB0001 自身の NODE_DOWN が独立した障害として見えるようになる
    await client.post(f"/api/v1/alarms/{link['id']}/clear", headers=op, json={})
    g = (await client.get(f"/api/v1/alarms/{gnb1['id']}", headers=op)).json()
    assert g["suppressed_by"] is None and g["events"][-1]["event"] == "unsuppressed"


async def test_root_raised_after_children_suppresses_them(client):
    """配下のアラームが先に届き、あとから根本原因が届くケース（実際によく起きる）。"""
    t = await build_topo(client)
    op = await make_user(client, "operator")
    du = (await raise_alarm(client, op, hostname="TKY-DU0001", alarm_type="NODE_DOWN")).json()
    assert du["suppressed_by"] is None
    cu_link = (await raise_alarm(client, op, link_id=t.links["CU01>AGR01"], alarm_type="LINK_DOWN")).json()
    assert cu_link["suppressed_by"] is None
    du = (await client.get(f"/api/v1/alarms/{du['id']}", headers=op)).json()
    assert du["suppressed_by"] == cu_link["id"]  # CU01 の上流リンク断が根本原因
    root = (await raise_alarm(client, op, hostname="TKY-CR01", alarm_type="POWER_FAILURE")).json()
    # CR01 の電源断で AGR01/AGR02 も圏外 → 既存の根本原因（リンク断）はより上流の CR01 に付け替わらないが、
    # 新しく来る派生は「本当の根本原因（抑止されていない方）」に付く
    gnb2 = (await raise_alarm(client, op, hostname="TKY-GNB0002", alarm_type="NODE_DOWN")).json()
    assert gnb2["suppressed_by"] == root["id"]


async def test_operator_actions(client):
    await build_topo(client)
    op = await make_user(client, "operator")
    ids = [(await raise_alarm(client, op, hostname=h, alarm_type="FAN_FAILURE")).json()["id"]
           for h in ("TKY-GNB0001", "TKY-GNB0002", "TKY-CR01")]
    r = await client.post(f"/api/v1/alarms/{ids[0]}/ack", headers=op)
    assert r.json()["acknowledged_by_name"] == "Operator"
    assert (await client.post("/api/v1/alarms/ack", headers=op, json={"ids": ids})).json() == {"acknowledged": 2}
    unacked = (await client.get("/api/v1/alarms", headers=op, params={"unacked_only": True})).json()["items"]
    assert unacked == []
    await client.post(f"/api/v1/alarms/{ids[1]}/unack", headers=op)
    c = await client.post(f"/api/v1/alarms/{ids[1]}/comments", headers=op, json={"note": "現地作業員を手配"})
    assert c.status_code == 201 and c.json()["actor_name"] == "Operator"
    await client.post(f"/api/v1/alarms/{ids[2]}/clear", headers=op, json={})
    r = await client.post(f"/api/v1/alarms/{ids[2]}/clear", headers=op, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "ALARM_ALREADY_CLEARED"
    # 復旧後に同じアラームが来たら、新しい行として起票される（履歴は残る）
    again = await raise_alarm(client, op, hostname="TKY-CR01", alarm_type="FAN_FAILURE")
    assert again.status_code == 201 and again.json()["id"] != ids[2]
    hist = (await client.get("/api/v1/alarms", headers=op, params={"state": "cleared"})).json()["items"]
    assert [a["id"] for a in hist] == [ids[2]]
    csv_text = (await client.get("/api/v1/alarms/export.csv", headers=op)).text
    assert csv_text.lstrip("\ufeff").splitlines()[0].startswith("id,severity") and "TKY-GNB0002" in csv_text


async def test_clear_by_source_and_batch(client):
    await build_topo(client)
    ems = await make_api_key(client, ["alarm:ingest", "read"])
    r = await client.post("/api/v1/alarms/batch", headers=ems, json={"events": [
        {"hostname": "TKY-GNB0001", "alarm_type": "TEMPERATURE_HIGH"},
        {"hostname": "TKY-GNB0001", "alarm_type": "TEMPERATURE_HIGH"},
        {"hostname": "TKY-NOPE0001", "alarm_type": "TEMPERATURE_HIGH"},
        {"action": "clear", "hostname": "TKY-GNB0001", "alarm_type": "TEMPERATURE_HIGH"},
        {"action": "clear", "hostname": "TKY-GNB0001", "alarm_type": "FAN_FAILURE"}]})
    assert r.status_code == 207
    assert [x["status"] for x in r.json()["results"]] == [201, 200, 404, 200, 404]
    r = await client.post("/api/v1/alarms/clear", headers=ems, json={"hostname": "TKY-GNB0001", "alarm_type": "TEMPERATURE_HIGH"})
    assert r.status_code == 404


async def test_cursor_paging_by_severity(client):
    await build_topo(client)
    op = await make_user(client, "operator")
    for host in ("TKY-GNB0001", "TKY-GNB0002", "TKY-CU01", "TKY-DU0001", "TKY-RU0001"):
        for typ, sev in (("FAN_FAILURE", "minor"), ("CPU_HIGH", "critical")):
            await raise_alarm(client, op, hostname=host, alarm_type=typ, severity=sev)
    seen, cursor = [], None
    while True:
        r = (await client.get("/api/v1/alarms", headers=op, params={"limit": 3, **({"cursor": cursor} if cursor else {})})).json()
        seen += r["items"]
        cursor = r["next_cursor"]
        if not cursor:
            break
    assert len(seen) == 10 and len({a["id"] for a in seen}) == 10
    assert [a["severity"] for a in seen[:5]] == ["critical"] * 5   # 重要度の高い順


# ---------------------------------------------------------------- 障害マスク
def _iso(dt: datetime) -> str:
    return dt.isoformat()


async def test_mask_preview_create_and_cancel(client):
    t = await build_topo(client)
    op = await make_user(client, "operator")
    a1 = (await raise_alarm(client, op, hostname="TKY-GNB0001", alarm_type="FAN_FAILURE")).json()
    a2 = (await raise_alarm(client, op, hostname="TKY-CR01", alarm_type="FAN_FAILURE")).json()
    now = datetime.now(timezone.utc)
    body = {"name": "BS0001 工事", "scope_type": "site", "scope_id": t.sites["TKY-BS0001"], "ends_at": _iso(now + timedelta(hours=2)),
            "reason": "アンテナ交換", "ticket_no": "CHG-0001"}

    p = (await client.post("/api/v1/masks/preview", headers=op, json=body)).json()
    assert p["affected_nodes"] == 3 and p["active_alarms_to_mask"] == 1 and p["sample_alarms"][0]["id"] == a1["id"]
    assert await get_pool().fetchval("SELECT COUNT(*) FROM masks") == 0   # プレビューは何も残さない

    r = await client.post("/api/v1/masks", headers=op, json=body)
    assert r.status_code == 201 and r.json()["status"] == "active" and r.json()["masked_alarm_count"] == 1
    mask_id = r.json()["id"]
    visible = {a["id"] for a in (await client.get("/api/v1/alarms", headers=op)).json()["items"]}
    assert visible == {a2["id"]}                                          # マスク中は一覧に出ない
    all_ = (await client.get("/api/v1/alarms", headers=op, params={"include_masked": True})).json()["items"]
    assert next(a for a in all_ if a["id"] == a1["id"])["active_mask_id"] == mask_id
    # マスク中に起きたアラームも記録はされる（mask_id が付く）
    new = (await raise_alarm(client, op, hostname="TKY-RU0001", alarm_type="SYNC_LOSS")).json()
    assert new["masked"] is True
    dash = (await client.get("/api/v1/dashboard", headers=op)).json()
    assert dash["alarms"]["minor"] == {"actionable": 1, "unacked": 1, "masked": 1, "suppressed": 0}
    assert dash["active_masks"] == 1

    await client.post(f"/api/v1/masks/{mask_id}/cancel", headers=op)
    visible = {a["id"] for a in (await client.get("/api/v1/alarms", headers=op)).json()["items"]}
    assert {a1["id"], new["id"]} <= visible
    assert (await client.post(f"/api/v1/masks/{mask_id}/cancel", headers=op)).json()["error"]["code"] == "MASK_ALREADY_ENDED"


async def test_mask_filters_and_expiry(client):
    t = await build_topo(client)
    op = await make_user(client, "operator")
    now = datetime.now(timezone.utc)
    r = await client.post("/api/v1/masks", headers=op, json={
        "name": "関東 温度アラーム抑止", "scope_type": "area", "scope_id": t.area, "alarm_types": ["TEMPERATURE_HIGH"],
        "severities": ["major"], "ends_at": _iso(now + timedelta(hours=1)), "reason": "空調工事"})
    mask_id = r.json()["id"]
    temp = (await raise_alarm(client, op, hostname="TKY-GNB0001", alarm_type="TEMPERATURE_HIGH")).json()
    crit = (await raise_alarm(client, op, hostname="TKY-GNB0002", alarm_type="TEMPERATURE_HIGH", severity="critical")).json()
    fan = (await raise_alarm(client, op, hostname="TKY-GNB0001", alarm_type="FAN_FAILURE")).json()
    assert temp["masked"] and not crit["masked"] and not fan["masked"]
    # 時間が過ぎたら自動で効かなくなる（定期処理なし。毎回「今」と期間を比べている）
    await get_pool().execute("UPDATE masks SET starts_at = now() - interval '2 hours', ends_at = now() - interval '1 minute' WHERE id = $1", mask_id)
    assert (await client.get(f"/api/v1/alarms/{temp['id']}", headers=op)).json()["masked"] is False
    assert (await client.get(f"/api/v1/masks/{mask_id}", headers=op)).json()["status"] == "ended"
    # 予定（未来）のマスクはまだ効かない
    r = await client.post("/api/v1/masks", headers=op, json={
        "name": "来週の工事", "scope_type": "node", "scope_id": t.nodes["GNB0002"],
        "starts_at": _iso(now + timedelta(days=7)), "ends_at": _iso(now + timedelta(days=7, hours=3)), "reason": "x"})
    assert r.json()["status"] == "scheduled" and r.json()["masked_alarm_count"] == 0


async def test_mask_validation(client):
    t = await build_topo(client)
    op = await make_user(client, "operator")
    now = datetime.now(timezone.utc)
    base = {"name": "x", "scope_type": "node", "scope_id": t.nodes["CR01"], "reason": "x"}
    assert (await client.post("/api/v1/masks", headers=op, json={**base, "ends_at": _iso(now - timedelta(hours=1))})).status_code == 422
    assert (await client.post("/api/v1/masks", headers=op, json={**base, "ends_at": _iso(now + timedelta(days=30))})).status_code == 422
    r = await client.post("/api/v1/masks", headers=op, json={**base, "scope_id": 9999, "ends_at": _iso(now + timedelta(hours=1))})
    assert r.json()["error"]["code"] == "MASK_SCOPE_NOT_FOUND"
    r = await client.post("/api/v1/masks", headers=op, json={**base, "alarm_types": ["NOPE"], "ends_at": _iso(now + timedelta(hours=1))})
    assert r.json()["error"]["code"] == "ALARM_TYPE_UNKNOWN"
    r = await client.post("/api/v1/masks", headers=op, json={**base, "ends_at": "2030-01-01T00:00:00"})
    assert r.status_code == 422   # タイムゾーンなしの日時は受け付けない
