"""カタログのビジネスロジック（公開検索・商品詳細キャッシュ・出店者向け CRUD・画像）。"""
import uuid
from decimal import Decimal
from typing import Any

import asyncpg

from app.api.deps import ShopContext
from app.api.pagination import decode_cursor, encode_cursor, parse_dt
from app.api.sql import build_update_set
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra import cache
from app.infra.audit import audit
from app.infra.db import get_pool
from app.infra.outbox import add_event
from app.infra.storage import get_storage, sniff_image_type
from app.modules.catalog import repo
from app.modules.catalog.schemas import (
    ProductCreate,
    ProductUpdate,
    VariantIn,
    VariantUpdate,
)

PRODUCT_CACHE_TTL = 300


# ---------------------------------------------------------------- カテゴリ
async def _load_category_tree() -> list[dict]:
    async with get_pool().acquire() as conn:
        rows = await repo.category_tree_rows(conn)
    # 隣接リスト（parent_id）→ 入れ子の木構造に組み立てる（O(n)）
    nodes = {r["id"]: {"id": r["id"], "name": r["name"], "slug": r["slug"], "children": []} for r in rows}
    roots = []
    for r in rows:
        (nodes[r["parent_id"]]["children"] if r["parent_id"] in nodes else roots).append(nodes[r["id"]])
    return roots


async def category_tree() -> list[dict]:
    return await cache.get_or_set(cache.CATEGORY_TREE_KEY, 3600, _load_category_tree)


# ---------------------------------------------------------------- 画像 URL
async def _image_url(key: str | None) -> str | None:
    return await get_storage().url(key) if key else None


async def _with_image_urls(d: dict) -> dict:
    d["images"] = [{**im, "url": await _image_url(im["storage_key"])} for im in d.get("images", [])]
    return d


# ---------------------------------------------------------------- 公開検索
async def search(conn: asyncpg.Connection, *, q: str | None, category_id: int | None, shop_id: int | None,
                 min_price: int | None, max_price: int | None, in_stock: bool, sort: str,
                 cursor: str | None, limit: int) -> dict:
    filters = dict(q=q, category_id=category_id, shop_id=shop_id, min_price=min_price, max_price=max_price, in_stock=in_stock)
    c = decode_cursor(cursor, {"v", "id", "s"})
    if c is not None and c["s"] != sort:  # 並び順を変えたのに古いカーソルを使った
        raise AppError(ErrorCode.INVALID_CURSOR)
    key = None
    if c is not None:
        v = parse_dt(c["v"]) if sort == "new" else (Decimal(str(c["v"])) if sort == "rating" else int(c["v"]))
        key = (v, int(c["id"]))

    rows = await repo.search(conn, repo.build_search_filters(**filters), sort, key, limit)
    sort_col = {"new": "created_at", "price_asc": "min_price", "price_desc": "min_price", "rating": "rating_avg"}[sort]
    items = [dict(r) for r in rows[:limit]]
    next_cursor = None
    if len(rows) > limit:
        last = items[-1]
        next_cursor = encode_cursor({"v": last[sort_col], "id": last["id"], "s": sort})
    for it in items:
        it["thumbnail_url"] = await _image_url(it.pop("thumb_key"))

    result: dict[str, Any] = {"items": items, "next_cursor": next_cursor, "facets": None}
    if cursor is None:
        cats, agg = await repo.facets(conn, repo.build_search_filters(**{**filters, "category_id": None})
                                      if category_id is None else repo.build_search_filters(**filters))
        result["facets"] = {"categories": [dict(r) for r in cats], **dict(agg)}
    return result


async def _load_public_product(product_id: int) -> dict | None:
    async with get_pool().acquire() as conn:
        row = await repo.get_public_detail(conn, product_id)
    if row is None:
        return None
    d = await _with_image_urls(dict(row))
    # 公開 API では内部の在庫内訳(on_hand/reserved)を見せない
    d["variants"] = [{**v, "on_hand": None, "reserved": None} for v in d["variants"] if v["is_active"]]
    return d


