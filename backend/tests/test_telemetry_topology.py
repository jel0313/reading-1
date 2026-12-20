"""トラフィック観測（取り込み・集計・しきい値アラーム）とトポロジー（上流・影響範囲・経路）のテスト。"""
from datetime import datetime, timedelta, timezone

import pytest

from app.db.pool import get_pool
from tests.conftest import build_topo, make_api_key, make_user

pytestmark = pytest.mark.asyncio(loop_scope="session")
M = 1_000_000  # API は bps（ビット毎秒）で受け取る。収集装置（SNMP カウンター）が出す単位そのまま


def _ts(minutes_ago: int) -> str:
    return (datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=minutes_ago)).isoformat()


async def test_traffic_ingest_idempotent_and_rejects(client):
    t = await build_topo(client)
    key = await make_api_key(client, ["telemetry:ingest", "read"])
    lid = t.links["GNB0001>AGR01"]
    samples = [{"link_id": lid, "ts": _ts(m), "in_bps": (1000 + m) * M, "out_bps": 500 * M} for m in range(5)]
    r = await client.post("/api/v1/telemetry/traffic", headers=key, json={"samples": samples})
    assert r.status_code == 200 and r.json()["accepted"] == 5 and r.json()["inserted"] == 5
    # 同じ時刻を再送しても重複しない（上書き）= 冪等
    r = await client.post("/api/v1/telemetry/traffic", headers=key, json={"samples": samples[:2] + [
        {"link_id": 9999, "ts": _ts(0), "in_bps": 1, "out_bps": 1}]})
    assert r.json()["inserted"] == 0 and r.json()["updated"] == 2 and r.json()["rejected"][0]["code"] == "LINK_NOT_FOUND"
    assert await get_pool().fetchval("SELECT COUNT(*) FROM traffic_samples") == 5
    # パーティションに振り分けられている（親テーブルから見えるが、実体は月ごとの子テーブル）
    part = await get_pool().fetchval("SELECT tableoid::regclass::text FROM traffic_samples LIMIT 1")
    assert part.startswith("traffic_samples_")
    # 使用率 = max(in, out) / 容量。容量 10000Mbps に 1000Mbps → 10%
    link = (await client.get(f"/api/v1/links/{lid}", headers=key)).json()
    assert link["utilization_pct"] == pytest.approx(10.0, abs=0.1)
    # 書き込み権限のないキーは 403、ユーザーの viewer も 403
    viewer = await make_user(client, "viewer")
    assert (await client.post("/api/v1/telemetry/traffic", headers=viewer, json={"samples": samples})).status_code == 403
    # 未来の時刻・負の値は 422
    bad = [{"link_id": lid, "ts": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(), "in_bps": -1, "out_bps": 0}]
    assert (await client.post("/api/v1/telemetry/traffic", headers=key, json={"samples": bad})).status_code == 422


async def test_traffic_series_buckets(client):
    t = await build_topo(client)
    key = await make_api_key(client, ["telemetry:ingest", "read"])
    lid = t.links["AGR01>CR01"]
    samples = [{"link_id": lid, "ts": _ts(m), "in_bps": m * 10 * M, "out_bps": 100 * M} for m in range(30)]
    await client.post("/api/v1/telemetry/traffic", headers=key, json={"samples": samples})
    r = await client.get(f"/api/v1/links/{lid}/traffic", headers=key, params={"from": _ts(60), "bucket": "15m"})
    body = r.json()
    assert r.status_code == 200 and sum(p["samples"] for p in body["points"]) == 30
    assert body["summary"]["max_bps"] == 290 * M and body["summary"]["p95_bps"] > 250 * M
    assert body["points"][-1]["utilization_max_pct"] <= 2.9
    r = await client.get(f"/api/v1/links/{lid}/traffic", headers=key, params={"from": _ts(0), "to": _ts(60)})
    assert r.json()["error"]["code"] == "INVALID_TIME_RANGE"
    r = await client.get(f"/api/v1/links/{lid}/traffic", headers=key, params={"bucket": "7m"})
    assert r.status_code == 422


