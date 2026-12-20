"""API キー（収集装置・EMS 用）の SQL。"""
import asyncpg

from app.models.user import ApiKey, ApiKeyCredential

KEY_COLUMNS = "id, name, prefix, scopes, last_used_at, revoked_at, created_at"


async def find_credential_by_prefix(conn: asyncpg.Connection, prefix: str) -> ApiKeyCredential | None:
    return ApiKeyCredential.from_optional(await conn.fetchrow(
        "SELECT id, name, key_hash, scopes, revoked_at FROM api_keys WHERE prefix = $1", prefix))


async def touch(conn: asyncpg.Connection, key_id: int) -> None:
    await conn.execute("UPDATE api_keys SET last_used_at = now() WHERE id = $1", key_id)


async def list_all(conn: asyncpg.Connection) -> list[ApiKey]:
    return ApiKey.from_records(await conn.fetch(f"SELECT {KEY_COLUMNS} FROM api_keys ORDER BY id DESC"))


async def insert(conn: asyncpg.Connection, *, name: str, prefix: str, key_hash: str, scopes: list[str], created_by: int) -> ApiKey:
    return ApiKey.from_record(await conn.fetchrow(
        f"""INSERT INTO api_keys (name, prefix, key_hash, scopes, created_by) VALUES ($1, $2, $3, $4, $5)
            RETURNING {KEY_COLUMNS}""",
        name, prefix, key_hash, scopes, created_by))


async def revoke(conn: asyncpg.Connection, key_id: int) -> bool:
    return await conn.fetchval(
        "UPDATE api_keys SET revoked_at = now() WHERE id = $1 AND revoked_at IS NULL RETURNING id", key_id) is not None
