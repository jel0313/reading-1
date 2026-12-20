"""docs/ERROR_CODES.md と docs/API_ENDPOINTS.md をコードから生成する。  python -m scripts.gen_docs

ドキュメントを手で書くと、コードを直したときに更新を忘れて「嘘のドキュメント」になる。
コード（エラー定義・FastAPI のルート）を正として、そこから生成する。
"""
from collections import defaultdict
from pathlib import Path

from app.controllers.admin_controller import router as admin_router
from app.controllers.alarm_controller import router as alarm_router
from app.controllers.auth_controller import router as auth_router
from app.controllers.dashboard_controller import router as dashboard_router
from app.controllers.facility_controller import router as facility_router
from app.controllers.link_controller import router as link_router
from app.controllers.mask_controller import router as mask_router
from app.controllers.node_controller import router as node_router
from app.controllers.telemetry_controller import router as telemetry_router
from app.controllers.topology_controller import router as topology_router
from app.core.errors import ErrorCode
from app.main import API_PREFIX, ops

# app/main.py で include_router しているものと同じ並び
API_ROUTERS = (auth_router, dashboard_router, facility_router, node_router, link_router, topology_router,
               telemetry_router, alarm_router, mask_router, admin_router)

DOCS = Path(__file__).resolve().parents[2] / "docs"


def error_codes() -> str:
    out = ["# エラーコード一覧", "", "> `backend/app/core/errors.py` から自動生成（`python -m scripts.gen_docs`）。手で編集しないこと。", "",
           "すべてのエラーは同じ形で返ります。画面や収集装置は `code` で分岐し、`message` はそのまま表示できます。", "",
           "```json", '{"error": {"code": "LINK_TYPE_NOT_ALLOWED", "message": "このリンク種別では接続できない装置の組み合わせです。",',
           '           "details": [{"link_type": "fronthaul", "allowed_a": ["ru"], "allowed_z": ["du"]}], "request_id": "9f1c..."}}', "```", "",
           "| HTTP | code | message |", "|---|---|---|"]
    for e in sorted(ErrorCode, key=lambda e: (e.status, e.value)):
        out.append(f"| {e.status} | `{e.value}` | {e.default_message} |")
    out += ["", "## ステータスコードの使い分け", "",
            "| ステータス | 意味 | このシステムでの例 |", "|---|---|---|",
            "| 200 | 成功（本文あり） | 一覧・詳細・更新。同じアラームの再発報（集約された） |",
            "| 201 | 作成した | ノード登録・アラームの新規発報（`Location` ヘッダーに作ったものの URL） |",
            "| 204 | 成功（本文なし） | 削除 |",
            "| 207 | 一部成功 | 一括登録 `/nodes/bulk`・`/alarms/batch`（1 件ごとの結果を本文に） |",
            "| 304 | 変わっていない | `If-None-Match` の ETag が一致（本文を送らずに済む） |",
            "| 400 | リクエスト内容が不正 | 壊れたカーソル |",
            "| 401 | **誰か分からない** | 未ログイン・トークン期限切れ（画面は自動でトークンを更新して再送） |",
            "| 403 | **誰かは分かるが権限がない** | 閲覧者がノードを登録（`details` に必要な権限） |",
            "| 404 | 存在しない | `NODE_NOT_FOUND` / `NO_PATH` |",
            "| 409 | 今の状態と衝突 | 重複・使用中のインターフェース・リンクが残っているノードの削除 |",
            "| 412 | 版が古い（楽観ロック） | `If-Match` の ETag が最新でない＝誰かが先に更新した |",
            "| 413 | 大きすぎる | 1 回の取り込みが 5000 件を超えた |",
            "| 422 | 形式は正しいが値が不正 | 入力チェック・許可されないリンクの組み合わせ |",
            "| 423 | ロック中 | ログイン失敗の繰り返しでアカウントロック（`Retry-After`） |",
            "| 428 | 条件が必要 | 更新に `If-Match` を付けていない |",
            "| 429 | 回数制限 | レート制限（`Retry-After`） |",
            "| 500 | サーバーのバグ | `INTERNAL_ERROR`（詳細はログだけ。利用者には出さない） |",
            "| 503 | 依存先停止 | DB に接続できない |", ""]
    return "\n".join(out)


def endpoints() -> str:
    """ルートごとに「どのファイルのどの関数が処理するか」を出す。コードを読むときの索引になる。"""
    from fastapi.routing import APIRoute

    by_tag: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
    routes = [(API_PREFIX, r) for router in API_ROUTERS for r in router.routes] + [("", r) for r in ops.routes]
    for prefix, r in routes:
        if not isinstance(r, APIRoute):
            continue
        fn = r.endpoint
        where = f"`{fn.__module__.replace('.', '/')}.py` `{fn.__name__}()`"
        doc = (fn.__doc__ or "").strip().split("\n")[0]
        for m in sorted(r.methods - {"HEAD"}):
            by_tag[(r.tags or ["ops"])[0]].append((m, prefix + r.path, where, doc))
    total = sum(len(v) for v in by_tag.values())
    out = ["# API エンドポイント一覧", "",
           f"> FastAPI のルート定義から自動生成（全 {total} 本）。起動後の http://localhost:8000/docs（Swagger UI）で実際に試せます。",
           "> 「処理する関数」から、そのリクエストを受けるコードへたどれます。", ""]
    for tag in sorted(by_tag):
        out += [f"## {tag}", "", "| メソッド | パス | 処理する関数 | 説明 |", "|---|---|---|---|"]
        out += [f"| {m} | `{p}` | {w} | {d} |" for m, p, w, d in sorted(by_tag[tag], key=lambda x: (x[1], x[0]))]
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    (DOCS / "ERROR_CODES.md").write_text(error_codes(), encoding="utf-8")
    (DOCS / "API_ENDPOINTS.md").write_text(endpoints(), encoding="utf-8")
    print("generated:", DOCS / "ERROR_CODES.md", DOCS / "API_ENDPOINTS.md")
