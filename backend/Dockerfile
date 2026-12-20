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
# 同じイメージで API とワーカーの両方を動かす（docker-compose の command で切り替える）
# 1 コンテナ = 1 プロセス。台数を増やすときはコンテナを増やす（docker compose up --scale api=3）
# ※ --workers で複数プロセスにすると、Prometheus のメトリクスがプロセスごとにバラバラになるため
#  --proxy-headers / --forwarded-allow-ips: Nginx が付ける X-Forwarded-For を信頼して実クライアント IP を使う
CMD ["sh", "-c", "python -m app.infra.migrate && uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-server-header --proxy-headers --forwarded-allow-ips='*'"]
