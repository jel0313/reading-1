"""ダッシュボード API の出力。"""
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class SeverityCounts(BaseModel):
    actionable: int     # 対応が必要（マスクも抑止もされていない）
    unacked: int        # そのうち未確認
    masked: int         # 障害マスクで隠れている
    suppressed: int     # 根本原因の派生として抑止されている


class DashboardOut(BaseModel):
    alarms: dict[str, SeverityCounts]
    nodes: dict[str, Any]
    links: dict[str, int]
    alarms_per_hour: list[dict[str, Any]]
    top_links: list[dict[str, Any]]
    active_masks: int
    last_sample_at: datetime | None
