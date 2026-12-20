"""
管理画面 API（/api/v1/admin/*）。admin は全操作、support は閲覧のみ。

見どころ:
- generate_series で「売上 0 円の日」も含めた日別グラフ用データを作る
- date_trunc による日単位の集計
- デッドレター（失敗し続けたジョブ）の確認と再実行
"""
from datetime import datetime
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Path, Query
from pydantic import BaseModel, Field

from app.api.deps import AdminUser, Conn, StaffUser
from app.api.pagination import decode_cursor, paginate, parse_dt
from app.api.schemas import CursorPage, InputModel, OffsetPage, errors
from app.api.sql import Where
from app.core.errors import AppError, ErrorCode
from app.infra import cache, flags
from app.infra.audit import audit
from app.modules.catalog.repo import escape_like
from app.modules.notifications.service import notify
from app.modules.users import repo as users_repo
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/admin", tags=["admin"])
Id = Annotated[int, Path(ge=1)]


# ---------------------------------------------------------------- ダッシュボード
@router.get("/dashboard")
async def dashboard(_: StaffUser, conn: Conn, days: Annotated[int, Query(ge=7, le=90)] = 30) -> dict[str, Any]:
    daily = await conn.fetch(
        """
        SELECT d::date AS day,
               COALESCE(SUM(o.total), 0)::bigint AS gmv,
               COUNT(o.id) AS orders
        FROM generate_series(CURRENT_DATE - ($1::int - 1), CURRENT_DATE, interval '1 day') AS d
        LEFT JOIN orders o ON date_trunc('day', o.paid_at) = d AND o.status NOT IN ('cancelled', 'refunded', 'pending_payment')
        GROUP BY d ORDER BY d
        """,
        days,
    )
    by_status = await conn.fetch("SELECT status, COUNT(*) AS n FROM orders GROUP BY status ORDER BY n DESC")
    top_products = await conn.fetch(
        """SELECT oi.product_id, oi.product_name, SUM(oi.quantity) AS quantity, SUM(oi.line_total)::bigint AS revenue
           FROM order_items oi JOIN orders o ON o.id = oi.order_id
           WHERE o.paid_at >= now() - make_interval(days => $1) AND o.status NOT IN ('cancelled', 'refunded')
           GROUP BY oi.product_id, oi.product_name ORDER BY revenue DESC LIMIT 10""",
        days,
    )
    totals = await conn.fetchrow(
        """SELECT (SELECT COUNT(*) FROM users) AS users, (SELECT COUNT(*) FROM shops WHERE status = 'active') AS active_shops,
                  (SELECT COUNT(*) FROM shops WHERE status = 'pending') AS pending_shops,
                  (SELECT COUNT(*) FROM products WHERE status = 'published' AND deleted_at IS NULL) AS published_products,
                  (SELECT COUNT(*) FROM jobs WHERE status = 'dead') AS dead_jobs,
                  (SELECT COUNT(*) FROM outbox_events WHERE published_at IS NULL) AS outbox_backlog"""
    )
    return {"daily": [dict(r) for r in daily], "orders_by_status": [dict(r) for r in by_status],
            "top_products": [dict(r) for r in top_products], "totals": dict(totals)}


# ---------------------------------------------------------------- ユーザー
class AdminUserUpdate(InputModel):
    role: Literal["customer", "support", "admin"] | None = None
    status: Literal["active", "suspended"] | None = None


@router.get("/users", response_model=OffsetPage[UserOut])
async def list_users(_: StaffUser, conn: Conn, q: Annotated[str | None, Query(max_length=100)] = None,
                     role: str | None = None, status: str | None = None,
                     limit: Annotated[int, Query(ge=1, le=100)] = 20, offset: Annotated[int, Query(ge=0)] = 0):
    w = Where()
    if q:
        w.add("(email::text ILIKE '%' || {} || '%' ESCAPE '\\' OR display_name ILIKE '%' || {} || '%' ESCAPE '\\')",
              escape_like(q), escape_like(q))
    if role:
        w.add("role = {}", role)
    if status:
        w.add("status = {}", status)
    lim, off = w.param(limit), w.param(offset)
    rows = await conn.fetch(
        f"SELECT {users_repo.PUBLIC}, COUNT(*) OVER() AS total_count FROM users WHERE {w.sql} ORDER BY id DESC LIMIT {lim} OFFSET {off}",
        *w.params,
    )
    return OffsetPage(items=[dict(r) for r in rows], total=rows[0]["total_count"] if rows else 0, limit=limit, offset=offset)


