"""
イベント購読者・ジョブハンドラの登録。

@subscribe や @job_handler は「モジュールが import された時」に登録される。
API プロセスとワーカープロセスの両方でここを import して、登録漏れを防ぐ。
"""
from app.infra import outbox  # noqa: F401  (event.dispatch ジョブ)
from app.modules.catalog import handlers as _catalog  # noqa: F401
from app.modules.notifications import email_jobs as _email  # noqa: F401
from app.modules.notifications import handlers as _notifications  # noqa: F401
from app.modules.orders import service as _orders  # noqa: F401  (checkout.expire)
from app.modules.payments import (
    service as _payments,  # noqa: F401  (mockpay.send_webhook)
)
from app.modules.webhooks import handlers as _webhooks  # noqa: F401
from app.modules.webhooks import (
    service as _webhook_jobs,  # noqa: F401  (webhook.deliver)
)
