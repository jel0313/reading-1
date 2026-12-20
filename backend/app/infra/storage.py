"""
ファイル保存（オブジェクトストレージ）。

【設計: Strategy パターン】
  Storage（共通のインターフェース）
    ├─ LocalStorage : ローカルディスク（開発・テスト用）
    └─ S3Storage    : S3 / MinIO（本番用。MinIO は S3 互換のセルフホスト版）
アプリのコードは Storage の put/url/delete だけを使うので、保存先を設定 1 つで切り替えられる。

【S3 の署名付き URL】
  非公開バケットのファイルを、期限付きでだけ見られる URL を発行する。
  → アプリサーバーを経由せずにブラウザが直接ダウンロードでき、サーバー負荷が下がる。
"""
import asyncio
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class Storage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def url(self, key: str, expires_seconds: int = 3600) -> str: ...
    async def delete(self, key: str) -> None: ...


class LocalStorage:
    def __init__(self, base_dir: str, public_prefix: str) -> None:
        self.base = Path(base_dir)
        self.public_prefix = public_prefix

    def _path(self, key: str) -> Path:
        # パストラバーサル対策: key に "../" が入っていても base の外に出られないようにする
        p = (self.base / key).resolve()
        if not str(p).startswith(str(self.base.resolve())):
            raise ValueError("invalid storage key")
        return p

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)  # ブロッキング I/O はスレッドへ逃がす

    async def url(self, key: str, expires_seconds: int = 3600) -> str:
        return f"{self.public_prefix}/{key}"

    async def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3Storage:
    def __init__(self) -> None:
        import boto3  # 使う時だけ import（テストで不要な依存を読み込まない）

        s = get_settings()
        self.bucket = s.s3_bucket
        kw = {"aws_access_key_id": s.s3_access_key, "aws_secret_access_key": s.s3_secret_key, "region_name": "us-east-1"}
        self.client = boto3.client("s3", endpoint_url=s.s3_endpoint_url, **kw)
        # 署名付き URL はホスト名も署名に含まれるので、ブラウザが到達できるアドレスで作る
        self.presign_client = boto3.client("s3", endpoint_url=s.s3_public_endpoint_url or s.s3_endpoint_url, **kw)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        # boto3 は同期ライブラリなので to_thread でイベントループを止めないようにする
        await asyncio.to_thread(self.client.put_object, Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    async def url(self, key: str, expires_seconds: int = 3600) -> str:
        return await asyncio.to_thread(
            self.presign_client.generate_presigned_url, "get_object",
            Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires_seconds,
        )

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self.client.delete_object, Bucket=self.bucket, Key=key)


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = S3Storage() if s.storage_backend == "s3" else LocalStorage(s.storage_local_dir, "/uploads")  # 相対 URL（Next.js / Nginx 経由で配信）
    return _storage


# 画像のマジックナンバー（ファイル先頭のバイト列）で本当の形式を判定する。
# Content-Type ヘッダーや拡張子はクライアントが自由に偽装できるので信用しない。
MAGIC_NUMBERS = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"RIFF": "image/webp",  # RIFF....WEBP
    b"GIF87a": "image/gif",
    b"GIF89a": "image/gif",
}


def sniff_image_type(data: bytes) -> str | None:
    for magic, ctype in MAGIC_NUMBERS.items():
        if data.startswith(magic):
            if ctype == "image/webp" and data[8:12] != b"WEBP":
                return None
            return ctype
    return None