@router.patch("/users/{user_id}", response_model=UserOut, responses=errors(403, 404))
async def update_user(user_id: Id, data: AdminUserUpdate, admin: AdminUser, conn: Conn):
    fields = data.model_dump(exclude_none=True)
    if user_id == admin.user_id and fields:
        raise AppError(ErrorCode.PERMISSION_DENIED, "自分自身の権限・状態は変更できません。")
    async with conn.transaction():
        row = await users_repo.update(conn, user_id, fields)
        if row is None:
            raise AppError(ErrorCode.USER_NOT_FOUND)
        if fields.get("status") == "suspended":
            await users_repo.revoke_all_sessions(conn, user_id)  # 停止したら即ログアウト
        await audit(conn, "admin.user_updated", actor_id=admin.user_id, ip=admin.ip, target_type="user", target_id=user_id, detail=fields)
    return dict(row)


# ---------------------------------------------------------------- ショップ審査
class ShopAdminOut(BaseModel):
    id: int
    slug: str
    name: str
    status: str
    owner_id: int
    owner_email: str
    product_count: int
    created_at: datetime


@router.get("/shops", response_model=list[ShopAdminOut])
async def list_shops(_: StaffUser, conn: Conn, status: Literal["pending", "active", "suspended"] | None = None):
    rows = await conn.fetch(
        """SELECT s.id, s.slug, s.name, s.status, s.owner_id, u.email AS owner_email, s.created_at,
                  (SELECT COUNT(*) FROM products p WHERE p.shop_id = s.id AND p.deleted_at IS NULL) AS product_count
           FROM shops s JOIN users u ON u.id = s.owner_id WHERE ($1::text IS NULL OR s.status = $1) ORDER BY s.created_at DESC""",
        status,
    )
    return [dict(r) for r in rows]


class ShopStatusIn(InputModel):
    status: Literal["active", "suspended"]
    reason: str = Field(default="", max_length=500)


@router.post("/shops/{shop_id}/status", response_model=list[ShopAdminOut], responses=errors(404))
async def set_shop_status(shop_id: Id, data: ShopStatusIn, admin: AdminUser, conn: Conn):
    async with conn.transaction():
        owner = await conn.fetchval("UPDATE shops SET status = $2 WHERE id = $1 RETURNING owner_id", shop_id, data.status)
        if owner is None:
            raise AppError(ErrorCode.SHOP_NOT_FOUND)
        await audit(conn, "admin.shop_status", actor_id=admin.user_id, shop_id=shop_id, detail=data.model_dump())
        title = "ショップが承認されました" if data.status == "active" else "ショップが停止されました"
        await notify(conn, owner, "shop.status", title, data.reason, {"shop_id": shop_id})
    # ショップの公開状態が変わると商品詳細の表示可否も変わるのでキャッシュを消す
    ids = await conn.fetch("SELECT id FROM products WHERE shop_id = $1", shop_id)
    await cache.invalidate(*[cache.product_key(r["id"]) for r in ids])
    return await list_shops(admin, conn, None)


# ---------------------------------------------------------------- 監査ログ
class AuditOut(BaseModel):
    id: int
    actor_id: int | None
    actor_type: str
    shop_id: int | None
    action: str
    target_type: str | None
    target_id: str | None
    ip_address: str | None
    request_id: str | None
    detail: dict[str, Any]
    created_at: datetime


@router.get("/audit-logs", response_model=CursorPage[AuditOut])
async def audit_logs(_: StaffUser, conn: Conn, action: str | None = None, actor_id: int | None = None,
                     shop_id: int | None = None, cursor: Annotated[str | None, Query(max_length=300)] = None,
                     limit: Annotated[int, Query(ge=1, le=200)] = 50):
    w = Where()
    if action:
        w.add("action LIKE {} || '%' ESCAPE '\\'", escape_like(action))  # 前方一致（"order." で注文系すべて）
    if actor_id:
        w.add("actor_id = {}", actor_id)
    if shop_id:
        w.add("shop_id = {}", shop_id)
    c = decode_cursor(cursor, {"created_at", "id"})
    if c:
        w.add("(created_at, id) < ({}, {})", parse_dt(c["created_at"]), int(c["id"]))
    lim = w.param(limit + 1)
    rows = await conn.fetch(f"SELECT * FROM audit_logs WHERE {w.sql} ORDER BY created_at DESC, id DESC LIMIT {lim}", *w.params)
    items, nxt = paginate([dict(r) for r in rows], limit, ["created_at", "id"])
    return CursorPage(items=items, next_cursor=nxt)