async def public_product(product_id: int) -> dict:
    data = await cache.get_or_set(cache.product_key(product_id), PRODUCT_CACHE_TTL, lambda: _load_public_product(product_id))
    if data is None:
        raise AppError(ErrorCode.PRODUCT_NOT_FOUND)
    return data


# ---------------------------------------------------------------- 出店者向け CRUD
async def get_for_shop(conn: asyncpg.Connection, shop_id: int, product_id: int) -> dict:
    row = await repo.get_for_shop(conn, shop_id, product_id)
    if row is None:
        raise AppError(ErrorCode.PRODUCT_NOT_FOUND)
    return await _with_image_urls(dict(row))


async def _check_category(conn: asyncpg.Connection, category_id: int | None) -> None:
    if category_id is not None and not await repo.category_exists(conn, category_id):
        raise AppError(ErrorCode.CATEGORY_NOT_FOUND)


async def _after_change(conn: asyncpg.Connection, ctx: ShopContext, product_id: int, event: str) -> None:
    await add_event(conn, event, "product", product_id, {"product_id": product_id, "shop_id": ctx.shop_id})


async def create_product(conn: asyncpg.Connection, ctx: ShopContext, data: ProductCreate) -> dict:
    await _check_category(conn, data.category_id)
    try:
        async with conn.transaction():
            pid = await repo.insert_product(conn, ctx.shop_id, data.model_dump())
            for v in data.variants:
                await repo.insert_variant(conn, pid, v.model_dump())
                if v.initial_stock:
                    await conn.execute(
                        "INSERT INTO stock_movements (variant_id, delta_on_hand, reason, actor_id) "
                        "SELECT id, $2, 'initial', $3 FROM product_variants WHERE sku = $1",
                        v.sku, v.initial_stock, ctx.actor.id_for_audit,
                    )
            await repo.refresh_min_price(conn, pid)
            await _after_change(conn, ctx, pid, "product.created")
            await audit(conn, "product.created", actor_id=ctx.actor.id_for_audit, actor_type=ctx.actor.kind,
                        shop_id=ctx.shop_id, target_type="product", target_id=pid)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.SKU_ALREADY_EXISTS)
    return await get_for_shop(conn, ctx.shop_id, pid)


async def update_product(conn: asyncpg.Connection, ctx: ShopContext, product_id: int, data: ProductUpdate) -> dict:
    fields = data.model_dump(exclude_unset=True, exclude={"version"})
    fields = {k: v for k, v in fields.items() if v is not None or k == "category_id"}
    if "category_id" in fields:
        await _check_category(conn, fields["category_id"])
    if fields.get("status") == "published" and await repo.count_active_variants(conn, product_id) == 0:
        raise AppError(ErrorCode.VALIDATION_ERROR, "有効なバリエーションがない商品は公開できません。")
    set_sql, values = build_update_set(fields, {"name", "description", "category_id", "status"}, start=4)
    async with conn.transaction():
        if not await repo.update_with_version(conn, ctx.shop_id, product_id, data.version, set_sql, values):
            current = await repo.get_for_shop(conn, ctx.shop_id, product_id)
            if current is None:
                raise AppError(ErrorCode.PRODUCT_NOT_FOUND)
            raise AppError(ErrorCode.PRODUCT_VERSION_CONFLICT, details=[{"current_version": current["version"]}])
        await _after_change(conn, ctx, product_id, "product.updated")
    await cache.invalidate(cache.product_key(product_id))  # 即時にキャッシュを消す（イベントでも消える）
    return await get_for_shop(conn, ctx.shop_id, product_id)


