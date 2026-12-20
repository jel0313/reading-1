"""設備 CRUD のテスト: ステータスコード・ヘッダー（Location / ETag / If-Match）・検証・制約。"""
import pytest

from app.db.pool import get_pool
from tests.conftest import add_node, build_topo, make_user

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _site(client, eng):
    a = (await client.post("/api/v1/areas", headers=eng, json={"code": "KANTO", "name": "関東"})).json()
    s = (await client.post("/api/v1/sites", headers=eng, json={"area_id": a["id"], "code": "TKY-BS0001", "name": "新宿",
                                                               "site_type": "base_station", "prefecture": "東京都"})).json()
    return a, s


async def test_area_site_crud(client):
    eng = await make_user(client, "engineer")
    r = await client.post("/api/v1/areas", headers=eng, json={"code": "KANTO", "name": "関東"})
    assert r.status_code == 201 and r.headers["location"] == f"/api/v1/areas/{r.json()['id']}"
    assert (await client.post("/api/v1/areas", headers=eng, json={"code": "KANTO", "name": "x"})).json()["error"]["code"] == "DUPLICATE_CODE"
    assert (await client.post("/api/v1/areas", headers=eng, json={"code": "kanto", "name": "x"})).status_code == 422
    area_id = r.json()["id"]
    r = await client.post("/api/v1/sites", headers=eng, json={"area_id": 999, "code": "TKY-X1", "name": "x",
                                                              "site_type": "core_dc", "prefecture": "東京都"})
    assert r.json()["error"]["code"] == "AREA_NOT_FOUND"
    await client.post("/api/v1/sites", headers=eng, json={"area_id": area_id, "code": "TKY-DC01", "name": "DC",
                                                          "site_type": "core_dc", "prefecture": "東京都", "latitude": 35.68})
    r = await client.get("/api/v1/sites", headers=eng, params={"area_id": area_id})
    assert r.headers["x-total-count"] == "1" and r.json()["items"][0]["area_code"] == "KANTO"
    # 局舎があるエリアは消せない（外部キーの RESTRICT）
    assert (await client.delete(f"/api/v1/areas/{area_id}", headers=eng)).json()["error"]["code"] == "AREA_HAS_SITES"


async def test_node_create_returns_location_and_etag(client):
    eng = await make_user(client, "engineer")
    _, s = await _site(client, eng)
    r = await client.post("/api/v1/nodes", headers=eng, json={
        "site_id": s["id"], "hostname": "TKY-GNB0001", "node_type": "gnb", "technology": "5G", "vendor": "V", "model": "M",
        "mgmt_ip": "10.10.1.11", "attributes": {"cells": 3, "band": "n78"},
        "interfaces": [{"name": "eth0", "speed_mbps": 10000}]})
    assert r.status_code == 201
    body = r.json()
    assert r.headers["location"] == f"/api/v1/nodes/{body['id']}" and r.headers["etag"] == '"v1"'
    assert body["layer"] == "ran" and body["oper_state"] == "up" and body["interfaces"][0]["link_id"] is None
    assert body["attributes"] == {"cells": 3, "band": "n78"}


async def test_node_validation_and_duplicates(client):
    eng = await make_user(client, "engineer")
    _, s = await _site(client, eng)
    base = {"site_id": s["id"], "node_type": "gnb", "technology": "5G", "vendor": "V", "model": "M"}
    r = await client.post("/api/v1/nodes", headers=eng, json={**base, "hostname": "tky-gnb-1", "mgmt_ip": "999.1.1.1"})
    fields = {d["field"] for d in r.json()["error"]["details"]}
    assert r.status_code == 422 and {"hostname", "mgmt_ip"} <= fields
    await client.post("/api/v1/nodes", headers=eng, json={**base, "hostname": "TKY-GNB0001", "mgmt_ip": "10.0.0.1"})
    r = await client.post("/api/v1/nodes", headers=eng, json={**base, "hostname": "TKY-GNB0001", "mgmt_ip": "10.0.0.2"})
    assert r.json()["error"]["code"] == "HOSTNAME_ALREADY_EXISTS"
    r = await client.post("/api/v1/nodes", headers=eng, json={**base, "hostname": "TKY-GNB0002", "mgmt_ip": "10.0.0.1"})
    assert r.json()["error"]["code"] == "MGMT_IP_ALREADY_EXISTS"
    r = await client.post("/api/v1/nodes", headers=eng, json={**base, "site_id": 999, "hostname": "TKY-GNB0003", "mgmt_ip": "10.0.0.3"})
    assert r.json()["error"]["code"] == "SITE_NOT_FOUND"


