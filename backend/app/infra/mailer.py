"""
メール送信。

- SmtpMailer   : SMTP で送信（開発では Mailpit が受け取り、http://localhost:8025 で中身を見られる）
- ConsoleMailer: ログに出すだけ
- MemoryMailer : テスト用。送ったメールをリストに溜めて、テストから中身（リンクのトークン等）を取り出す

メール送信は遅く・失敗しうるので、API の中で直接送らず「ジョブ」としてワーカーで送る（jobs.py）。
"""
import logging
from dataclasses import dataclass, field
from email.message import EmailMessage

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class Mail:
    to: str
    subject: str
    body: str


class SmtpMailer:
    async def send(self, mail: Mail) -> None:
        import aiosmtplib

        s = get_settings()
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.mail_from, mail.to, mail.subject
        msg.set_content(mail.body)
        await aiosmtplib.send(msg, hostname=s.smtp_host, port=s.smtp_port, timeout=10)


class ConsoleMailer:
    async def send(self, mail: Mail) -> None:
        logger.info("mail (console)", extra={"extra_fields": {"to": mail.to, "subject": mail.subject}})


@dataclass
class MemoryMailer:
    outbox: list[Mail] = field(default_factory=list)

    async def send(self, mail: Mail) -> None:
        self.outbox.append(mail)


_mailer = None


def get_mailer():
    global _mailer
    if _mailer is None:
        backend = get_settings().mail_backend
        _mailer = {"smtp": SmtpMailer, "memory": MemoryMailer}.get(backend, ConsoleMailer)()
    return _mailer
