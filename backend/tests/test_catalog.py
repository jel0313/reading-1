"""カタログ: 検索・ファセット・カーソルページング・キャッシュ・ETag・楽観的ロック・画像アップロード。"""
import pytest

from app.infra import cache
from app.infra.redis import get_redis
from tests.conftest import make_product, make_shop, make_user

pytestmark = pytest.mark.asyncio(loop_scope="session")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


async def _setup(client):
    _, owner = await make_user(client, "owner@example.com")
    shop = await make_shop(client, owner)
    return owner, shop


async def test_search_filters_and_category_descendants(client):
    owner, shop = await _setup(client)
    await make_product(client, owner, shop["id"], name="白いTシャツ", price=1500, category_id=3)
    await make_product(client, owner, shop["id"], name="黒いパーカー", price=4000, category_id=2)
    await make_product(client, owner, shop["id"], name="高級チョコレート", price=3000, category_id=4, stock=0)

    # 親カテゴリ(1: ファッション) を指定すると子孫(2, 3) の商品も出る（再帰 CTE）
    r = (await client.get("/api/v1/products", params={"category_id": 1})).json()
    assert {p["name"] for p in r["items"]} == {"白いTシャツ", "黒いパーカー"}
    assert r["facets"]["total"] == 2

    r = (await client.get("/api/v1/products", params={"q": "シャツ"})).json()
    assert [p["name"] for p in r["items"]] == ["白いTシャツ"]
    r = (await client.get("/api/v1/products", params={"min_price": 2000, "max_price": 3500})).json()
    assert [p["name"] for p in r["items"]] == ["高級チョコレート"]
    r = (await client.get("/api/v1/products", params={"in_stock": True})).json()
    assert "高級チョコレート" not in {p["name"] for p in r["items"]}
    r = (await client.get("/api/v1/products", params={"sort": "price_asc"})).json()
    assert [p["min_price"] for p in r["items"]] == [1500, 3000, 4000]
    # ファセット（カテゴリ別件数）
    facets = (await client.get("/api/v1/products")).json()["facets"]
    assert sorted(c["count"] for c in facets["categories"]) == [1, 1, 1]


async def test_like_wildcards_are_escaped(client):
    owner, shop = await _setup(client)
    await make_product(client, owner, shop["id"], name="普通の商品")
    assert (await client.get("/api/v1/products", params={"q": "%"})).json()["items"] == []


async def test_cursor_pagination_has_no_duplicates(client):
    owner, shop = await _setup(client)
    for i in range(7):
        await make_product(client, owner, shop["id"], name=f"商品{i}", price=100 * (i % 3 + 1))
    for sort in ("new", "price_asc", "price_desc"):
        seen, cursor = [], None
        while True:
            r = (await client.get("/api/v1/products", params={"limit": 3, "sort": sort, **({"cursor": cursor} if cursor else {})})).json()
            seen += [p["id"] for p in r["items"]]
            cursor = r["next_cursor"]
            if not cursor:
                break
        assert len(seen) == len(set(seen)) == 7, sort
    # 並び順を変えて古いカーソルを使うとエラー
    c = (await client.get("/api/v1/products", params={"limit": 3})).json()["next_cursor"]
    assert (await client.get("/api/v1/products", params={"cursor": c, "sort": "price_asc"})).json()["error"]["code"] == "INVALID_CURSOR"
    assert (await client.get("/api/v1/products", params={"cursor": "garbage!!"})).status_code == 400


