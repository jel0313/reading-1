"""管理 API: 利用者・API キー・しきい値・監査ログ。"""
from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.controllers.http import created
from app.dependencies import Admin, Conn, Reader, ThresholdWriter
from app.schemas.admin import ApiKeyCreated, ApiKeyIn, ApiKeyOut, AuditOut, ThresholdIn, ThresholdOut, UserIn, UserOut, UserUpdate
from app.schemas.common import CursorPage, errors
from app.services import admin_service

router = APIRouter(tags=["admin"])
Id = Annotated[int, Path(ge=1)]


# ---------------------------------------------------------------- 利用者
@router.get("/admin/users", response_model=list[UserOut])
async def list_users(_: Admin, conn: Conn):
    """利用者の一覧。"""
    return await admin_service.list_users(conn)


@router.post("/admin/users", response_model=UserOut, status_code=201, responses=errors(409, 422))
async def create_user(data: UserIn, actor: Admin, conn: Conn, response: Response):
    """利用者を作る（パスワードの強さも検査する）。"""
    user = await admin_service.create_user(conn, actor, data)
    created(response, f"/api/v1/admin/users/{user.id}")
    return user


@router.patch("/admin/users/{user_id}", response_model=UserOut, responses=errors(403, 404))
async def update_user(user_id: Id, data: UserUpdate, actor: Admin, conn: Conn):
    """名前・ロール・有効/無効を変える。無効にすると、その人のログインはすぐ切れる。"""
    return await admin_service.update_user(conn, actor, user_id, data)


# ---------------------------------------------------------------- API キー
@router.get("/admin/api-keys", response_model=list[ApiKeyOut])
async def list_keys(_: Admin, conn: Conn):
    """API キーの一覧（キーそのものは表示できない）。"""
    return await admin_service.list_api_keys(conn)


@router.post("/admin/api-keys", response_model=ApiKeyCreated, status_code=201, responses=errors(422))
async def create_key(data: ApiKeyIn, actor: Admin, conn: Conn, response: Response):
    """API キーを発行する。平文のキー（key）はこのレスポンスの 1 回だけ。"""
    key = await admin_service.issue_api_key(conn, actor, data)
    created(response, f"/api/v1/admin/api-keys/{key.id}")
    return key


@router.delete("/admin/api-keys/{key_id}", status_code=204, responses=errors(404))
async def revoke_key(key_id: Id, actor: Admin, conn: Conn):
    """API キーを失効させる。以後このキーのリクエストは 401。"""
    await admin_service.revoke_api_key(conn, actor, key_id)


# ---------------------------------------------------------------- しきい値
@router.get("/thresholds", response_model=list[ThresholdOut])
async def list_thresholds(_: Reader, conn: Conn):
    """しきい値の一覧。"""
    return await admin_service.list_thresholds(conn)


@router.put("/thresholds/{metric}", response_model=ThresholdOut, responses=errors(404, 422))
async def put_threshold(metric: str, data: ThresholdIn, actor: ThresholdWriter, conn: Conn):
    """PUT = 「この値で丸ごと置き換える」。同じリクエストを何回送っても結果は同じ（冪等）。"""
    return await admin_service.set_threshold(conn, actor, metric, data)


# ---------------------------------------------------------------- 監査ログ
@router.get("/admin/audit-logs", response_model=CursorPage[AuditOut])
async def audit_logs(_: Admin, conn: Conn, action: Annotated[str | None, Query(max_length=50)] = None,
                     cursor: Annotated[str | None, Query(max_length=300)] = None,
                     limit: Annotated[int, Query(ge=1, le=200)] = 50):
    """監査ログ（新しい順・カーソル方式のページング）。"""
    items, next_cursor = await admin_service.list_audit_logs(conn, action=action, cursor=cursor, limit=limit)
    return CursorPage(items=items, next_cursor=next_cursor)
