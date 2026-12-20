# ---- ビルドステージ: 依存をインストール ----
FROM python:3.13-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ---- 実行ステージ: ビルドツールを含まない小さなイメージ ----
FROM python:3.13-slim
RUN useradd --create-home --uid 10001 appuser    # root で動かさない
WORKDIR /app
COPY --from=build /install /usr/local
COPY . .
USER appuser
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 8000
# 起動時にマイグレーション（未適用の SQL だけ流す）→ API サーバー起動
# 1 コンテナ = 1 プロセス。増やすときはコンテナを増やす（Prometheus のメトリクスがプロセスごとに分かれないように）
CMD ["sh", "-c", "python -m app.db.migrate && uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-server-header --proxy-headers --forwarded-allow-ips='*'"]