async def test_conditional_get_and_optimistic_lock(client):
    eng = await make_user(client, "engineer")
    _, s = await _site(client, eng)
    n = await add_node(client, eng, s["id"], "TKY-GNB0001", "gnb", ["eth0"])
    url = f"/api/v1/nodes/{n['id']}"
    r = await client.get(url, headers={**eng, "If-None-Match": '"v1"'})
    assert r.status_code == 304 and r.content == b""
    # If-Match なし → 428 / 古い ETag → 412 / 正しい ETag → 200 で v2 に
    assert (await client.patch(url, headers=eng, json={"software_version": "21.3"})).status_code == 428
    r = await client.patch(url, headers={**eng, "If-Match": '"v1"'}, json={"software_version": "21.3", "admin_state": "maintenance"})
    assert r.status_code == 200 and r.headers["etag"] == '"v2"' and r.json()["admin_state"] == "maintenance"
    r = await client.patch(url, headers={**eng, "If-Match": '"v1"'}, json={"software_version": "22.0"})
    assert r.status_code == 412 and r.json()["error"]["details"][0]["current_etag"] == '"v2"'
    assert (await client.get(url, headers={**eng, "If-None-Match": '"v1"'})).status_code == 200


async def test_node_list_filters(client):
    t = await build_topo(client)
    r = await client.get("/api/v1/nodes", headers=t.eng, params={"layer": "transport"})
    assert {n["hostname"] for n in r.json()["items"]} == {"TKY-CR01", "TKY-AGR01", "TKY-AGR02"}
    assert r.headers["x-total-count"] == "3"
    r = await client.get("/api/v1/nodes", headers=t.eng, params={"q": "10.0.0.0/30"})  # CIDR 検索（inet 型）
    assert r.json()["total"] == 3
    r = await client.get("/api/v1/nodes", headers=t.eng, params={"q": "GNB", "sort": "-hostname"})
    assert [n["hostname"] for n in r.json()["items"]] == ["TKY-GNB0002", "TKY-GNB0001"]
    r = await client.get("/api/v1/nodes", headers=t.eng, params={"limit": 3, "offset": 6})
    assert len(r.json()["items"]) == 2 and r.json()["total"] == 8
    assert (await client.get("/api/v1/nodes", headers=t.eng, params={"layer": "space"})).status_code == 422


async def test_bulk_import_partial_and_atomic(client):
    eng = await make_user(client, "engineer")
    _, s = await _site(client, eng)
    item = lambda h, ip: {"site_id": s["id"], "hostname": h, "node_type": "enb", "technology": "LTE",  # noqa: E731
                          "vendor": "V", "model": "M", "mgmt_ip": ip}
    items = [item("TKY-ENB0001", "10.1.0.1"), item("TKY-ENB0002", "10.1.0.1"), item("TKY-ENB0003", "10.1.0.3")]
    r = await client.post("/api/v1/nodes/bulk", headers=eng, json={"items": items})
    assert r.status_code == 207
    assert [x["status"] for x in r.json()["results"]] == [201, 409, 201]
    assert r.json()["results"][1]["error"]["code"] == "MGMT_IP_ALREADY_EXISTS"
    # atomic=true: 1 件でも失敗したら全部取り消し
    items2 = [item("TKY-ENB0004", "10.1.0.4"), item("TKY-ENB0005", "10.1.0.1")]
    r = await client.post("/api/v1/nodes/bulk", headers=eng, params={"atomic": "true"}, json={"items": items2})
    assert r.status_code == 422
    assert await get_pool().fetchval("SELECT COUNT(*) FROM nodes WHERE hostname = 'TKY-ENB0004'") == 0
    r = await client.post("/api/v1/nodes/bulk", headers=eng, json={"items": [item("TKY-ENB0006", "10.1.0.6")]})
    assert r.status_code == 201


