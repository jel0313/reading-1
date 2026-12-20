"""
Redis Pub/Sub による「全サーバーへのリアルタイム配信」。

【なぜ必要か】
API サーバーが 3 台あると、ユーザー A の WebSocket は 1 台目、注文処理は 3 台目…ということが起きる。
3 台目から 1 台目の WebSocket に直接は送れない。
→ Redis のチャンネル "user:{id}" に publish し、各サーバーは自分が持つ接続のチャンネルを subscribe しておく。

  ワーカー/API ──publish("user:42")──> Redis ──> WebSocket を持っているサーバー ──> ブラウザ
"""
import json
from typing import Any

from app.infra.redis import get_redis


def user_channel(user_id: int) -> str:
    return f"user:{user_id}"


async def publish_to_user(user_id: int, message: dict[str, Any]) -> None:
    await get_redis().publish(user_channel(user_id), json.dumps(message, default=str, ensure_ascii=False))
