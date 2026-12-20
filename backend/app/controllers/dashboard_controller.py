"""ダッシュボード API。"""
from typing import Annotated

from fastapi import APIRouter, Query

from app.dependencies import Conn, Reader
from app.schemas.dashboard import DashboardOut
from app.services import dashboard_service

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard(_: Reader, conn: Conn, area_id: Annotated[int | None, Query(ge=1)] = None):
    """トップ画面に必要な集計をまとめて返す（画面の部品ごとに API を分けると、毎回何往復も必要になる）。"""
    return await dashboard_service.summary(conn, area_id)