# ---------------------------------------------------------------- 機能フラグ
class FlagIn(InputModel):
    enabled: bool


@router.get("/feature-flags")
async def get_flags(_: StaffUser, conn: Conn) -> list[dict[str, Any]]:
    return [dict(r) for r in await conn.fetch("SELECT key, enabled, description, updated_at FROM feature_flags ORDER BY key")]


@router.put("/feature-flags/{key}", responses=errors(404))
async def put_flag(key: str, data: FlagIn, admin: AdminUser, conn: Conn) -> dict[str, Any]:
    if not await conn.fetchval("SELECT 1 FROM feature_flags WHERE key = $1", key):
        raise AppError(ErrorCode.ROUTE_NOT_FOUND, "フラグが存在しません。")
    await flags.set_flag(conn, key, data.enabled)
    await audit(conn, "admin.flag_changed", actor_id=admin.user_id, target_type="flag", target_id=key, detail=data.model_dump())
    return {"key": key, "enabled": data.enabled}


# ---------------------------------------------------------------- ジョブ（デッドレターキュー）
@router.get("/jobs")
async def list_jobs(_: StaffUser, conn: Conn, status: Literal["queued", "running", "succeeded", "dead"] = "dead",
                    limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[dict[str, Any]]:
    rows = await conn.fetch(
        "SELECT id, type, payload, status, attempts, max_attempts, run_at, last_error, created_at, finished_at "
        "FROM jobs WHERE status = $1 ORDER BY id DESC LIMIT $2", status, limit)
    return [dict(r) for r in rows]


@router.post("/jobs/{job_id}/retry", responses=errors(404))
async def retry_job(job_id: Id, admin: AdminUser, conn: Conn) -> dict[str, Any]:
    """原因を直した後に、失敗したジョブをもう一度キューに戻す。"""
    r = await conn.execute(
        "UPDATE jobs SET status = 'queued', attempts = 0, run_at = now(), last_error = NULL WHERE id = $1 AND status = 'dead'", job_id)
    if not r.endswith(" 1"):
        raise AppError(ErrorCode.ROUTE_NOT_FOUND, "再実行できるジョブが見つかりません。")
    await audit(conn, "admin.job_retried", actor_id=admin.user_id, target_type="job", target_id=job_id)
    return {"id": job_id, "status": "queued"}


# ---------------------------------------------------------------- カテゴリ管理
class CategoryIn(InputModel):
    name: str = Field(min_length=1, max_length=50)
    slug: str = Field(pattern=r"^[a-z0-9-]{2,50}$")
    parent_id: int | None = None
    sort_order: int = 0


@router.post("/categories", status_code=201, responses=errors(404, 409))
async def create_category(data: CategoryIn, admin: AdminUser, conn: Conn) -> dict[str, Any]:
    try:
        row = await conn.fetchrow(
            "INSERT INTO categories (name, slug, parent_id, sort_order) VALUES ($1, $2, $3, $4) RETURNING id, name, slug, parent_id",
            data.name, data.slug, data.parent_id, data.sort_order)
    except asyncpg.ForeignKeyViolationError:
        raise AppError(ErrorCode.CATEGORY_NOT_FOUND)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.CONFLICT, "この slug は既に使われています。")
    await cache.invalidate(cache.CATEGORY_TREE_KEY)
    return dict(row)


@router.delete("/categories/{category_id}", status_code=204, responses=errors(404, 409))
async def delete_category(category_id: Id, admin: AdminUser, conn: Conn):
    try:
        r = await conn.execute("DELETE FROM categories WHERE id = $1", category_id)
    except asyncpg.ForeignKeyViolationError:  # 子カテゴリがある（ON DELETE RESTRICT）
        raise AppError(ErrorCode.CONFLICT, "子カテゴリがあるため削除できません。")
    if not r.endswith(" 1"):
        raise AppError(ErrorCode.CATEGORY_NOT_FOUND)
    await cache.invalidate(cache.CATEGORY_TREE_KEY)