async def test_threshold_alarm_raise_escalate_and_autoclear(client):
    t = await build_topo(client)
    key = await make_api_key(client, ["telemetry:ingest", "read"])
    lid = t.links["GNB0001>AGR01"]

    async def send(mbps, minutes_ago):
        r = await client.post("/api/v1/telemetry/traffic", headers=key,
                              json={"samples": [{"link_id": lid, "ts": _ts(minutes_ago), "in_bps": mbps * M, "out_bps": 0}]})
        return r.json()

    async def alarm():
        for state in ("active", "cleared"):
            rows = (await client.get("/api/v1/alarms", headers=key, params={"alarm_type": "HIGH_UTILIZATION", "state": state})).json()["items"]
            if rows:
                return rows[0]
        return None

    r = await send(8500, 4)                         # 85% → warning(80) 超え
    assert len(r["alarms_raised"]) == 1
    a = await alarm()
    assert a["severity"] == "major" and a["origin"] == "threshold" and a["state"] == "active"
    await send(9700, 3)                             # 97% → critical(95) 超え：重要度が上がる
    assert (await alarm())["severity"] == "critical"
    await send(7500, 2)                             # 75%: warning は下回るが 72%（=80×0.9）より上 → 解除しない（ヒステリシス）
    assert (await alarm())["state"] == "active"
    r = await send(6000, 1)                         # 60% → 解除
    assert len(r["alarms_cleared"]) == 1 and (await alarm())["state"] == "cleared"


async def test_threshold_update(client):
    admin = await make_user(client, "admin")
    r = await client.put("/api/v1/thresholds/node_cpu_pct", headers=admin, json={"warning": 90, "critical": 80})
    assert r.status_code == 422                     # critical は warning 以上
    r = await client.put("/api/v1/thresholds/node_cpu_pct", headers=admin, json={"warning": 70, "critical": 90})
    assert r.json()["warning"] == 70.0
    assert (await client.put("/api/v1/thresholds/nope", headers=admin, json={"warning": 1, "critical": 2})).status_code == 404
    op = await make_user(client, "operator")
    assert (await client.put("/api/v1/thresholds/node_cpu_pct", headers=op, json={"warning": 70, "critical": 90})).status_code == 403


async def test_node_kpis(client):
    t = await build_topo(client)
    key = await make_api_key(client, ["telemetry:ingest", "read"])
    nid = t.nodes["GNB0001"]
    r = await client.post("/api/v1/telemetry/node-kpis", headers=key, json={"samples": [
        {"node_id": nid, "ts": _ts(1), "cpu_pct": 97, "mem_pct": 50, "temperature_c": 40, "prb_util_pct": 30, "active_ues": 120}]})
    assert len(r.json()["alarms_raised"]) == 1
    alarms = (await client.get("/api/v1/alarms", headers=key, params={"node_id": nid})).json()["items"]
    assert [(a["alarm_type"], a["severity"]) for a in alarms] == [("CPU_HIGH", "critical")]
    k = (await client.get(f"/api/v1/nodes/{nid}/kpis", headers=key, params={"bucket": "5m"})).json()
    assert len(k) == 1 and k[0]["active_ues"] == 120 and k[0]["cpu_pct"] == 97.0


async def test_top_links(client):
    t = await build_topo(client)
    key = await make_api_key(client, ["telemetry:ingest", "read"])
    await client.post("/api/v1/telemetry/traffic", headers=key, json={"samples": [
        {"link_id": t.links["GNB0001>AGR01"], "ts": _ts(1), "in_bps": 7000 * M, "out_bps": 0},
        {"link_id": t.links["CU01>AGR01"], "ts": _ts(1), "in_bps": 3000 * M, "out_bps": 0}]})
    top = (await client.get("/api/v1/telemetry/top-links", headers=key, params={"limit": 2})).json()
    assert [x["link_id"] for x in top] == [t.links["GNB0001>AGR01"], t.links["CU01>AGR01"]]
    r = await client.get("/api/v1/links", headers=key, params={"sort": "-utilization", "limit": 1})
    assert r.json()["items"][0]["id"] == t.links["GNB0001>AGR01"]


