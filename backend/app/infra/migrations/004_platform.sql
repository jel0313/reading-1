-- ============================================================
-- 004: 非同期処理・連携・運用の基盤テーブル
-- ============================================================

-- 【Transactional Outbox パターン】
-- 「DB 更新」と「イベント発行（通知・Webhook・キャッシュ削除）」を確実に両方行うための仕組み。
-- 業務データと同じトランザクションでここに INSERT し、別プロセス(ワーカー)が後から配信する。
-- → 「注文は保存されたのに通知が飛ばなかった」「通知は飛んだのに注文はロールバックされた」を防ぐ。
CREATE TABLE outbox_events (
    id             UUID        PRIMARY KEY,
    aggregate_type TEXT        NOT NULL,    -- order / product / ...
    aggregate_id   TEXT        NOT NULL,
    event_type     TEXT        NOT NULL,    -- order.paid など
    payload        JSONB       NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at   TIMESTAMPTZ
);
CREATE INDEX outbox_unpublished_idx ON outbox_events (created_at) WHERE published_at IS NULL;

-- 【ジョブキュー（PostgreSQL 版）】
-- SELECT ... FOR UPDATE SKIP LOCKED で、複数ワーカーが同じジョブを取り合わずに並列処理できる。
-- （実務では Celery / RQ / SQS なども使われるが、仕組みはこれと同じ）
CREATE TABLE jobs (
    id           BIGSERIAL PRIMARY KEY,
    type         TEXT        NOT NULL,
    payload      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    status       TEXT        NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued', 'running', 'succeeded', 'dead')),
    attempts     INTEGER     NOT NULL DEFAULT 0,
    max_attempts INTEGER     NOT NULL DEFAULT 5,
    run_at       TIMESTAMPTZ NOT NULL DEFAULT now(),   -- リトライ時は指数バックオフで未来にずらす
    locked_at    TIMESTAMPTZ,
    locked_by    TEXT,
    last_error   TEXT,
    dedupe_key   TEXT UNIQUE,                          -- 同じジョブの二重登録防止（任意）
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ
);
CREATE INDEX jobs_ready_idx ON jobs (run_at) WHERE status = 'queued';

-- 【冪等キー】
-- ネットワーク切断でクライアントが「注文確定」を再送しても、二重注文にならないようにする。
CREATE TABLE idempotency_keys (
    id              BIGSERIAL PRIMARY KEY,
    user_id         BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    key             TEXT        NOT NULL,
    method          TEXT        NOT NULL,
    path            TEXT        NOT NULL,
    request_hash    TEXT        NOT NULL,  -- 同じキーで中身の違うリクエストが来たら拒否するため
    status          TEXT        NOT NULL DEFAULT 'processing' CHECK (status IN ('processing', 'completed')),
    response_status INTEGER,
    response_body   JSONB,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, key)
);

CREATE TABLE notifications (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    type       TEXT        NOT NULL,
    title      TEXT        NOT NULL,
    body       TEXT        NOT NULL DEFAULT '',
    data       JSONB       NOT NULL DEFAULT '{}'::jsonb,
    read_at    TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX notifications_user_idx ON notifications (user_id, created_at DESC, id DESC);
CREATE INDEX notifications_unread_idx ON notifications (user_id) WHERE read_at IS NULL;

-- ショップ向け Webhook（注文が入ったらショップのシステムへ HTTP で通知する）
CREATE TABLE webhook_endpoints (
    id            BIGSERIAL PRIMARY KEY,
    shop_id       BIGINT      NOT NULL REFERENCES shops (id) ON DELETE CASCADE,
    url           TEXT        NOT NULL,
    secret_enc    TEXT        NOT NULL,    -- 署名用の秘密鍵（署名時に必要なので暗号化して保存）
    events        TEXT[]      NOT NULL,
    is_active     BOOLEAN     NOT NULL DEFAULT TRUE,
    failure_count INTEGER     NOT NULL DEFAULT 0,  -- 連続失敗が続いたら自動で無効化する
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX webhook_endpoints_shop_idx ON webhook_endpoints (shop_id);

CREATE TABLE webhook_deliveries (
    id               BIGSERIAL PRIMARY KEY,
    endpoint_id      BIGINT      NOT NULL REFERENCES webhook_endpoints (id) ON DELETE CASCADE,
    event_id         UUID        NOT NULL,
    event_type       TEXT        NOT NULL,
    payload          JSONB       NOT NULL,
    status           TEXT        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'succeeded', 'failed')),
    attempts         INTEGER     NOT NULL DEFAULT 0,
    last_status_code INTEGER,
    last_error       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at     TIMESTAMPTZ,
    UNIQUE (endpoint_id, event_id)
);

CREATE TABLE audit_logs (
    id          BIGSERIAL PRIMARY KEY,
    actor_id    BIGINT,
    actor_type  TEXT        NOT NULL DEFAULT 'user',  -- user / api_key / system
    shop_id     BIGINT,
    action      TEXT        NOT NULL,
    target_type TEXT,
    target_id   TEXT,
    ip_address  TEXT,
    request_id  TEXT,
    detail      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX audit_logs_created_idx ON audit_logs (created_at DESC, id DESC);
CREATE INDEX audit_logs_shop_idx ON audit_logs (shop_id, created_at DESC);

-- 機能フラグ（コードを再デプロイせずに機能の ON/OFF を切り替える）
CREATE TABLE feature_flags (
    key         TEXT        PRIMARY KEY,
    enabled     BOOLEAN     NOT NULL DEFAULT FALSE,
    description TEXT        NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO feature_flags (key, enabled, description) VALUES
    ('reviews', TRUE, 'レビュー投稿を受け付ける'),
    ('maintenance_mode', FALSE, 'ON にすると管理者以外の書き込みを停止する');
