"""
生 SQL を組み立てるときの小さなヘルパー。

【学習ポイント：動的 SQL を安全に作る】
- 値（ユーザー入力）は必ずプレースホルダ $1, $2 ... で渡す → ドライバがエスケープしてくれる。
- 列名やテーブル名はプレースホルダにできない。だから「許可リスト（allowed）」に
  載っている列名だけを SQL に埋め込む。ユーザー入力の文字列をそのまま埋め込まない。
"""
from typing import Any


def build_update_set(
    fields: dict[str, Any], allowed: set[str], start: int = 1
) -> tuple[str, list[Any]]:
    """
    {"title": "a", "status": "done"} → ("title = $1, status = $2", ["a", "done"])
    """
    parts: list[str] = []
    values: list[Any] = []
    for i, (col, val) in enumerate(fields.items(), start=start):
        if col not in allowed:
            # プログラムのバグ（スキーマと許可リストの食い違い）なので例外で止める
            raise ValueError(f"column not allowed: {col}")
        parts.append(f"{col} = ${i}")
        values.append(val)
    return ", ".join(parts), values
