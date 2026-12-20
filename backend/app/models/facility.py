"""エリア・局舎のモデル。"""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.models.base import Model


@dataclass
class Area(Model):
    id: int
    code: str
    name: str
    created_at: datetime
    site_count: int = 0
    node_count: int = 0


@dataclass
class Site(Model):
    id: int
    area_id: int
    area_code: str
    code: str
    name: str
    site_type: str
    prefecture: str
    address: str
    latitude: Decimal | None
    longitude: Decimal | None
    created_at: datetime
    node_count: int = 0
