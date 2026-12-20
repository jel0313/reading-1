"""決済 API と、開発用の決済サービスのモック（MockPay）。"""
import uuid
from typing import Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.deps import Conn, CurrentUser, IdempotencyKey
from app.api.schemas import InputModel, errors
from app.infra.idempotency import run_idempotent
from app.modules.payments import service

router = APIRouter(tags=["payments"])


class PaymentOut(BaseModel):
    payment_intent_id: uuid.UUID
    provider: str
    amount: int
    status: str
    redirect_url: str


class MockPayComplete(InputModel):
    result: Literal["succeeded", "failed"] = "succeeded"


@router.post("/checkouts/{checkout_id}/pay", response_model=PaymentOut, responses=errors(400, 404, 409))
async def pay(checkout_id: uuid.UUID, request: Request, user: CurrentUser, conn: Conn, idempotency_key: IdempotencyKey = None):
    """決済を開始し、決済ページ（MockPay）の URL を返す。"""
    async def handler():
        return 200, PaymentOut.model_validate(await service.create_payment(conn, user.user_id, checkout_id)).model_dump(mode="json")

    status, body, replayed = await run_idempotent(conn, user_id=user.user_id, key=idempotency_key or f"pay:{checkout_id}",
                                                  method="POST", path=request.url.path, body={}, handler=handler)
    return JSONResponse(body, status_code=status, headers={"Idempotent-Replayed": str(replayed).lower()})


@router.post("/payments/webhooks/mockpay", include_in_schema=True, responses=errors(400))
async def mockpay_webhook(request: Request, conn: Conn, signature: str | None = Header(None, alias="MockPay-Signature")):
    """
    決済サービスからの通知を受け取る。ログインは不要だが、HMAC 署名で「本物の決済サービスからか」を検証する。
    署名検証には「生のボディ（bytes）」が必要。JSON をパースしてから再シリアライズすると 1 文字でも変わり、署名が一致しなくなる。
    """
    body = await request.body()
    result = await service.handle_webhook(conn, body, signature)
    return {"result": result}


# ---------------------------------------------------------------- MockPay（外部サービスの代わり。本番では無効化する）
@router.get("/mockpay/{ref}", tags=["mockpay (dev only)"], responses=errors(404))
async def mockpay_page(ref: str):
    return await service.mockpay_get(ref)


@router.post("/mockpay/{ref}/complete", tags=["mockpay (dev only)"], responses=errors(404, 409))
async def mockpay_complete(ref: str, data: MockPayComplete, conn: Conn):
    """決済ページで「支払う」ボタンを押した、を再現する。数秒後に Webhook が届く。"""
    return await service.mockpay_complete(conn, ref, data.result == "succeeded")
