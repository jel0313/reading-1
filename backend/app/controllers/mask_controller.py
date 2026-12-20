"""
障害マスク API（工事・計画停止の間、対象設備のアラームを画面に上げない）。

  POST /masks/preview     登録せずに「何件のアラームが隠れるか」を確認（サーバーは最後にロールバックする）
  POST /masks             登録 → 201 + Location
  PATCH /masks/{id}       終了時刻の延長・短縮
  POST /masks/{id}/cancel 取り消し（即時に効かなくなる）
"""
from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.controllers.http import created
from app.dependencies import Conn, MaskWriter, Reader
from app.schemas.common import errors
from app.schemas.mask import MaskIn, MaskOut, MaskStatusFilter, MaskUpdate, PreviewOut
from app.services import mask_service

router = APIRouter(tags=["masks"])
Id = Annotated[int, Path(ge=1)]


@router.get("/masks", response_model=list[MaskOut])
async def list_masks(_: Reader, conn: Conn, status: MaskStatusFilter = "current",
                     limit: Annotated[int, Query(ge=1, le=500)] = 100):
    """マスクの一覧。status=current（既定）は「実施中 + 予定」。"""
    return await mask_service.list_masks(conn, status, limit)


@router.post("/masks/preview", response_model=PreviewOut, responses=errors(422))
async def preview(data: MaskIn, actor: MaskWriter, conn: Conn):
    """登録したら何が隠れるかを確認する（お試し実行。何も保存しない）。"""
    return await mask_service.preview(conn, actor, data)


@router.post("/masks", response_model=MaskOut, status_code=201, responses=errors(422))
async def create_mask(data: MaskIn, actor: MaskWriter, conn: Conn, response: Response):
    """マスクを登録する。"""
    mask = await mask_service.create_mask(conn, actor, data)
    created(response, f"/api/v1/masks/{mask.id}")
    return mask


@router.get("/masks/{mask_id}", response_model=MaskOut, responses=errors(404))
async def get_mask(mask_id: Id, _: Reader, conn: Conn):
    """マスクを 1 件。"""
    return await mask_service.get_mask(conn, mask_id)


@router.patch("/masks/{mask_id}", response_model=MaskOut, responses=errors(404, 409, 422))
async def update_mask(mask_id: Id, data: MaskUpdate, actor: MaskWriter, conn: Conn):
    """終了時刻・理由を変える。終わったマスクは 409 MASK_ALREADY_ENDED。"""
    return await mask_service.update_mask(conn, actor, mask_id, data)


@router.post("/masks/{mask_id}/cancel", response_model=MaskOut, responses=errors(404, 409))
async def cancel_mask(mask_id: Id, actor: MaskWriter, conn: Conn):
    """マスクを取り消す（隠れていたアラームがすぐ一覧に出る）。"""
    return await mask_service.cancel_mask(conn, actor, mask_id)
