"""
コントローラーで使う HTTP の部品:「条件付きリクエスト」と「作成時のレスポンス」。

【ETag / If-None-Match（読み取りの節約）】
  GET /nodes/1              → 200 + ETag: "v3"
  GET /nodes/1 If-None-Match: "v3" → 変わっていなければ 304（ボディなし）

【ETag / If-Match（更新の衝突防止 = 楽観的ロック）】
  画面A と 画面B が同じノード（ETag "v3"）を開いている
  A: PATCH /nodes/1 If-Match: "v3" → 200（version が 4 になる）
  B: PATCH /nodes/1 If-Match: "v3" → 412 Precondition Failed（A の変更を上書きしない）
  If-Match なし              → 428 Precondition Required（「確認せずに上書き」を許さない）

【201 Created + Location】
  POST で新しいリソースを作ったら、201 と「作ったものの URL」を Location ヘッダーで返すのが HTTP の約束。
"""
from fastapi import Request, Response

from app.core.errors import AppError, ErrorCode


def etag_for(version: int) -> str:
    return f'"v{version}"'


def parse_if_match(value: str | None) -> int:
    if not value:
        raise AppError(ErrorCode.PRECONDITION_REQUIRED)
    v = value.strip().removeprefix("W/").strip('"')
    if not v.startswith("v") or not v[1:].isdigit():
        raise AppError(ErrorCode.PRECONDITION_FAILED, "If-Match の形式が不正です（例: \"v3\"）。")
    return int(v[1:])


def not_modified(request: Request, version: int) -> Response | None:
    """If-None-Match が今の ETag と同じなら 304 レスポンスを返す。"""
    if request.headers.get("if-none-match") == etag_for(version):
        return Response(status_code=304, headers={"ETag": etag_for(version)})
    return None


def set_etag(response: Response, version: int) -> None:
    response.headers["ETag"] = etag_for(version)


def created(response: Response, location: str, version: int | None = None) -> None:
    response.status_code = 201
    response.headers["Location"] = location
    if version is not None:
        set_etag(response, version)
