"""マルチテナント・RBAC・API キーのテスト。"""
import pytest

from tests.conftest import login, make_product, make_shop, make_user, register

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_unverified_user_cannot_open_shop(client):
    await register(client, "nv@example.com", verify=False)
    h = await login(client, "nv@example.com")
    r = await client.post("/api/v1/shops", headers=h, json={"slug": "nv-shop", "name": "x"})
    assert r.json()["error"]["code"] == "AUTH_EMAIL_NOT_VERIFIED"


async def test_shop_starts_pending_and_admin_approves(client):
    _, owner = await make_user(client, "owner@example.com")
    shop = await make_shop(client, owner, "my-shop", approve=False)
    assert shop["status"] == "pending" and shop["my_role"] == "owner" and "member:manage" in shop["my_permissions"]
    _, admin = await make_user(client, "admin@example.com", role="admin")
    r = await client.post(f"/api/v1/admin/shops/{shop['id']}/status", headers=admin, json={"status": "active"})
    assert r.status_code == 200
    assert (await client.get("/api/v1/shops/by-slug/my-shop")).json()["status"] == "active"


async def test_duplicate_slug(client):
    _, h = await make_user(client, "o@example.com")
    await make_shop(client, h, "same-slug")
    r = await client.post("/api/v1/shops", headers=h, json={"slug": "same-slug", "name": "x"})
    assert r.json()["error"]["code"] == "SHOP_SLUG_ALREADY_EXISTS"


async def test_tenant_isolation_outsider_gets_404(client):
    _, owner = await make_user(client, "owner@example.com")
    _, other = await make_user(client, "other@example.com")
    shop = await make_shop(client, owner)
    r = await client.get(f"/api/v1/shops/{shop['id']}/products", headers=other)
    assert r.status_code == 404 and r.json()["error"]["code"] == "SHOP_NOT_FOUND"


async def test_staff_role_permissions(client):
    _, owner = await make_user(client, "owner@example.com")
    _, staff = await make_user(client, "staff@example.com")
    shop = await make_shop(client, owner)
    r = await client.post(f"/api/v1/shops/{shop['id']}/members", headers=owner, json={"email": "staff@example.com", "role": "staff"})
    assert r.status_code == 201
    # スタッフは商品を作れる
    await make_product(client, staff, shop["id"])
    # でもクーポン管理・メンバー管理はできない
    r = await client.post(f"/api/v1/shops/{shop['id']}/coupons", headers=staff, json={"code": "STAFF10", "kind": "percent", "value": 10})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "SHOP_PERMISSION_DENIED"
    assert r.json()["error"]["details"][0]["required_permission"] == "coupon:manage"
    # オーナーの権限は変えられない
    owner_id = (await client.get("/api/v1/auth/me", headers=owner)).json()["id"]
    r = await client.patch(f"/api/v1/shops/{shop['id']}/members/{owner_id}", headers=owner, json={"role": "staff"})
    assert r.json()["error"]["code"] == "SHOP_OWNER_IMMUTABLE"


async def test_api_key_scopes_and_revocation(client):
    _, owner = await make_user(client, "owner@example.com")
    shop = await make_shop(client, owner)
    p = await make_product(client, owner, shop["id"], sku="API-SKU-1", stock=1)
    # 危険な scope は API キーに付与できない
    r = await client.post(f"/api/v1/shops/{shop['id']}/api-keys", headers=owner, json={"name": "x", "scopes": ["order:refund"]})
    assert r.status_code == 422
    r = await client.post(f"/api/v1/shops/{shop['id']}/api-keys", headers=owner, json={"name": "wms", "scopes": ["inventory:write"]})
    key = r.json()["key"]
    assert key.startswith("sk_")
    k = {"X-API-Key": key}

    r = await client.put(f"/api/v1/shops/{shop['id']}/inventory", headers=k,
                         json={"items": [{"sku": "API-SKU-1", "on_hand": 50}, {"sku": "NOPE", "on_hand": 1}]})
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == 1 and r.json()["errors"][0]["sku"] == "NOPE"
    assert (await client.get(f"/api/v1/products/{p['id']}")).json()["variants"][0]["available"] == 50

    # scope にない操作は 403
    r = await client.get(f"/api/v1/shops/{shop['id']}/orders", headers=k)
    assert r.json()["error"]["code"] == "API_KEY_SCOPE_DENIED"
    # 他ショップには存在すら見えない
    _, other = await make_user(client, "o2@example.com")
    shop2 = await make_shop(client, other, "shop-b")
    assert (await client.put(f"/api/v1/shops/{shop2['id']}/inventory", headers=k, json={"items": [{"sku": "x", "on_hand": 1}]})).status_code == 404
    # 人間専用の API（カート）は API キーでは使えない
    assert (await client.get("/api/v1/cart", headers=k)).status_code == 403

    key_id = (await client.get(f"/api/v1/shops/{shop['id']}/api-keys", headers=owner)).json()[0]["id"]
    await client.delete(f"/api/v1/shops/{shop['id']}/api-keys/{key_id}", headers=owner)
    r = await client.put(f"/api/v1/shops/{shop['id']}/inventory", headers=k, json={"items": [{"sku": "API-SKU-1", "on_hand": 1}]})
    assert r.json()["error"]["code"] == "AUTH_API_KEY_INVALID"


async def test_admin_audit_log_records_actions(client):
    _, owner = await make_user(client, "owner@example.com")
    shop = await make_shop(client, owner)
    await make_product(client, owner, shop["id"])
    _, admin = await make_user(client, "admin@example.com", role="admin")
    r = await client.get("/api/v1/admin/audit-logs", headers=admin, params={"action": "product."})
    assert [x["action"] for x in r.json()["items"]] == ["product.created"]
    _, support = await make_user(client, "support@example.com", role="support")
    assert (await client.get("/api/v1/admin/audit-logs", headers=support)).status_code == 200  # 閲覧は可
    assert (await client.put("/api/v1/admin/feature-flags/reviews", headers=support, json={"enabled": False})).status_code == 403
