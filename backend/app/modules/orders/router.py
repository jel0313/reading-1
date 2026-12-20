"""注文 API（購入者向け / 出店者向け）。"""
import csv
import io
import uuid
from collections.abc import AsyncIterator
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.api.deps import (
    Conn,
    CurrentUser,
    IdempotencyKey,
    ShopContext,
    limit_by_user,
    shop_perm,
)
from app.api.schemas import CursorPage, errors
from app.core.permissions import Perm
from app.infra.db import get_pool
from app.infra.idempotency import run_idempotent
from app.modules.orders import service
from app.modules.orders.schemas import (
    CancelIn,
    CheckoutIn,
    CheckoutOut,
    CheckoutPreview,
    OrderOut,
    OrderStatus,
    OrderSummary,
    ShipIn,
)

router = APIRouter(tags=["orders"])
Id = Annotated[int, Path(ge=1)]


@router.post("/checkout/preview", response_model=CheckoutPreview, responses=errors(404, 409, 422))
async def checkout_preview(data: CheckoutIn, user: CurrentUser, conn: Conn):
    """注文確定前の金額確認（在庫は確保しない）。"""
    return await service.preview(conn, user, data.coupon_codes)


@router.post("/checkout", response_model=CheckoutOut, status_code=201,
             dependencies=[Depends(limit_by_user("checkout", 10, 60))], responses=errors(400, 403, 404, 409, 422))
async def checkout(data: CheckoutIn, request: Request, user: CurrentUser, conn: Conn, idempotency_key: IdempotencyKey = None):
    """
    注文確定。**Idempotency-Key ヘッダー必須**（例: crypto.randomUUID() の値）。
    同じキーで再送すると、2 回目以降は 1 回目の結果がそのまま返る（Idempotent-Replayed: true）。
    """
    async def handler():
        result = await service.checkout(conn, user, data.address_id, data.coupon_codes)
        return 201, CheckoutOut.model_validate(result).model_dump(mode="json")

    status, body, replayed = await run_idempotent(
        conn, user_id=user.user_id, key=idempotency_key, method="POST", path=request.url.path,
        body=data.model_dump(), handler=handler,
    )
    return JSONResponse(body, status_code=status, headers={"Idempotent-Replayed": "true" if replayed else "false"})


@router.get("/checkouts/{checkout_id}", response_model=CheckoutOut, responses=errors(404))
async def get_checkout(checkout_id: uuid.UUID, user: CurrentUser, conn: Conn):
    return await service.get_checkout(conn, user.user_id, checkout_id)


@router.get("/orders", response_model=CursorPage[OrderSummary], responses=errors(400))
async def my_orders(user: CurrentUser, conn: Conn, status: OrderStatus | None = None,
                    cursor: Annotated[str | None, Query(max_length=300)] = None,
                    limit: Annotated[int, Query(ge=1, le=50)] = 20):
    items, nxt = await service.list_orders(conn, user_id=user.user_id, status=status, cursor=cursor, limit=limit)
    return CursorPage(items=items, next_cursor=nxt)


@router.get("/orders/{order_id}", response_model=OrderOut, responses=errors(404))
async def my_order(order_id: Id, user: CurrentUser, conn: Conn):
    return await service.get_my_order(conn, user.user_id, order_id)


@router.post("/orders/{order_id}/cancel", response_model=OrderOut, responses=errors(404, 409))
async def cancel_order(order_id: Id, data: CancelIn, user: CurrentUser, conn: Conn):
    return await service.cancel_by_customer(conn, user, order_id, data.reason)


# ---------------------------------------------------------------- 出店者向け
OrderRead = Annotated[ShopContext, Depends(shop_perm(Perm.ORDER_READ))]
OrderFulfill = Annotated[ShopContext, Depends(shop_perm(Perm.ORDER_FULFILL))]
OrderRefund = Annotated[ShopContext, Depends(shop_perm(Perm.ORDER_REFUND))]


