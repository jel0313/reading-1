"""モデルの共通部品: DB の 1 行（asyncpg.Record）→ dataclass への変換。"""
from collections.abc import Iterable, Mapping
from dataclasses import fields
from typing import Any, Self


class Model:
    """
    dataclass に継承させて使う。

        @dataclass
        class Area(Model):
            id: int
            code: str

        Area.from_record(await conn.fetchrow("SELECT id, code, name FROM areas ..."))
        → Area(id=1, code="KANTO")   ※ クラスにない列（name）は無視する

    クラスにある項目が SELECT に無いとエラーになる（SQL の書き漏れに早く気づける）。
    既定値のある項目だけは、SELECT に無ければ既定値のまま。
    """

    @classmethod
    def from_record(cls, record: Mapping[str, Any]) -> Self:
        keys = set(record.keys())
        return cls(**{f.name: record[f.name] for f in fields(cls) if f.init and f.name in keys})  # type: ignore[arg-type]

    @classmethod
    def from_records(cls, records: Iterable[Mapping[str, Any]]) -> list[Self]:
        return [cls.from_record(r) for r in records]

    @classmethod
    def from_optional(cls, record: Mapping[str, Any] | None) -> Self | None:
        return None if record is None else cls.from_record(record)
