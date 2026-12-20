"""
在庫の操作。EC で最も「同時実行」に気をつける場所。

【売り越し（オーバーセル）を防ぐ】
  ❌ 悪い例: SELECT で在庫を読む → Python で「足りる」と判断 → UPDATE
     → 2 人が同時に最後の 1 個を買うと、両方が「足りる」と判断して -1 個になる
  ✅ 良い例: UPDATE inventory SET reserved = reserved + 1 WHERE on_hand - reserved >= 1
     → 条件付き UPDATE は行ロックを取って 1 つずつ実行されるので、2 人目は 0 行更新になる

【デッドロックを防ぐ】
  A さん: 商品1 → 商品2 の順にロック / B さん: 商品2 → 商品1 の順にロック → お互いを待ち続ける
  → 常に variant_id の昇順でロックすれば、ロックの順番が揃うのでデッドロックしない

【在庫の 3 段階】
  reserve(確保): 注文確定時。reserved += n（まだ on_hand は減らさない）
  commit(確定) : 支払い完了時。on_hand -= n, reserved -= n
  release(解放): キャンセル・支払い期限切れ時。reserved -= n
"""
from typing import Any

import asyncpg

from app.core.errors import AppError, ErrorCode
from app.infra.outbox import add_event

LOW_STOCK_THRESHOLD = 5


async def _movement(conn: asyncpg.Connection, variant_id: int, d_on_hand: int, d_reserved: int, reason: str,
                    ref_type: str | None, ref_id: Any, actor_id: int | None) -> None:
    await conn.execute(
        """INSERT INTO stock_movements (variant_id, delta_on_hand, delta_reserved, reason, ref_type, ref_id, actor_id)
           VALUES ($1, $2, $3, $4, $5, $6, $7)""",
        variant_id, d_on_hand, d_reserved, reason, ref_type, None if ref_id is None else str(ref_id), actor_id,
    )


async def reserve(conn: asyncpg.Connection, items: dict[int, int], ref_type: str, ref_id: Any) -> None:
    """items: {variant_id: 数量}。必ずトランザクション内で呼ぶ。1 つでも足りなければ全体が失敗する。"""
    shortages = []
    for variant_id in sorted(items):  # ← ロック順序を揃える（デッドロック対策）
        qty = items[variant_id]
        ok = await conn.fetchval(
            "UPDATE inventory SET reserved = reserved + $2 WHERE variant_id = $1 AND on_hand - reserved >= $2 RETURNING 1",
            variant_id, qty,
        )
        if ok is None:
            available = await conn.fetchval("SELECT on_hand - reserved FROM inventory WHERE variant_id = $1", variant_id)
            shortages.append({"variant_id": variant_id, "requested": qty, "available": available or 0})
            continue
        await _movement(conn, variant_id, 0, qty, "reserve", ref_type, ref_id, None)
    if shortages:
        raise AppError(ErrorCode.INSUFFICIENT_STOCK, details=shortages)


async def commit(conn: asyncpg.Connection, items: dict[int, int], ref_type: str, ref_id: Any) -> None:
    for variant_id in sorted(items):
        qty = items[variant_id]
        row = await conn.fetchrow(
            """UPDATE inventory SET on_hand = on_hand - $2, reserved = reserved - $2 WHERE variant_id = $1
               RETURNING on_hand - reserved AS available, (SELECT product_id FROM product_variants WHERE id = $1) AS product_id""",
            variant_id, qty,
        )
        await _movement(conn, variant_id, -qty, -qty, "commit", ref_type, ref_id, None)
        await add_event(conn, "inventory.changed", "variant", variant_id, {"variant_id": variant_id, "product_id": row["product_id"]})
        if row["available"] < LOW_STOCK_THRESHOLD:
            await add_event(conn, "inventory.low_stock", "variant", variant_id,
                            {"variant_id": variant_id, "product_id": row["product_id"], "available": row["available"]})


async def release(conn: asyncpg.Connection, items: dict[int, int], ref_type: str, ref_id: Any) -> None:
    for variant_id in sorted(items):
        qty = items[variant_id]
        await conn.execute("UPDATE inventory SET reserved = GREATEST(reserved - $2, 0) WHERE variant_id = $1", variant_id, qty)
        await _movement(conn, variant_id, 0, -qty, "release", ref_type, ref_id, None)


async def restock(conn: asyncpg.Connection, items: dict[int, int], ref_type: str, ref_id: Any) -> None:
    """支払い後のキャンセル（返金）で在庫を戻す。"""
    for variant_id in sorted(items):
        await conn.execute("UPDATE inventory SET on_hand = on_hand + $2 WHERE variant_id = $1", variant_id, items[variant_id])
        await _movement(conn, variant_id, items[variant_id], 0, "restock", ref_type, ref_id, None)