async def test_product_detail_cache_etag_and_invalidation(client):
    owner, shop = await _setup(client)
    p = await make_product(client, owner, shop["id"], name="キャッシュ商品")
    r1 = await client.get(f"/api/v1/products/{p['id']}")
    assert r1.status_code == 200 and await get_redis().exists(cache.product_key(p["id"]))
    etag = r1.headers["etag"]
    r2 = await client.get(f"/api/v1/products/{p['id']}", headers={"If-None-Match": etag})
    assert r2.status_code == 304 and r2.content == b""

    # 更新するとキャッシュが消え、ETag が変わる
    r = await client.patch(f"/api/v1/shops/{shop['id']}/products/{p['id']}", headers=owner, json={"version": 1, "name": "新しい名前"})
    assert r.status_code == 200 and r.json()["version"] == 2
    r3 = await client.get(f"/api/v1/products/{p['id']}", headers={"If-None-Match": etag})
    assert r3.status_code == 200 and r3.json()["name"] == "新しい名前" and r3.headers["etag"] != etag
    # 公開 API には内部の在庫内訳を出さない
    assert r3.json()["variants"][0]["on_hand"] is None


async def test_optimistic_lock(client):
    owner, shop = await _setup(client)
    p = await make_product(client, owner, shop["id"])
    url = f"/api/v1/shops/{shop['id']}/products/{p['id']}"
    assert (await client.patch(url, headers=owner, json={"version": 1, "name": "A"})).status_code == 200
    r = await client.patch(url, headers=owner, json={"version": 1, "name": "B"})
    assert r.status_code == 409
    assert r.json()["error"]["details"][0]["current_version"] == 2


async def test_draft_and_deleted_products_are_hidden(client):
    owner, shop = await _setup(client)
    p = await make_product(client, owner, shop["id"])
    await client.patch(f"/api/v1/shops/{shop['id']}/products/{p['id']}", headers=owner, json={"version": 1, "status": "draft"})
    assert (await client.get(f"/api/v1/products/{p['id']}")).status_code == 404
    await client.delete(f"/api/v1/shops/{shop['id']}/products/{p['id']}", headers=owner)
    assert (await client.get(f"/api/v1/shops/{shop['id']}/products/{p['id']}", headers=owner)).status_code == 404


async def test_duplicate_sku(client):
    owner, shop = await _setup(client)
    await make_product(client, owner, shop["id"], sku="DUP-1")
    r = await client.post(f"/api/v1/shops/{shop['id']}/products", headers=owner, json={
        "name": "x", "variants": [{"sku": "DUP-1", "name": "M", "price": 1}]})
    assert r.json()["error"]["code"] == "SKU_ALREADY_EXISTS"


async def test_image_upload_checks_magic_number(client):
    owner, shop = await _setup(client)
    p = await make_product(client, owner, shop["id"])
    url = f"/api/v1/shops/{shop['id']}/products/{p['id']}/images"
    r = await client.post(url, headers=owner, files={"file": ("a.png", PNG, "image/png")})
    assert r.status_code == 201 and r.json()["images"][0]["url"].endswith(".png")
    # 拡張子と Content-Type を偽装した HTML は拒否
    r = await client.post(url, headers=owner, files={"file": ("evil.png", b"<script>alert(1)</script>", "image/png")})
    assert r.status_code == 415 and r.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"
    # 検索結果のサムネイルにも反映
    items = (await client.get("/api/v1/products")).json()["items"]
    assert items[0]["thumbnail_url"].endswith(".png")


async def test_inventory_adjust_cannot_go_below_reserved(client):
    owner, shop = await _setup(client)
    p = await make_product(client, owner, shop["id"], stock=3)
    vid = p["variants"][0]["id"]
    r = await client.post(f"/api/v1/shops/{shop['id']}/inventory/{vid}/adjust", headers=owner, json={"delta": -5})
    assert r.json()["error"]["code"] == "INVENTORY_NEGATIVE"
    r = await client.post(f"/api/v1/shops/{shop['id']}/inventory/{vid}/adjust", headers=owner, json={"delta": 7, "note": "入荷"})
    assert r.json()["on_hand"] == 10
    moves = (await client.get(f"/api/v1/shops/{shop['id']}/inventory/{vid}/movements", headers=owner)).json()
    assert [m["reason"] for m in moves] == ["adjust:入荷", "initial"]