async def test_links_validation(client):
    t = await build_topo(client)
    eng = t.eng
    await client.post(f"/api/v1/nodes/{t.nodes['GNB0001']}/interfaces", headers=eng, json={"name": "eth9", "speed_mbps": 1000})
    gnb_if = (await client.get(f"/api/v1/nodes/{t.nodes['GNB0001']}/interfaces", headers=eng)).json()
    free_gnb = next(i["id"] for i in gnb_if if i["name"] == "eth9")
    # fronthaul は RU → DU だけ。gNB → AGR では登録できない（許可される組み合わせを返す）
    r = await client.post("/api/v1/links", headers=eng, json={"link_type": "fronthaul", "a_interface_id": free_gnb,
                                                              "z_interface_id": t.ifs["AGR02:up"]})
    err = r.json()["error"]
    assert err["code"] == "LINK_TYPE_NOT_ALLOWED" and err["details"][0]["allowed_a"] == ["ru"]
    # 容量がインターフェース速度(1G)を超える
    r = await client.post("/api/v1/links", headers=eng, json={"link_type": "x2", "a_interface_id": free_gnb,
                                                              "z_interface_id": t.ifs["GNB0002:up1"], "capacity_mbps": 5000})
    assert r.json()["error"]["code"] == "LINK_CAPACITY_EXCEEDS_INTERFACE"  # 容量の検証は INSERT より前に行う
    # 使用中のインターフェース（DB トリガーが判定）
    r = await client.post("/api/v1/links", headers=eng, json={"link_type": "backhaul", "a_interface_id": free_gnb,
                                                              "z_interface_id": t.ifs["AGR01:d1"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "INTERFACE_IN_USE"
    # リンクがつながったノード・インターフェースは消せない
    assert (await client.delete(f"/api/v1/nodes/{t.nodes['GNB0001']}", headers=eng)).json()["error"]["code"] == "NODE_HAS_LINKS"
    assert (await client.delete(f"/api/v1/interfaces/{t.ifs['GNB0001:up']}", headers=eng)).json()["error"]["code"] == "INTERFACE_IN_USE"
    # 速度をリンク容量より下げられない
    r = await client.patch(f"/api/v1/interfaces/{t.ifs['GNB0001:up']}", headers=eng, json={"speed_mbps": 100})
    assert r.json()["error"]["code"] == "INTERFACE_SPEED_TOO_LOW"
    # 自動命名と、インターフェース一覧の対向表示
    link = (await client.get(f"/api/v1/links/{t.links['GNB0001>AGR01']}", headers=eng)).json()
    assert link["name"] == "TKY-GNB0001:up--TKY-AGR01:d1" and link["capacity_mbps"] == 10000
    ifs = (await client.get(f"/api/v1/nodes/{t.nodes['GNB0001']}/interfaces", headers=eng)).json()
    assert next(i for i in ifs if i["name"] == "up")["peer_hostname"] == "TKY-AGR01"


async def test_link_update_and_delete(client):
    t = await build_topo(client)
    url = f"/api/v1/links/{t.links['RU0001>DU0001']}"
    r = await client.patch(url, headers={**t.eng, "If-Match": '"v1"'}, json={"capacity_mbps": 20000})
    assert r.json()["error"]["code"] == "LINK_CAPACITY_EXCEEDS_INTERFACE"
    r = await client.patch(url, headers={**t.eng, "If-Match": '"v1"'}, json={"capacity_mbps": 5000, "redundancy_group": "RG1"})
    assert r.status_code == 200 and r.headers["etag"] == '"v2"'
    assert (await client.delete(url, headers=t.eng)).status_code == 204
    assert (await client.get(url, headers=t.eng)).status_code == 404
    rules = (await client.get("/api/v1/link-types", headers=t.eng)).json()
    assert {"link_type": "fronthaul", "a_node_types": ["ru"], "z_node_types": ["du"]} in rules