# ---------------------------------------------------------------- トポロジー
async def test_topology_graph(client):
    t = await build_topo(client)
    g = (await client.get("/api/v1/topology", headers=t.eng)).json()
    assert len(g["nodes"]) == 8 and len(g["links"]) == 8
    assert {n["hostname"]: n["oper_state"] for n in g["nodes"]}["TKY-RU0001"] == "up"
    # 論理リンク（Xn）を足すと、include_logical=false のときだけ除かれる
    a = (await client.post(f"/api/v1/nodes/{t.nodes['GNB0001']}/interfaces", headers=t.eng, json={"name": "xn0", "speed_mbps": 1000})).json()
    z = (await client.post(f"/api/v1/nodes/{t.nodes['GNB0002']}/interfaces", headers=t.eng, json={"name": "xn0", "speed_mbps": 1000})).json()
    r = await client.post("/api/v1/links", headers=t.eng, json={"link_type": "xn", "a_interface_id": a["id"], "z_interface_id": z["id"]})
    assert r.status_code == 201, r.text
    assert len((await client.get("/api/v1/topology", headers=t.eng)).json()["links"]) == 9
    assert len((await client.get("/api/v1/topology", headers=t.eng, params={"include_logical": False})).json()["links"]) == 8


async def test_upstream_and_impact(client):
    t = await build_topo(client)
    up = (await client.get(f"/api/v1/nodes/{t.nodes['RU0001']}/upstream", headers=t.eng)).json()
    assert [n["hostname"] for n in up] == ["TKY-RU0001", "TKY-DU0001", "TKY-CU01", "TKY-AGR01", "TKY-CR01"]  # depth 0 は自分
    up2 = (await client.get(f"/api/v1/nodes/{t.nodes['GNB0002']}/upstream", headers=t.eng)).json()
    assert {n["hostname"] for n in up2 if n["depth"] == 1} == {"TKY-AGR01", "TKY-AGR02"}

    imp = (await client.get(f"/api/v1/nodes/{t.nodes['AGR01']}/impact", headers=t.eng)).json()
    assert {n["hostname"] for n in imp["impacted_nodes"]} == {"TKY-GNB0001", "TKY-CU01", "TKY-DU0001", "TKY-RU0001"}
    assert imp["impacted_by_type"] == {"gnb": 1, "cu": 1, "du": 1, "ru": 1}
    assert imp["protected_nodes"] == 1             # GNB0002 は AGR02 経由で生き残る
    imp = (await client.get(f"/api/v1/nodes/{t.nodes['CR01']}/impact", headers=t.eng)).json()
    assert len(imp["impacted_nodes"]) == 7


async def test_path(client):
    t = await build_topo(client)
    r = await client.get("/api/v1/topology/path", headers=t.eng, params={"from": t.nodes["RU0001"], "to": t.nodes["GNB0002"]})
    p = r.json()
    assert [h["hostname"] for h in p] == ["TKY-RU0001", "TKY-DU0001", "TKY-CU01", "TKY-AGR01", "TKY-GNB0002"]
    assert p[0]["via_link_id"] is None and p[1]["via_link_id"] == t.links["RU0001>DU0001"]
    # 孤立したノードへは経路がない
    n = (await client.post("/api/v1/nodes", headers=t.eng, json={
        "site_id": t.sites["TKY-BS0001"], "hostname": "TKY-ENB0001", "node_type": "enb", "technology": "LTE", "vendor": "V",
        "model": "M", "mgmt_ip": "10.9.9.9"})).json()
    r = await client.get("/api/v1/topology/path", headers=t.eng, params={"from": t.nodes["RU0001"], "to": n["id"]})
    assert r.status_code == 404 and r.json()["error"]["code"] == "NO_PATH"


async def test_dashboard_and_audit(client):
    t = await build_topo(client)
    op = await make_user(client, "operator")
    await client.post("/api/v1/alarms", headers=op, json={"hostname": "TKY-AGR01", "alarm_type": "NODE_DOWN"})
    d = (await client.get("/api/v1/dashboard", headers=op)).json()
    assert d["alarms"]["critical"]["actionable"] == 1
    assert d["nodes"]["by_layer"]["transport"]["down"] == 1 and d["nodes"]["by_layer"]["ran"]["unreachable"] == 4
    assert d["links"].get("impacted", 0) >= 4 and len(d["alarms_per_hour"]) == 24
    admin = await make_user(client, "admin")
    actions = [x["action"] for x in (await client.get("/api/v1/admin/audit-logs", headers=admin)).json()["items"]]
    assert "node.created" in actions and "link.created" in actions
    del t
