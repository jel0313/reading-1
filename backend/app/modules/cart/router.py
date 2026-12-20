"""
カート API。

カートの中身は「価格を保存しない」。表示のたびに最新の価格・在庫で計算し直す
（カートに入れた後に値上げされた場合、注文時の価格は最新になる。注文確定時に order_items へスナップショットする）。
"""
from typing import Annotated

from fastapi import APIRouter, Path
from pydantic import BaseModel, Field

from app.api.deps import Conn, CurrentUser
from app.api.schemas import InputModel, errors
from app.core.errors import AppError, ErrorCode

router = APIRouter(prefix="/cart", tags=["cart"])

CART_SQL = """
    SELECT ci.variant_id, ci.quantity, v.sku, v.name AS variant_name, v.price, p.id AS product_id, p.name AS product_name,
           s.id AS shop_id, s.name AS shop_name, COALESCE(i.on_hand - i.reserved, 0) AS available,
           (v.is_active AND p.status = 'published' AND p.deleted_at IS NULL AND s.status = 'active') AS purchasable
    FROM cart_items ci
    JOIN product_variants v ON v.id = ci.variant_id
    JOIN products p ON p.id = v.product_id
    JOIN shops s ON s.id = p.shop_id
    LEFT JOIN inventory i ON i.variant_id = v.id
    WHERE ci.user_id = $1
    ORDER BY s.id, ci.added_at
"""


class CartLine(BaseModel):
    variant_id: int
    quantity: int
    sku: str
    variant_name: str
    product_id: int
    product_name: str
    price: int
    line_total: int
    available: int
    purchasable: bool
    warning: str | None = None


class CartShopGroup(BaseModel):
    shop_id: int
    shop_name: str
    lines: list[CartLine]
    subtotal: int


class CartOut(BaseModel):
    groups: list[CartShopGroup]
    item_count: int
    subtotal: int
    has_problems: bool  # 在庫不足・販売終了の商品があると注文できない


class QuantityIn(InputModel):
    quantity: int = Field(ge=1, le=99)


async def load_cart(conn, user_id: int) -> CartOut:
    rows = await conn.fetch(CART_SQL, user_id)
    groups: dict[int, dict] = {}
    problems = False
    for r in rows:
        warning = None
        if not r["purchasable"]:
            warning = "この商品は現在購入できません。"
        elif r["available"] < r["quantity"]:
            warning = f"在庫が不足しています（残り{r['available']}点）。"
        problems = problems or warning is not None
        g = groups.setdefault(r["shop_id"], {"shop_id": r["shop_id"], "shop_name": r["shop_name"], "lines": [], "subtotal": 0})
        line_total = r["price"] * r["quantity"]
        g["lines"].append({**dict(r), "line_total": line_total, "warning": warning})
        g["subtotal"] += line_total
    return CartOut(groups=list(groups.values()), item_count=sum(r["quantity"] for r in rows),
                   subtotal=sum(g["subtotal"] for g in groups.values()), has_problems=problems)


@router.get("", response_model=CartOut)
async def get_cart(user: CurrentUser, conn: Conn):
    return await load_cart(conn, user.user_id)


@router.put("/items/{variant_id}", response_model=CartOut, responses=errors(404, 409))
async def set_item(variant_id: Annotated[int, Path(ge=1)], data: QuantityIn, user: CurrentUser, conn: Conn):
    ok = await conn.fetchval(
        """SELECT v.is_active AND p.status = 'published' AND p.deleted_at IS NULL AND s.status = 'active'
           FROM product_variants v JOIN products p ON p.id = v.product_id JOIN shops s ON s.id = p.shop_id WHERE v.id = $1""",
        variant_id,
    )
    if ok is None:
        raise AppError(ErrorCode.VARIANT_NOT_FOUND)
    if not ok:
        raise AppError(ErrorCode.PRODUCT_NOT_PURCHASABLE)
    if await conn.fetchval("SELECT COUNT(*) FROM cart_items WHERE user_id = $1 AND variant_id <> $2", user.user_id, variant_id) >= 50:
        raise AppError(ErrorCode.VALIDATION_ERROR, "カートに入れられる商品は 50 種類までです。")
    # UPSERT: あれば数量を更新、なければ追加（INSERT ... ON CONFLICT DO UPDATE）
    await conn.execute(
        """INSERT INTO cart_items (user_id, variant_id, quantity) VALUES ($1, $2, $3)
           ON CONFLICT (user_id, variant_id) DO UPDATE SET quantity = EXCLUDED.quantity""",
        user.user_id, variant_id, data.quantity,
    )
    return await load_cart(conn, user.user_id)


@router.delete("/items/{variant_id}", response_model=CartOut)
async def remove_item(variant_id: Annotated[int, Path(ge=1)], user: CurrentUser, conn: Conn):
    await conn.execute("DELETE FROM cart_items WHERE user_id = $1 AND variant_id = $2", user.user_id, variant_id)
    return await load_cart(conn, user.user_id)


@router.delete("", status_code=204)
async def clear_cart(user: CurrentUser, conn: Conn):
    await conn.execute("DELETE FROM cart_items WHERE user_id = $1", user.user_id)
