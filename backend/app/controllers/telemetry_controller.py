"""
観測データ API。

【取り込み（収集装置 → このシステム）】
  POST /telemetry/traffic     リンクのトラフィック（in/out bps・エラー数）
  POST /telemetry/node-kpis   ノードの KPI（CPU・メモリ・温度・接続端末数・PRB 使用率）
  → 結果（登録件数・拒否した行・発報/復旧したアラーム）をレスポンスで返す

【参照（画面 → このシステム）】
  GET /links/{id}/traffic?from=...&to=...&bucket=5m   時系列（バケットごとの平均・最大）＋ 95 パーセンタイル
  GET /nodes/{id}/kpis?...                            KPI の時系列
  GET /telemetry/top-links?minutes=15                 輻輳しているリンクのランキング
"""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.dependencies import Conn, Reader, TelemetryIngest, limit_by_actor
from app.schemas.common import errors
from app.schemas.telemetry import Bucket, IngestResult, KpiBatch, KpiPoint, TopLink, TrafficBatch, TrafficSeries
from app.services import telemetry_service

router = APIRouter(tags=["telemetry"])
Id = Annotated[int, Path(ge=1)]


@router.post("/telemetry/traffic", response_model=IngestResult,
             dependencies=[Depends(limit_by_actor("ingest", 600, 60))], responses=errors(401, 403, 413, 422))
async def ingest_traffic(data: TrafficBatch, _: TelemetryIngest, conn: Conn):
    """リンクのトラフィックをまとめて取り込む（再送しても重複しない）。しきい値を超えたらアラームを発報する。"""
    return await telemetry_service.ingest_traffic(conn, data.samples)


@router.post("/telemetry/node-kpis", response_model=IngestResult,
             dependencies=[Depends(limit_by_actor("ingest", 600, 60))], responses=errors(401, 403, 413, 422))
async def ingest_kpis(data: KpiBatch, _: TelemetryIngest, conn: Conn):
    """ノードの KPI をまとめて取り込む。"""
    return await telemetry_service.ingest_kpis(conn, data.samples)


@router.get("/links/{link_id}/traffic", response_model=TrafficSeries, responses=errors(404, 422))
async def link_traffic(link_id: Id, _: Reader, conn: Conn,
                       time_from: Annotated[datetime | None, Query(alias="from")] = None,
                       time_to: Annotated[datetime | None, Query(alias="to")] = None,
                       bucket: Bucket = "5m"):
    """リンクのトラフィックの時系列と、期間の集計（最大・平均・95 パーセンタイル）。"""
    return await telemetry_service.link_traffic(conn, link_id, time_from, time_to, bucket)


@router.get("/nodes/{node_id}/kpis", response_model=list[KpiPoint], responses=errors(404, 422))
async def node_kpis(node_id: Id, _: Reader, conn: Conn,
                    time_from: Annotated[datetime | None, Query(alias="from")] = None,
                    time_to: Annotated[datetime | None, Query(alias="to")] = None,
                    bucket: Bucket = "5m"):
    """ノードの KPI の時系列。"""
    return await telemetry_service.node_kpis(conn, node_id, time_from, time_to, bucket)


@router.get("/telemetry/top-links", response_model=list[TopLink])
async def top_links(_: Reader, conn: Conn, minutes: Annotated[int, Query(ge=5, le=1440)] = 15,
                    limit: Annotated[int, Query(ge=1, le=100)] = 10, area_id: Annotated[int | None, Query(ge=1)] = None):
    """直近 N 分の平均使用率が高いリンクのランキング（輻輳の早期発見）。"""
    return await telemetry_service.top_links(conn, minutes, limit, area_id)
