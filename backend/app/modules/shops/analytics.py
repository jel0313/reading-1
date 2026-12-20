"""ショップの売上分析 API（analytics:read 権限）。"""
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import Conn, ShopContext, shop_perm
from app.core.permissions import Perm

router = APIRouter(prefix="/shops/{shop_id}/analytics", tags=["analytics"])


@router.get("/sales")
async def sales(ctx: Annotated[ShopContext, Depends(shop_perm(Perm.ANALYTICS_READ))], conn: Conn,
                days: Annotated[int, Query(ge=7, le=365)] = 30) -> dict[str, Any]:
    daily = await conn.fetch(
        """
        SELECT d::date AS day, COALESCE(SUM(o.total), 0)::bigint AS revenue, COUNT(o.id) AS orders,
               -- ウィンドウ関数で「直近 7 日の移動平均」を計算（日ごとのブレをならしたトレンド）
               ROUND(AVG(COALESCE(SUM(o.total), 0)) OVER (ORDER BY d ROWS BETWEEN 6 PRECEDING AND CURRENT ROW))::bigint AS revenue_7d_avg
        FROM generate_series(CURRENT_DATE - ($2::int - 1), CURRENT_DATE, interval '1 day') AS d
        LEFT JOIN orders o ON o.shop_id = $1 AND date_trunc('day', o.paid_at) = d
                          AND o.status NOT IN ('cancelled', 'refunded', 'pending_payment')
        GROUP BY d ORDER BY d
        """,
        ctx.shop_id, days,
    )
    summary = await conn.fetchrow(
        """SELECT COALESCE(SUM(total), 0)::bigint AS revenue, COUNT(*) AS orders,
                  COALESCE(ROUND(AVG(total)), 0)::bigint AS average_order_value,
                  COUNT(DISTINCT user_id) AS customers
           FROM orders WHERE shop_id = $1 AND paid_at >= now() - make_interval(days => $2)
             AND status NOT IN ('cancelled', 'refunded', 'pending_payment')""",
        ctx.shop_id, days,
    )
    # RANK(): 売上順位（同額なら同順位）
    ranking = await conn.fetch(
        """SELECT oi.product_id, oi.product_name, SUM(oi.quantity) AS quantity, SUM(oi.line_total)::bigint AS revenue,
                  RANK() OVER (ORDER BY SUM(oi.line_total) DESC) AS rank
           FROM order_items oi JOIN orders o ON o.id = oi.order_id
           WHERE o.shop_id = $1 AND o.paid_at >= now() - make_interval(days => $2) AND o.status NOT IN ('cancelled', 'refunded')
           GROUP BY oi.product_id, oi.product_name ORDER BY rank LIMIT 10""",
        ctx.shop_id, days,
    )
    return {"daily": [dict(r) for r in daily], "summary": dict(summary), "top_products": [dict(r) for r in ranking]}
