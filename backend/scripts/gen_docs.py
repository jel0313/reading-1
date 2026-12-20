"""docs/ERROR_CODES.md と docs/API_ENDPOINTS.md をコードから生成する。 python -m scripts.gen_docs"""
from collections import defaultdict
from pathlib import Path

from app.core.errors import ErrorCode
from app.main import app

DOCS = Path(__file__).resolve().parents[2] / "docs"


def error_codes() -> str:
    out = ["# エラーコード一覧", "", "> `backend/app/core/errors.py` から自動生成（`python -m scripts.gen_docs`）。", "",
           "すべてのエラーは同じ形で返ります。フロントは `code` で分岐し、`message` を画面に出します。", "",
           "```json", '{"error": {"code": "INSUFFICIENT_STOCK", "message": "在庫が不足しています。",',
           '           "details": [{"variant_id": 3, "requested": 2, "available": 0}], "request_id": "9f1c..."}}', "```", "",
           "| HTTP | code | message |", "|---|---|---|"]
    for e in sorted(ErrorCode, key=lambda e: (e.status, e.value)):
        out.append(f"| {e.status} | `{e.value}` | {e.default_message} |")
    out += ["", "## ステータスコードの使い分け", "",
            "| ステータス | 意味 | 例 |", "|---|---|---|",
            "| 400 | リクエスト内容が業務的に不正 | 署名が不正な Webhook |",
            "| 401 | **誰か分からない**（未ログイン・トークン期限切れ） | `AUTH_TOKEN_EXPIRED` → フロントが自動リフレッシュ |",
            "| 403 | **誰かは分かるが権限がない** | `SHOP_PERMISSION_DENIED`（details に必要な権限） |",
            "| 404 | 存在しない／**存在を隠したい** | 他ショップの注文 → `ORDER_NOT_FOUND` |",
            "| 409 | 現在の状態と衝突 | 在庫不足・楽観的ロック・状態遷移違反 |",
            "| 412 / 304 | 条件付きリクエスト | ETag が一致 → 304 |",
            "| 413 / 415 | サイズ超過 / 形式未対応 | 画像アップロード |",
            "| 422 | 形式は正しいが値が不正 | バリデーション・クーポン条件 |",
            "| 423 | ロック中 | ログイン失敗でアカウントロック（`Retry-After`） |",
            "| 429 | 回数制限 | レート制限（`Retry-After`） |",
            "| 500 | サーバーのバグ（詳細はログのみ） | `INTERNAL_ERROR` |",
            "| 503 | 依存先停止・メンテナンス | `DB_UNAVAILABLE` / `MAINTENANCE_MODE` |", ""]
    return "\n".join(out)


def endpoints() -> str:
    spec = app.openapi()
    by_tag: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            by_tag[op.get("tags", ["other"])[0]].append((method.upper(), path, (op.get("description") or op.get("summary") or "").split("\n")[0]))
    total = sum(len(v) for v in by_tag.values())
    out = ["# API エンドポイント一覧", "", f"> FastAPI の OpenAPI 定義から自動生成（全 {total} 本）。詳細は起動後の `/docs`（Swagger UI）で試せます。", ""]
    for tag in sorted(by_tag):
        out += [f"## {tag}", "", "| メソッド | パス | 説明 |", "|---|---|---|"]
        out += [f"| {m} | `{p}` | {d} |" for m, p, d in sorted(by_tag[tag], key=lambda x: (x[1], x[0]))]
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    (DOCS / "ERROR_CODES.md").write_text(error_codes(), encoding="utf-8")
    (DOCS / "API_ENDPOINTS.md").write_text(endpoints(), encoding="utf-8")
    print("generated")
