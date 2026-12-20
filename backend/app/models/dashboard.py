"""ダッシュボードの集計結果。"""
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass
class Dashboard:
    alarms: dict[str, dict[str, int]]                 # 重要度 → {actionable, unacked, masked, suppressed}
    nodes: dict[str, Any]                             # {by_state, by_layer, total}
    links: dict[str, int]                             # 状態 → 本数
    alarms_per_hour: list[dict[str, Any]]
    top_links: list[dict[str, Any]]
    active_masks: int
    last_sample_at: datetime | None
