"""
開発用サンプルデータ。 使い方: python -m scripts.seed

ユーザー（パスワードはすべて Password123）:
  admin@example.com   プラットフォーム管理者
  alice@example.com   ショップ「Alice Apparel」のオーナー
  bob@example.com     Alice Apparel のスタッフ ／ ショップ「Bob Foods」のオーナー
  carol@example.com   購入者（住所登録済み）
クーポン: WELCOME10（Alice Apparel で 10% オフ）
"""
import asyncio
import json

import asyncpg

from app.core.config import get_settings
from app.core.security import hash_password

CATEGORIES = [
    (1, None, "ファッション", "fashion"), (2, 1, "トップス", "tops"), (3, 2, "Tシャツ", "tshirts"), (4, 2, "パーカー", "hoodies"),
    (5, 1, "バッグ", "bags"), (6, None, "食品", "food"), (7, 6, "お菓子", "sweets"), (8, 6, "コーヒー・お茶", "drinks"),
]
PRODUCTS = {
    "alice-apparel": [
        ("オーガニックコットン Tシャツ", 3, "肌ざわりの良い定番Tシャツ。", [("white", "ホワイト / M", 2980, 30), ("black", "ブラック / M", 2980, 3)]),
        ("ヘビーウェイト パーカー", 4, "冬でも暖かい厚手のパーカー。", [("gray", "グレー / L", 7800, 12)]),
        ("キャンバス トートバッグ", 5, "A4 が入る丈夫なトート。", [("natural", "ナチュラル", 3500, 20)]),
        ("リネン シャツ", 2, "夏にぴったりのリネン素材。", [("blue", "ブルー / M", 5900, 0)]),
    ],
    "bob-foods": [
        ("職人のチョコレート詰め合わせ", 7, "カカオ 70% のビターチョコ 12 粒。", [("12", "12粒", 2400, 50)]),
        ("スペシャルティコーヒー 200g", 8, "浅煎りのエチオピア産。", [("beans", "豆", 1800, 40), ("ground", "粉", 1800, 25)]),
        ("抹茶フィナンシェ 6個入り", 7, "京都宇治抹茶を使用。", [("6", "6個", 1500, 4)]),
    ],
}


async def main() -> None:
    conn = await asyncpg.connect(get_settings().database_url)
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
    try:
        if await conn.fetchval("SELECT COUNT(*) FROM users") > 0:
            print("既にデータがあるのでスキップしました")
            return
        pw = hash_password("Password123")
        async with conn.transaction():
            await conn.executemany("INSERT INTO categories (id, parent_id, name, slug) VALUES ($1, $2, $3, $4)", CATEGORIES)
            await conn.execute("SELECT setval('categories_id_seq', 100)")
            uid = {}
            for email, name, role in [("admin@example.com", "管理者", "admin"), ("alice@example.com", "Alice", "customer"),
                                      ("bob@example.com", "Bob", "customer"), ("carol@example.com", "Carol", "customer")]:
                uid[email] = await conn.fetchval(
                    "INSERT INTO users (email, password_hash, display_name, role, email_verified_at) VALUES ($1, $2, $3, $4, now()) RETURNING id",
                    email, pw, name, role)
            shops = {}
            for slug, name, owner in [("alice-apparel", "Alice Apparel", "alice@example.com"), ("bob-foods", "Bob Foods", "bob@example.com")]:
                shops[slug] = await conn.fetchval(
                    "INSERT INTO shops (slug, name, description, status, owner_id) VALUES ($1, $2, $3, 'active', $4) RETURNING id",
                    slug, name, f"{name} の公式ショップです。", uid[owner])
                await conn.execute("INSERT INTO shop_members (shop_id, user_id, role) VALUES ($1, $2, 'owner')", shops[slug], uid[owner])
            await conn.execute("INSERT INTO shop_members (shop_id, user_id, role) VALUES ($1, $2, 'staff')", shops["alice-apparel"], uid["bob@example.com"])
            for slug, items in PRODUCTS.items():
                for pname, cat, desc, variants in items:
                    pid = await conn.fetchval(
                        "INSERT INTO products (shop_id, category_id, name, description, status) VALUES ($1, $2, $3, $4, 'published') RETURNING id",
                        shops[slug], cat, pname, desc)
                    for code, vname, price, stock in variants:
                        vid = await conn.fetchval(
                            "INSERT INTO product_variants (product_id, sku, name, price) VALUES ($1, $2, $3, $4) RETURNING id",
                            pid, f"{slug[:3].upper()}-{pid}-{code}".upper(), vname, price)
                        await conn.execute("INSERT INTO inventory (variant_id, on_hand) VALUES ($1, $2)", vid, stock)
                    await conn.execute("UPDATE products SET min_price = (SELECT MIN(price) FROM product_variants WHERE product_id = $1) WHERE id = $1", pid)
            await conn.execute(
                "INSERT INTO coupons (shop_id, code, kind, value, min_subtotal, usage_limit, per_user_limit) VALUES ($1, 'WELCOME10', 'percent', 10, 3000, 100, 1)",
                shops["alice-apparel"])
            await conn.execute(
                """INSERT INTO addresses (user_id, name, postal_code, prefecture, city, line1, phone, is_default)
                   VALUES ($1, 'キャロル', '150-0001', '東京都', '渋谷区', '神宮前1-2-3', '03-0000-0000', TRUE)""",
                uid["carol@example.com"])
        print("サンプルデータを投入しました（パスワード: Password123）")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
