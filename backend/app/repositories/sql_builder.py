"""
動的 SQL を安全に組み立てるヘルパー。

- 値はプレースホルダ（$n）で渡す
- 列名はプレースホルダにできないので「許可リスト」にある列名だけを埋め込む
"""
from typing import Any


def build_update_set(fields: dict[str, Any], allowed: set[str], start: int = 1) -> tuple[str, list[Any]]:
    """{"name": "a", "price": 100} → ("name = $2, price = $3", ["a", 100])"""
    parts, values = [], []
    for i, (col, val) in enumerate(fields.items(), start=start):
        if col not in allowed:
            raise ValueError(f"column not allowed: {col}")
        parts.append(f"{col} = ${i}")
        values.append(val)
    return ", ".join(parts), values


class Where:
    """
    WHERE 句を条件ごとに足していくビルダー。
    w = Where(); w.add("status = {}", "published"); w.add("price >= {}", 100)
    → w.sql == "status = $1 AND price >= $2", w.params == ["published", 100]
    """

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.params: list[Any] = []

    def add(self, template: str, *values: Any) -> None:
        placeholders = []
        for v in values:
            self.params.append(v)
            placeholders.append(f"${len(self.params)}")
        self.parts.append(template.format(*placeholders))

    def param(self, value: Any) -> str:
        """LIMIT など WHERE 以外で使うプレースホルダを追加する。"""
        self.params.append(value)
        return f"${len(self.params)}"

    @property
    def sql(self) -> str:
        return " AND ".join(self.parts) if self.parts else "TRUE"
