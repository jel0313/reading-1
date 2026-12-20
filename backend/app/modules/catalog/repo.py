"""
カタログの SQL。

見どころ:
- 再帰 CTE（カテゴリの子孫をすべて取得）
- json_agg / json_build_object（1 クエリで「商品＋バリエーション一覧」を JSON で取得 → N+1 問題の回避）
- EXISTS サブクエリ（在庫ありの絞り込み）
- pg_trgm の類似度検索 と LIKE のエスケープ
- キーセットページング（行値比較）
- FILTER なしの GROUP BY による検索ファセット（カテゴリ別件数）
"""
from typing import Any

import asyncpg

from app.api.sql import Where

# バリエーション＋在庫を JSON 配列で返すサブクエリ（商品 1 件につき 1 回の往復で済む）
VARIANTS_JSON = """
    COALESCE((
        SELECT json_agg(json_build_object(
            'id', v.id, 'sku', v.sku, 'name', v.name, 'price', v.price, 'compare_at_price', v.compare_at_price,
            'attributes', v.attributes, 'is_active', v.is_active,
            'on_hand', COALESCE(i.on_hand, 0), 'reserved', COALESCE(i.reserved, 0),
            'available', COALESCE(i.on_hand - i.reserved, 0)
        ) ORDER BY v.id)
        FROM product_variants v LEFT JOIN inventory i ON i.variant_id = v.id
        WHERE v.product_id = p.id
    ), '[]'::json) AS variants
"""
IMAGES_JSON = """
    COALESCE((
        SELECT json_agg(json_build_object('id', im.id, 'storage_key', im.storage_key,
                                          'content_type', im.content_type, 'sort_order', im.sort_order)
                        ORDER BY im.sort_order, im.id)
        FROM product_images im WHERE im.product_id = p.id
    ), '[]'::json) AS images
"""
PRODUCT_COLS = """p.id, p.shop_id, s.name AS shop_name, s.slug AS shop_slug, p.category_id, p.name, p.description,
                  p.status, p.min_price, p.rating_avg, p.rating_count, p.version, p.created_at, p.updated_at"""


