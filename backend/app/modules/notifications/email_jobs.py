"""メール送信ジョブ。API は enqueue("email.send", ...) するだけで、送信はワーカーが行う。"""
from typing import Any

import asyncpg

from app.infra.jobs import job_handler
from app.infra.mailer import Mail, get_mailer


@job_handler("email.send")
async def send_email(conn: asyncpg.Connection, payload: dict[str, Any]) -> None:
    # 失敗すれば例外 → ジョブが自動で再試行される（SMTP サーバーの一時的な障害に強い）
    await get_mailer().send(Mail(to=payload["to"], subject=payload["subject"], body=payload["body"]))
