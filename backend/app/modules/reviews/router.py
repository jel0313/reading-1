"""
レビュー API。

- 「配送完了した注文にその商品が含まれる人」だけが投稿できる（サクラ対策）
- 商品の平均評価(rating_avg)は、レビューを書いた同じトランザクションで再計算して非正規化列に保存
  → 一覧表示のたびに AVG() を計算しなくて済む
"""
from datetime import datetime
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Path, Query
from pydantic import BaseModel, Field

from app.api.deps import Conn, CurrentUser
from app.api.pagination import decode_cursor, paginate, parse_dt
from app.api.schemas import InputModel, errors
from app.core.errors import AppError, ErrorCode
from app.infra import cache, flags

router = APIRouter(tags=["reviews"])
Id = Annotated[int, Path(ge=1)]


class ReviewIn(InputModel):
    rating: int = Field(ge=1, le=5)
    title: str = Field(default="", max_length=100)
    body: str = Field(default="", max_length=3000)


class ReviewOut(BaseModel):
    id: int
    product_id: int
    user_id: int
    author_name: str
    rating: int
    title: str
    body: str
    created_at: datetime


class ReviewPage(BaseModel):
    items: list[ReviewOut]
    next_cursor: str | None
    distribution: dict[str, int] | None = None  # {"5": 10, "4": 3, ...}


async def _recalc_rating(conn: asyncpg.Connection, product_id: int) -> None:
    await conn.execute(
        """UPDATE products SET
               rating_count = (SELECT COUNT(*) FROM reviews WHERE product_id = $1),
               rating_avg = COALESCE((SELECT ROUND(AVG(rating)::numeric, 2) FROM reviews WHERE product_id = $1), 0)
           WHERE id = $1""",
        product_id,
    )
    await cache.invalidate(cache.product_key(product_id))


@router.get("/products/{product_id}/reviews", response_model=ReviewPage)
async def list_reviews(product_id: Id, conn: Conn, cursor: Annotated[str | None, Query(max_length=300)] = None,
                       limit: Annotated[int, Query(ge=1, le=50)] = 10):
    c = decode_cursor(cursor, {"created_at", "id"})
    rows = await conn.fetch(
        """SELECT r.id, r.product_id, r.user_id, u.display_name AS author_name, r.rating, r.title, r.body, r.created_at
           FROM reviews r JOIN users u ON u.id = r.user_id
           WHERE r.product_id = $1 AND ($2::timestamptz IS NULL OR (r.created_at, r.id) < ($2, $3))
           ORDER BY r.created_at DESC, r.id DESC LIMIT $4""",
        product_id, parse_dt(c["created_at"]) if c else None, int(c["id"]) if c else 0, limit + 1,
    )
    items, nxt = paginate([dict(r) for r in rows], limit, ["created_at", "id"])
    dist = None
    if cursor is None:
        # generate_series で 1〜5 を作って LEFT JOIN → 0 件の星もちゃんと 0 として出る
        drows = await conn.fetch(
            """SELECT g.rating, COUNT(r.id) AS n FROM generate_series(1, 5) AS g(rating)
               LEFT JOIN reviews r ON r.rating = g.rating AND r.product_id = $1 GROUP BY g.rating ORDER BY g.rating DESC""",
            product_id,
        )
        dist = {str(r["rating"]): r["n"] for r in drows}
    return ReviewPage(items=items, next_cursor=nxt, distribution=dist)


@router.post("/products/{product_id}/reviews", response_model=ReviewOut, status_code=201, responses=errors(403, 404, 409))
async def create_review(product_id: Id, data: ReviewIn, user: CurrentUser, conn: Conn):
    if not await flags.is_enabled("reviews"):
        raise AppError(ErrorCode.FEATURE_DISABLED)
    if not await conn.fetchval("SELECT 1 FROM products WHERE id = $1 AND deleted_at IS NULL", product_id):
        raise AppError(ErrorCode.PRODUCT_NOT_FOUND)
    purchased = await conn.fetchval(
        """SELECT EXISTS (SELECT 1 FROM order_items oi JOIN orders o ON o.id = oi.order_id
                          WHERE oi.product_id = $1 AND o.user_id = $2 AND o.status = 'delivered')""",
        product_id, user.user_id,
    )
    if not purchased:
        raise AppError(ErrorCode.REVIEW_NOT_ALLOWED)
    try:
        async with conn.transaction():
            rid = await conn.fetchval(
                "INSERT INTO reviews (product_id, user_id, rating, title, body) VALUES ($1, $2, $3, $4, $5) RETURNING id",
                product_id, user.user_id, data.rating, data.title, data.body,
            )
            await _recalc_rating(conn, product_id)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.REVIEW_ALREADY_EXISTS)
    return await _get(conn, rid)


async def _get(conn: asyncpg.Connection, review_id: int) -> dict:
    row = await conn.fetchrow(
        """SELECT r.id, r.product_id, r.user_id, u.display_name AS author_name, r.rating, r.title, r.body, r.created_at
           FROM reviews r JOIN users u ON u.id = r.user_id WHERE r.id = $1""", review_id)
    if row is None:
        raise AppError(ErrorCode.REVIEW_NOT_FOUND)
    return dict(row)


@router.delete("/reviews/{review_id}", status_code=204, responses=errors(404))
async def delete_review(review_id: Id, user: CurrentUser, conn: Conn):
    async with conn.transaction():
        # 本人 or 管理者（モデレーション）だけ削除できる
        pid = await conn.fetchval(
            "DELETE FROM reviews WHERE id = $1 AND (user_id = $2 OR $3) RETURNING product_id", review_id, user.user_id, user.is_staff
        )
        if pid is None:
            raise AppError(ErrorCode.REVIEW_NOT_FOUND)
        await _recalc_rating(conn, pid)
