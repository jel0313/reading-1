"""
例外 → JSON エラーレスポンス への変換をまとめた場所。

【流れ】
  サービス層で raise AppError(ErrorCode.TASK_NOT_FOUND)
      ↓
  FastAPI が登録済みのハンドラを探す（例外クラスで照合）
      ↓
  app_error_handler が {"error": {...}} の JSON に変換して返す

【ポイント】
- FastAPI 標準の 422 は {"detail": [...]} 形式で、独自形式とバラバラになる。
  → RequestValidationError ハンドラで共通形式に揃える。
- 存在しない URL（404）や許可されないメソッド（405）も Starlette の HTTPException として来るので変換する。
- DB の制約違反を拾えなかった場合の保険として asyncpg の例外も変換する。
"""
import logging
from typing import Any

import asyncpg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import get_request_id
from app.core.errors import AppError, ErrorCode

logger = logging.getLogger(__name__)


def error_json(
    code: ErrorCode,
    message: str | None = None,
    details: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "code": code.value,
        "message": message or code.default_message,  # type: ignore[attr-defined]
        "request_id": get_request_id(),
    }
    if details:
        body["details"] = details
    return JSONResponse({"error": body}, status_code=code.status, headers=headers)  # type: ignore[attr-defined]


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    # 4xx は「クライアントの問題」なので warning ではなく info で十分
    logger.info("app error: %s", exc.code.value)
    return error_json(exc.code, exc.message, exc.details, exc.headers)


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    details = []
    for err in exc.errors():
        # loc は ("body", "title") のようなタプル。先頭の場所(body/query/path)を分けて返す
        loc = [str(p) for p in err.get("loc", [])]
        details.append(
            {
                "location": loc[0] if loc else None,
                "field": ".".join(loc[1:]) or None,
                "type": err.get("type"),
                "message": err.get("msg"),
            }
        )
        # 注意: err["input"] は送られてきた値そのもの。パスワード等が入りうるので返さない。
    return error_json(ErrorCode.VALIDATION_ERROR, details=details)


async def http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    mapping = {
        404: ErrorCode.ROUTE_NOT_FOUND,
        405: ErrorCode.METHOD_NOT_ALLOWED,
        401: ErrorCode.AUTH_NOT_AUTHENTICATED,
        403: ErrorCode.PERMISSION_DENIED,
        413: ErrorCode.REQUEST_TOO_LARGE,
        429: ErrorCode.RATE_LIMITED,
    }
    code = mapping.get(exc.status_code, ErrorCode.BAD_REQUEST if exc.status_code < 500 else ErrorCode.INTERNAL_ERROR)
    return error_json(code, headers=getattr(exc, "headers", None))


async def unique_violation_handler(_: Request, exc: asyncpg.UniqueViolationError) -> JSONResponse:
    # どの制約に違反したかはログにだけ残す（制約名からテーブル構造が推測されるのを避ける）
    logger.warning("unique violation: %s", exc.constraint_name)
    return error_json(ErrorCode.CONFLICT)


async def fk_violation_handler(_: Request, exc: asyncpg.ForeignKeyViolationError) -> JSONResponse:
    logger.warning("foreign key violation: %s", exc.constraint_name)
    return error_json(ErrorCode.VALIDATION_ERROR, "関連するデータが存在しません。")


async def db_unavailable_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.error("database unavailable: %s", type(exc).__name__)
    return error_json(ErrorCode.DB_UNAVAILABLE)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(asyncpg.UniqueViolationError, unique_violation_handler)  # type: ignore[arg-type]
    app.add_exception_handler(asyncpg.ForeignKeyViolationError, fk_violation_handler)  # type: ignore[arg-type]
    for exc_cls in (asyncpg.CannotConnectNowError, asyncpg.TooManyConnectionsError, ConnectionRefusedError):
        app.add_exception_handler(exc_cls, db_unavailable_handler)
