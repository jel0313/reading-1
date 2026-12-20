"""
例外 → 共通形式の JSON エラーへの変換。

  サービス層: raise AppError(ErrorCode.ORDER_NOT_FOUND)
      ↓ FastAPI が例外クラスで登録済みハンドラを探す
  app_error_handler → {"error": {"code": "ORDER_NOT_FOUND", ...}}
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


def error_json(code: ErrorCode, message: str | None = None, details: list[dict[str, Any]] | None = None,
               headers: dict[str, str] | None = None) -> JSONResponse:
    body: dict[str, Any] = {"code": code.value, "message": message or code.default_message,  # type: ignore[attr-defined]
                            "request_id": get_request_id()}
    if details:
        body["details"] = details
    return JSONResponse({"error": body}, status_code=code.status, headers=headers)  # type: ignore[attr-defined]


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return error_json(exc.code, exc.message, exc.details, exc.headers)


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    details = []
    for err in exc.errors():
        loc = [str(p) for p in err.get("loc", [])]
        # 入力値(err["input"]) はパスワード等を含みうるので返さない
        details.append({"location": loc[0] if loc else None, "field": ".".join(loc[1:]) or None,
                        "type": err.get("type"), "message": err.get("msg")})
    return error_json(ErrorCode.VALIDATION_ERROR, details=details)


_HTTP_MAP = {404: ErrorCode.ROUTE_NOT_FOUND, 405: ErrorCode.METHOD_NOT_ALLOWED, 401: ErrorCode.AUTH_NOT_AUTHENTICATED,
             403: ErrorCode.PERMISSION_DENIED, 413: ErrorCode.REQUEST_TOO_LARGE, 429: ErrorCode.RATE_LIMITED}


async def http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _HTTP_MAP.get(exc.status_code, ErrorCode.BAD_REQUEST if exc.status_code < 500 else ErrorCode.INTERNAL_ERROR)
    return error_json(code, headers=getattr(exc, "headers", None))


async def unique_violation_handler(_: Request, exc: asyncpg.UniqueViolationError) -> JSONResponse:
    logger.warning("unique violation", extra={"extra_fields": {"constraint": exc.constraint_name}})
    return error_json(ErrorCode.CONFLICT)


async def check_violation_handler(_: Request, exc: asyncpg.CheckViolationError) -> JSONResponse:
    logger.warning("check violation", extra={"extra_fields": {"constraint": exc.constraint_name}})
    return error_json(ErrorCode.VALIDATION_ERROR, "データの制約に違反しています。")


async def fk_violation_handler(_: Request, exc: asyncpg.ForeignKeyViolationError) -> JSONResponse:
    logger.warning("fk violation", extra={"extra_fields": {"constraint": exc.constraint_name}})
    return error_json(ErrorCode.VALIDATION_ERROR, "関連するデータが存在しません。")


async def db_unavailable_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.error("database unavailable: %s", type(exc).__name__)
    return error_json(ErrorCode.DB_UNAVAILABLE)


async def query_canceled_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.error("query timeout")  # statement_timeout に引っかかった
    return error_json(ErrorCode.DEPENDENCY_UNAVAILABLE, "処理がタイムアウトしました。")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(asyncpg.UniqueViolationError, unique_violation_handler)  # type: ignore[arg-type]
    app.add_exception_handler(asyncpg.CheckViolationError, check_violation_handler)  # type: ignore[arg-type]
    app.add_exception_handler(asyncpg.ForeignKeyViolationError, fk_violation_handler)  # type: ignore[arg-type]
    app.add_exception_handler(asyncpg.QueryCanceledError, query_canceled_handler)
    for exc_cls in (asyncpg.CannotConnectNowError, asyncpg.TooManyConnectionsError, ConnectionRefusedError):
        app.add_exception_handler(exc_cls, db_unavailable_handler)
