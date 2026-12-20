FROM python:3.13-slim

# 1) root で動かさない（コンテナ乗っ取り時の被害を減らす）
RUN useradd --create-home appuser
WORKDIR /app

# 2) 依存だけ先にコピーしてインストール → コード変更時もこのレイヤーはキャッシュされる
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
USER appuser

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 8000
# マイグレーション → サーバー起動。--no-server-header で "server: uvicorn" を隠す
CMD ["sh", "-c", "python -m app.db.migrate && uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-server-header --proxy-headers"]