def escape_like(s: str) -> str:
    """LIKE のワイルドカード（% と _）を文字として扱う。しないと「%」で検索すると全件ヒットする。"""
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def category_tree_rows(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    return await conn.fetch("SELECT id, parent_id, name, slug FROM categories ORDER BY sort_order, id")


async def category_exists(conn: asyncpg.Connection, category_id: int) -> bool:
    return bool(await conn.fetchval("SELECT 1 FROM categories WHERE id = $1", category_id))


# ---------------------------------------------------------------- 公開検索
def build_search_filters(*, q: str | None, category_id: int | None, shop_id: int | None, min_price: int | None,
                         max_price: int | None, in_stock: bool) -> Where:
    w = Where()
    w.add("p.status = 'published'")
    w.add("p.deleted_at IS NULL")
    w.add("s.status = 'active'")
    if q:
        # ILIKE で部分一致 OR トライグラム類似度（表記ゆれ・タイプミスにある程度強い）
        w.add("(p.name ILIKE '%' || {} || '%' ESCAPE '\\' OR p.name % {})", escape_like(q), q)
    if category_id is not None:
        w.add("""p.category_id IN (
            WITH RECURSIVE sub AS (
                SELECT id FROM categories WHERE id = {}
                UNION ALL
                SELECT c.id FROM categories c JOIN sub ON c.parent_id = sub.id
            ) SELECT id FROM sub)""", category_id)
    if shop_id is not None:
        w.add("p.shop_id = {}", shop_id)
    if min_price is not None:
        w.add("p.min_price >= {}", min_price)
    if max_price is not None:
        w.add("p.min_price <= {}", max_price)
    if in_stock:
        w.add("""EXISTS (SELECT 1 FROM product_variants v JOIN inventory i ON i.variant_id = v.id
                         WHERE v.product_id = p.id AND v.is_active AND i.on_hand - i.reserved > 0)""")
    return w


# sort -> (ORDER BY, キーセット比較演算子, ソート列)
SORTS = {
    "new": ("p.created_at DESC, p.id DESC", "<", "p.created_at"),
    "price_asc": ("p.min_price ASC, p.id ASC", ">", "p.min_price"),
    "price_desc": ("p.min_price DESC, p.id DESC", "<", "p.min_price"),
    "rating": ("p.rating_avg DESC, p.id DESC", "<", "p.rating_avg"),
}


async def search(conn: asyncpg.Connection, w: Where, sort: str, cursor: tuple[Any, int] | None, limit: int) -> list[asyncpg.Record]:
    order_by, op, col = SORTS[sort]
    if cursor is not None:
        w.add(f"({col}, p.id) {op} ({{}}, {{}})", cursor[0], cursor[1])
    limit_ph = w.param(limit + 1)
    return await conn.fetch(
        f"""
        SELECT p.id, p.shop_id, s.name AS shop_name, p.name, p.min_price, p.rating_avg, p.rating_count, p.created_at,
               EXISTS (SELECT 1 FROM product_variants v JOIN inventory i ON i.variant_id = v.id
                       WHERE v.product_id = p.id AND v.is_active AND i.on_hand - i.reserved > 0) AS in_stock,
               (SELECT storage_key FROM product_images im WHERE im.product_id = p.id ORDER BY sort_order, id LIMIT 1) AS thumb_key
        FROM products p JOIN shops s ON s.id = p.shop_id
        WHERE {w.sql}
        ORDER BY {order_by}
        LIMIT {limit_ph}
        """,
        *w.params,
    )


async def facets(conn: asyncpg.Connection, w: Where) -> tuple[list[asyncpg.Record], asyncpg.Record]:
    cats = await conn.fetch(
        f"""
        SELECT c.id, c.name, COUNT(*) AS count
        FROM products p JOIN shops s ON s.id = p.shop_id JOIN categories c ON c.id = p.category_id
        WHERE {w.sql}
        GROUP BY c.id, c.name ORDER BY count DESC, c.id LIMIT 20
        """,
        *w.params,
    )
    agg = await conn.fetchrow(
        f"SELECT MIN(p.min_price) AS price_min, MAX(p.min_price) AS price_max, COUNT(*) AS total "
        f"FROM products p JOIN shops s ON s.id = p.shop_id WHERE {w.sql}",
        *w.params,
    )
    return cats, agg


async def get_public_detail(conn: asyncpg.Connection, product_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow(
        f"""
        SELECT {PRODUCT_COLS}, {VARIANTS_JSON}, {IMAGES_JSON}
        FROM products p JOIN shops s ON s.id = p.shop_id
        WHERE p.id = $1 AND p.status = 'published' AND p.deleted_at IS NULL AND s.status = 'active'
        """,
        product_id,
    )


# ---------------------------------------------------------------- 出店者向け
async def get_for_shop(conn: asyncpg.Connection, shop_id: int, product_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow(
        f"""
        SELECT {PRODUCT_COLS}, {VARIANTS_JSON}, {IMAGES_JSON}
        FROM products p JOIN shops s ON s.id = p.shop_id
        WHERE p.id = $1 AND p.shop_id = $2 AND p.deleted_at IS NULL
        """,
        product_id, shop_id,
    )


async def list_for_shop(conn: asyncpg.Connection, shop_id: int, *, status: str | None, q: str | None,
                        limit: int, offset: int) -> tuple[list[asyncpg.Record], int]:
    w = Where()
    w.add("p.shop_id = {}", shop_id)
    w.add("p.deleted_at IS NULL")
    if status:
        w.add("p.status = {}", status)
    if q:
        w.add("p.name ILIKE '%' || {} || '%' ESCAPE '\\'", escape_like(q))
    lim, off = w.param(limit), w.param(offset)
    rows = await conn.fetch(
        f"""
        SELECT p.id, p.shop_id, s.name AS shop_name, p.name, p.min_price, p.rating_avg, p.rating_count, p.created_at, p.status,
               EXISTS (SELECT 1 FROM product_variants v JOIN inventory i ON i.variant_id = v.id
                       WHERE v.product_id = p.id AND v.is_active AND i.on_hand - i.reserved > 0) AS in_stock,
               NULL::text AS thumb_key, COUNT(*) OVER() AS total_count
        FROM products p JOIN shops s ON s.id = p.shop_id
        WHERE {w.sql} ORDER BY p.updated_at DESC, p.id DESC LIMIT {lim} OFFSET {off}
        """,
        *w.params,
    )
    return list(rows), (rows[0]["total_count"] if rows else 0)


async def insert_product(conn: asyncpg.Connection, shop_id: int, data: dict[str, Any]) -> int:
    return await conn.fetchval(
        "INSERT INTO products (shop_id, category_id, name, description, status) VALUES ($1, $2, $3, $4, $5) RETURNING id",
        shop_id, data["category_id"], data["name"], data["description"], data["status"],
    )


async def insert_variant(conn: asyncpg.Connection, product_id: int, v: dict[str, Any]) -> int:
    vid = await conn.fetchval(
        """INSERT INTO product_variants (product_id, sku, name, price, compare_at_price, attributes)
           VALUES ($1, $2, $3, $4, $5, $6) RETURNING id""",
        product_id, v["sku"], v["name"], v["price"], v["compare_at_price"], v["attributes"],
    )
    await conn.execute("INSERT INTO inventory (variant_id, on_hand) VALUES ($1, $2)", vid, v.get("initial_stock", 0))
    return vid


async def refresh_min_price(conn: asyncpg.Connection, product_id: int) -> None:
    """非正規化した min_price を再計算する（バリエーション変更のたびに呼ぶ）。"""
    await conn.execute(
        """UPDATE products SET min_price = COALESCE(
               (SELECT MIN(price) FROM product_variants WHERE product_id = $1 AND is_active), 0)
           WHERE id = $1""",
        product_id,
    )


async def update_with_version(conn: asyncpg.Connection, shop_id: int, product_id: int, version: int,
                              set_sql: str, values: list[Any]) -> bool:
    extra = f"{set_sql}, " if set_sql else ""
    result = await conn.execute(
        f"UPDATE products SET {extra}version = version + 1 WHERE id = $1 AND shop_id = $2 AND version = $3 AND deleted_at IS NULL",
        product_id, shop_id, version, *values,
    )
    return result.endswith(" 1")


async def soft_delete(conn: asyncpg.Connection, shop_id: int, product_id: int) -> bool:
    result = await conn.execute(
        "UPDATE products SET deleted_at = now(), status = 'archived' WHERE id = $1 AND shop_id = $2 AND deleted_at IS NULL",
        product_id, shop_id,
    )
    return result.endswith(" 1")


async def get_variant_in_shop(conn: asyncpg.Connection, shop_id: int, variant_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow(
        """SELECT v.id, v.product_id, v.price FROM product_variants v JOIN products p ON p.id = v.product_id
           WHERE v.id = $1 AND p.shop_id = $2 AND p.deleted_at IS NULL""",
        variant_id, shop_id,
    )


async def count_active_variants(conn: asyncpg.Connection, product_id: int) -> int:
    return await conn.fetchval("SELECT COUNT(*) FROM product_variants WHERE product_id = $1 AND is_active", product_id)
