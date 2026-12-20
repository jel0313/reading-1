"""
開発用のサンプルデータを投入する。

使い方:  python -m scripts.seed
作成されるユーザー（パスワードはすべて Password123）:
  admin@example.com  (管理者)
  alice@example.com  (プロジェクトのオーナー)
  bob@example.com    (プロジェクトのメンバー)
"""
import asyncio

import asyncpg

from app.core.config import get_settings
from app.core.security import hash_password

USERS = [
    ("admin@example.com", "管理者", "admin"),
    ("alice@example.com", "Alice", "user"),
    ("bob@example.com", "Bob", "user"),
]


async def main() -> None:
    conn = await asyncpg.connect(get_settings().database_url)
    try:
        if await conn.fetchval("SELECT COUNT(*) FROM users") > 0:
            print("既にデータがあるのでスキップしました")
            return
        pw = hash_password("Password123")
        ids = {}
        async with conn.transaction():
            for email, name, role in USERS:
                ids[email] = await conn.fetchval(
                    "INSERT INTO users (email, password_hash, display_name, role) VALUES ($1,$2,$3,$4) RETURNING id",
                    email, pw, name, role,
                )
            alice, bob = ids["alice@example.com"], ids["bob@example.com"]
            pid = await conn.fetchval(
                "INSERT INTO projects (name, description, owner_id) VALUES ($1,$2,$3) RETURNING id",
                "Webサイトリニューアル", "コーポレートサイトの刷新プロジェクト", alice,
            )
            # executemany: 同じ SQL を複数の値で実行
            await conn.executemany(
                "INSERT INTO project_members (project_id, user_id, role) VALUES ($1,$2,$3)",
                [(pid, alice, "owner"), (pid, bob, "member")],
            )
            await conn.executemany(
                """INSERT INTO tasks (project_id, title, status, priority, assignee_id, due_date, created_by)
                   VALUES ($1,$2,$3,$4,$5, CURRENT_DATE + $6::int, $7)""",
                [
                    (pid, "要件定義", "done", 1, alice, -10, alice),
                    (pid, "デザインカンプ作成", "doing", 1, bob, 3, alice),
                    (pid, "API 設計", "todo", 2, alice, 7, alice),
                    (pid, "期限切れのタスク例", "todo", 3, bob, -1, bob),
                ],
            )
        print("サンプルデータを投入しました（パスワード: Password123）")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