async def delete_product(conn: asyncpg.Connection, ctx: ShopContext, product_id: int) -> None:
    async with conn.transaction():
        if not await repo.soft_delete(conn, ctx.shop_id, product_id):
            raise AppError(ErrorCode.PRODUCT_NOT_FOUND)
        await conn.execute(
            "DELETE FROM cart_items WHERE variant_id IN (SELECT id FROM product_variants WHERE product_id = $1)", product_id
        )
        await _after_change(conn, ctx, product_id, "product.deleted")
        await audit(conn, "product.deleted", actor_id=ctx.actor.id_for_audit, actor_type=ctx.actor.kind,
                    shop_id=ctx.shop_id, target_type="product", target_id=product_id)
    await cache.invalidate(cache.product_key(product_id))


async def add_variant(conn: asyncpg.Connection, ctx: ShopContext, product_id: int, data: VariantIn) -> dict:
    await get_for_shop(conn, ctx.shop_id, product_id)
    try:
        async with conn.transaction():
            await repo.insert_variant(conn, product_id, data.model_dump())
            await repo.refresh_min_price(conn, product_id)
            await _after_change(conn, ctx, product_id, "product.updated")
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.SKU_ALREADY_EXISTS)
    await cache.invalidate(cache.product_key(product_id))
    return await get_for_shop(conn, ctx.shop_id, product_id)


async def update_variant(conn: asyncpg.Connection, ctx: ShopContext, variant_id: int, data: VariantUpdate) -> dict:
    v = await repo.get_variant_in_shop(conn, ctx.shop_id, variant_id)
    if v is None:
        raise AppError(ErrorCode.VARIANT_NOT_FOUND)
    fields = data.model_dump(exclude_unset=True)
    fields = {k: val for k, val in fields.items() if val is not None or k == "compare_at_price"}
    set_sql, values = build_update_set(fields, {"name", "price", "compare_at_price", "attributes", "is_active"}, start=2)
    async with conn.transaction():
        if set_sql:
            await conn.execute(f"UPDATE product_variants SET {set_sql} WHERE id = $1", variant_id, *values)
        await repo.refresh_min_price(conn, v["product_id"])
        await _after_change(conn, ctx, v["product_id"], "product.updated")
    await cache.invalidate(cache.product_key(v["product_id"]))
    return await get_for_shop(conn, ctx.shop_id, v["product_id"])


ALLOWED_IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}


async def upload_image(conn: asyncpg.Connection, ctx: ShopContext, product_id: int, data: bytes) -> dict:
    await get_for_shop(conn, ctx.shop_id, product_id)
    if len(data) > get_settings().max_upload_bytes:
        raise AppError(ErrorCode.REQUEST_TOO_LARGE)
    ctype = sniff_image_type(data)  # 中身で判定（Content-Type ヘッダーは偽装できる）
    if ctype is None:
        raise AppError(ErrorCode.UNSUPPORTED_MEDIA_TYPE, details=[{"allowed": sorted(ALLOWED_IMAGE_EXT)}])
    # ファイル名はユーザー入力を使わず UUID で作る（パストラバーサル・上書き攻撃対策）
    key = f"products/{product_id}/{uuid.uuid4().hex}.{ALLOWED_IMAGE_EXT[ctype]}"
    await get_storage().put(key, data, ctype)
    await conn.execute(
        """INSERT INTO product_images (product_id, storage_key, content_type, size_bytes, sort_order)
           VALUES ($1, $2, $3, $4, (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM product_images WHERE product_id = $1))""",
        product_id, key, ctype, len(data),
    )
    await cache.invalidate(cache.product_key(product_id))
    return await get_for_shop(conn, ctx.shop_id, product_id)


async def delete_image(conn: asyncpg.Connection, ctx: ShopContext, product_id: int, image_id: int) -> None:
    await get_for_shop(conn, ctx.shop_id, product_id)
    key = await conn.fetchval("DELETE FROM product_images WHERE id = $1 AND product_id = $2 RETURNING storage_key", image_id, product_id)
    if key is None:
        raise AppError(ErrorCode.PRODUCT_NOT_FOUND, "画像が見つかりません。")
    await get_storage().delete(key)
    await cache.invalidate(cache.product_key(product_id))