# ---------------------------------------------------------------- 出店者向け
async def list_inventory(conn: asyncpg.Connection, shop_id: int, *, low_stock_only: bool, limit: int, offset: int):
    rows = await conn.fetch(
        """
        SELECT v.id AS variant_id, v.sku, v.name AS variant_name, p.id AS product_id, p.name AS product_name,
               i.on_hand, i.reserved, i.on_hand - i.reserved AS available, i.updated_at, COUNT(*) OVER() AS total_count
        FROM product_variants v
        JOIN products p ON p.id = v.product_id
        JOIN inventory i ON i.variant_id = v.id
        WHERE p.shop_id = $1 AND p.deleted_at IS NULL
          AND (NOT $2 OR i.on_hand - i.reserved < $3)
        ORDER BY available ASC, v.id
        LIMIT $4 OFFSET $5
        """,
        shop_id, low_stock_only, LOW_STOCK_THRESHOLD, limit, offset,
    )
    return [dict(r) for r in rows], (rows[0]["total_count"] if rows else 0)


async def adjust(conn: asyncpg.Connection, shop_id: int, variant_id: int, delta: int, note: str, actor_id: int | None) -> dict:
    async with conn.transaction():
        row = await conn.fetchrow(
            """
            UPDATE inventory i SET on_hand = i.on_hand + $3
            FROM product_variants v JOIN products p ON p.id = v.product_id
            WHERE i.variant_id = $1 AND v.id = i.variant_id AND p.shop_id = $2 AND p.deleted_at IS NULL
              AND i.on_hand + $3 >= i.reserved
            RETURNING i.variant_id, i.on_hand, i.reserved, i.on_hand - i.reserved AS available, p.id AS product_id
            """,
            variant_id, shop_id, delta,
        )
        if row is None:
            exists = await conn.fetchval(
                "SELECT 1 FROM product_variants v JOIN products p ON p.id = v.product_id WHERE v.id = $1 AND p.shop_id = $2",
                variant_id, shop_id,
            )
            raise AppError(ErrorCode.INVENTORY_NEGATIVE if exists else ErrorCode.VARIANT_NOT_FOUND)
        await _movement(conn, variant_id, delta, 0, f"adjust:{note}"[:100], "manual", None, actor_id)
        await add_event(conn, "inventory.changed", "variant", variant_id, {"variant_id": variant_id, "product_id": row["product_id"]})
    return dict(row)


async def bulk_set(conn: asyncpg.Connection, shop_id: int, items: list[dict[str, Any]], actor_id: int | None) -> dict:
    """
    UNNEST で配列をテーブルのように展開し、1 回の UPDATE で数百件を更新する（1 件ずつ UPDATE するより桁違いに速い）。
    他ショップの SKU や、確保済み数を下回る値は更新されず errors に返る。
    """
    skus = [i["sku"] for i in items]
    qtys = [i["on_hand"] for i in items]
    async with conn.transaction():
        updated = await conn.fetch(
            """
            WITH input AS (SELECT * FROM UNNEST($2::text[], $3::int[]) AS t(sku, on_hand)),
            target AS (
                SELECT v.id AS variant_id, v.product_id, input.sku, input.on_hand, i.on_hand AS old_on_hand
                FROM input
                JOIN product_variants v ON v.sku = input.sku
                JOIN products p ON p.id = v.product_id AND p.shop_id = $1 AND p.deleted_at IS NULL
                JOIN inventory i ON i.variant_id = v.id
                WHERE input.on_hand >= i.reserved
                FOR UPDATE OF i
            )
            UPDATE inventory i SET on_hand = target.on_hand
            FROM target WHERE i.variant_id = target.variant_id
            RETURNING target.sku, target.variant_id, target.product_id, target.on_hand, target.old_on_hand
            """,
            shop_id, skus, qtys,
        )
        for r in updated:
            await _movement(conn, r["variant_id"], r["on_hand"] - r["old_on_hand"], 0, "bulk_set", "api", None, actor_id)
            await add_event(conn, "inventory.changed", "variant", r["variant_id"],
                            {"variant_id": r["variant_id"], "product_id": r["product_id"]})
    done = {r["sku"] for r in updated}
    return {"updated": len(done), "errors": [{"sku": s, "message": "SKU が存在しないか、確保済み数を下回っています。"}
                                             for s in skus if s not in done]}


async def movements(conn: asyncpg.Connection, shop_id: int, variant_id: int, limit: int) -> list[dict]:
    rows = await conn.fetch(
        """SELECT m.id, m.delta_on_hand, m.delta_reserved, m.reason, m.ref_type, m.ref_id, m.actor_id, m.created_at
           FROM stock_movements m JOIN product_variants v ON v.id = m.variant_id JOIN products p ON p.id = v.product_id
           WHERE m.variant_id = $1 AND p.shop_id = $2 ORDER BY m.created_at DESC, m.id DESC LIMIT $3""",
        variant_id, shop_id, limit,
    )
    return [dict(r) for r in rows]
