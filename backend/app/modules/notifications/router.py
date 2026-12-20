"""
通知 API と WebSocket。

【WebSocket の認証: ワンタイムチケット方式】
ブラウザの WebSocket API は Authorization ヘッダーを付けられない。
JWT を URL（?token=...）に付けると、サーバーやプロキシのアクセスログに残ってしまう。
→ ① 通常の API で「30 秒だけ有効な使い捨てチケット」をもらう
  ② ws://.../ws?ticket=xxx で接続 → サーバーはチケットを Redis から取り出して（GETDEL）消す

【WebSocket と Redis Pub/Sub】
  接続中は Redis の "user:{id}" チャンネルを購読し、届いたメッセージをそのままブラウザへ流す。
"""
import asyncio
import contextlib
import json
import logging
import secrets
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from app.api.deps import Conn, CurrentUser
from app.api.pagination import decode_cursor, paginate, parse_dt
from app.api.schemas import errors
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra.metrics import WS_CONNECTIONS
from app.infra.pubsub import user_channel
from app.infra.redis import get_redis

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    id: int
    type: str
    title: str
    body: str
    data: dict[str, Any]
    read_at: datetime | None
    created_at: datetime


class NotificationPage(BaseModel):
    items: list[NotificationOut]
    next_cursor: str | None
    unread_count: int


@router.get("", response_model=NotificationPage)
async def list_notifications(user: CurrentUser, conn: Conn, unread_only: bool = False,
                             cursor: Annotated[str | None, Query(max_length=300)] = None,
                             limit: Annotated[int, Query(ge=1, le=50)] = 20):
    c = decode_cursor(cursor, {"created_at", "id"})
    rows = await conn.fetch(
        """SELECT id, type, title, body, data, read_at, created_at FROM notifications
           WHERE user_id = $1 AND (NOT $2 OR read_at IS NULL)
             AND ($3::timestamptz IS NULL OR (created_at, id) < ($3, $4))
           ORDER BY created_at DESC, id DESC LIMIT $5""",
        user.user_id, unread_only, parse_dt(c["created_at"]) if c else None, int(c["id"]) if c else 0, limit + 1,
    )
    items, nxt = paginate([dict(r) for r in rows], limit, ["created_at", "id"])
    unread = await conn.fetchval("SELECT COUNT(*) FROM notifications WHERE user_id = $1 AND read_at IS NULL", user.user_id)
    return NotificationPage(items=items, next_cursor=nxt, unread_count=unread)


@router.post("/{notification_id}/read", status_code=204, responses=errors(404))
async def mark_read(notification_id: Annotated[int, Path(ge=1)], user: CurrentUser, conn: Conn):
    r = await conn.execute("UPDATE notifications SET read_at = COALESCE(read_at, now()) WHERE id = $1 AND user_id = $2",
                           notification_id, user.user_id)
    if not r.endswith(" 1"):
        raise AppError(ErrorCode.NOTIFICATION_NOT_FOUND)


@router.post("/read-all", status_code=204)
async def mark_all_read(user: CurrentUser, conn: Conn):
    await conn.execute("UPDATE notifications SET read_at = now() WHERE user_id = $1 AND read_at IS NULL", user.user_id)


class TicketOut(BaseModel):
    ticket: str
    expires_in: int


@router.post("/ws-ticket", response_model=TicketOut)
async def ws_ticket(user: CurrentUser):
    ticket = secrets.token_urlsafe(24)
    await get_redis().set(f"ws:ticket:{ticket}", str(user.user_id), ex=30)
    return TicketOut(ticket=ticket, expires_in=30)


@router.websocket("/ws")
async def websocket(ws: WebSocket, ticket: str = ""):
    # Origin チェック: 他サイトのページから勝手に接続されるのを防ぐ（WebSocket は CORS の対象外なので自前で確認）
    origin = ws.headers.get("origin")
    if origin and origin not in get_settings().cors_origins:
        await ws.close(code=4403)
        return
    user_id = await get_redis().getdel(f"ws:ticket:{ticket}") if ticket else None
    if not user_id:
        await ws.close(code=4401)  # 4000 番台はアプリ独自のクローズコード
        return
    await ws.accept()
    WS_CONNECTIONS.inc()
    pubsub = get_redis().pubsub()
    await pubsub.subscribe(user_channel(int(user_id)))

    async def forward() -> None:
        async for msg in pubsub.listen():
            if msg["type"] == "message":
                await ws.send_text(msg["data"])

    async def heartbeat() -> None:
        # 一定時間データが流れないと、途中のプロキシ（Nginx 等）が接続を切るので定期的に ping を送る
        while True:
            await asyncio.sleep(25)
            await ws.send_text(json.dumps({"kind": "ping"}))

    async def receive() -> None:
        while True:
            await ws.receive_text()  # クライアントからのメッセージ（切断検知のため読み続ける）

    tasks = [asyncio.create_task(t()) for t in (forward, heartbeat, receive)]
    try:
        await ws.send_text(json.dumps({"kind": "hello", "user_id": int(user_id)}))
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            if t.exception() and not isinstance(t.exception(), WebSocketDisconnect):
                logger.warning("websocket task error: %s", t.exception())
    finally:
        for t in tasks:
            t.cancel()
        with contextlib.suppress(Exception):
            await pubsub.unsubscribe()
            await pubsub.aclose()
        WS_CONNECTIONS.dec()
