"""しきい値の SQL。"""
from decimal import Decimal

import asyncpg

from app.models.telemetry import Threshold


async def list_all(conn: asyncpg.Connection) -> list[Threshold]:
    return Threshold.from_records(await conn.fetch("SELECT * FROM threshold_rules ORDER BY metric"))


async def by_metric(conn: asyncpg.Connection) -> dict[str, Threshold]:
    return {t.metric: t for t in await list_all(conn)}


async def update(conn: asyncpg.Connection, metric: str, warning: Decimal, critical: Decimal) -> Threshold | None:
    return Threshold.from_optional(await conn.fetchrow(
        "UPDATE threshold_rules SET warning = $2, critical = $3, updated_at = now() WHERE metric = $1 RETURNING *",
        metric, warning, critical))