@router.get("/shops/{shop_id}/orders", response_model=CursorPage[OrderSummary])
async def shop_orders(ctx: OrderRead, conn: Conn, status: OrderStatus | None = None,
                      cursor: Annotated[str | None, Query(max_length=300)] = None,
                      limit: Annotated[int, Query(ge=1, le=100)] = 20):
    items, nxt = await service.list_orders(conn, shop_id=ctx.shop_id, status=status, cursor=cursor, limit=limit)
    return CursorPage(items=items, next_cursor=nxt)


@router.get("/shops/{shop_id}/orders/export.csv", response_class=StreamingResponse,
            responses={200: {"content": {"text/csv": {}}}})
async def export_orders(ctx: OrderRead, date_from: date, date_to: date):
    """
    CSV エクスポート（ストリーミング）。
    10 万件を一度にメモリへ読むとサーバーが落ちるので、サーバーサイドカーソルで少しずつ読みながら送る。
    """
    pool = get_pool()

    async def rows() -> AsyncIterator[str]:
        buf = io.StringIO()
        writer = csv.writer(buf)
        buf.write("\ufeff")  # Excel で文字化けしないよう BOM を付ける
        writer.writerow(["order_number", "status", "created_at", "subtotal", "discount", "shipping_fee", "tax", "total", "items"])
        yield buf.getvalue()
        async with pool.acquire() as conn:
            async with conn.transaction():  # カーソルはトランザクション内でのみ使える
                async for r in conn.cursor(
                    """SELECT o.order_number, o.status, o.created_at, o.subtotal, o.discount, o.shipping_fee, o.tax, o.total,
                              (SELECT string_agg(sku || ' x' || quantity, ' / ' ORDER BY id) FROM order_items WHERE order_id = o.id) AS items
                       FROM orders o WHERE o.shop_id = $1 AND o.created_at >= $2 AND o.created_at < ($3::date + 1)
                       ORDER BY o.created_at""",
                    ctx.shop_id, date_from, date_to, prefetch=500,
                ):
                    buf.seek(0)
                    buf.truncate()
                    writer.writerow([r["order_number"], r["status"], r["created_at"].isoformat(), r["subtotal"], r["discount"],
                                     r["shipping_fee"], r["tax"], r["total"], r["items"]])
                    yield buf.getvalue()

    filename = f"orders_{ctx.shop_id}_{date_from}_{date_to}.csv"
    return StreamingResponse(rows(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/shops/{shop_id}/orders/{order_id}", response_model=OrderOut, responses=errors(404))
async def shop_order(order_id: Id, ctx: OrderRead, conn: Conn):
    return await service.get_shop_order(conn, ctx.shop_id, order_id)


@router.post("/shops/{shop_id}/orders/{order_id}/process", response_model=OrderOut, responses=errors(404, 409))
async def process_order(order_id: Id, ctx: OrderFulfill, conn: Conn):
    return await service.shop_transition(conn, ctx, order_id, "processing")


@router.post("/shops/{shop_id}/orders/{order_id}/ship", response_model=OrderOut, responses=errors(404, 409))
async def ship_order(order_id: Id, data: ShipIn, ctx: OrderFulfill, conn: Conn):
    return await service.shop_transition(conn, ctx, order_id, "shipped", carrier=data.carrier, tracking=data.tracking_number)


@router.post("/shops/{shop_id}/orders/{order_id}/deliver", response_model=OrderOut, responses=errors(404, 409))
async def deliver_order(order_id: Id, ctx: OrderFulfill, conn: Conn):
    return await service.shop_transition(conn, ctx, order_id, "delivered")


@router.post("/shops/{shop_id}/orders/{order_id}/refund", response_model=OrderOut, responses=errors(403, 404, 409))
async def refund_order(order_id: Id, data: CancelIn, ctx: OrderRefund, conn: Conn):
    return await service.shop_transition(conn, ctx, order_id, "refunded", note=data.reason)
