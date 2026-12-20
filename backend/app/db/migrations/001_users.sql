-- ============================================================
-- 001: 利用者・認証・API キー・監査ログ
-- ============================================================
CREATE EXTENSION IF NOT EXISTS citext;   -- 大文字小文字を区別しない文字列（メールアドレス用）

-- updated_at 自動更新（全テーブル共通のトリガー関数）
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 監視センターの利用者。役割(role)で操作できる範囲が決まる（app/core/permissions.py）
--   viewer   : 閲覧のみ
--   operator : 監視オペレーター（アラームの確認・復旧、障害マスク）
--   engineer : 設備担当（ノード・リンクの登録・変更）
--   admin    : 管理者（利用者・API キー・しきい値）
CREATE TABLE users (
    id                 BIGSERIAL PRIMARY KEY,
    email              CITEXT      NOT NULL UNIQUE,
    password_hash      TEXT        NOT NULL,
    display_name       TEXT        NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 50),
    role               TEXT        NOT NULL DEFAULT 'viewer' CHECK (role IN ('viewer', 'operator', 'engineer', 'admin')),
    is_active          BOOLEAN     NOT NULL DEFAULT TRUE,
    failed_login_count INTEGER     NOT NULL DEFAULT 0,
    locked_until       TIMESTAMPTZ,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER users_updated_at BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE refresh_tokens (
    id          UUID        PRIMARY KEY,
    user_id     BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash  TEXT        NOT NULL UNIQUE,      -- トークンそのものではなくハッシュを保存
    family_id   UUID        NOT NULL,             -- ローテーションしても引き継ぐ「ログインの系列」
    expires_at  TIMESTAMPTZ NOT NULL,
    revoked_at  TIMESTAMPTZ,
    user_agent  TEXT,
    ip_address  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX refresh_tokens_user_idx ON refresh_tokens (user_id);
CREATE INDEX refresh_tokens_family_idx ON refresh_tokens (family_id);

-- 収集装置（SNMP ポーラーや EMS）が使う API キー。人間ではなく「機械」の認証
CREATE TABLE api_keys (
    id           BIGSERIAL PRIMARY KEY,
    name         TEXT        NOT NULL,
    prefix       TEXT        NOT NULL UNIQUE,     -- 検索用（平文で保存してよい部分）
    key_hash     TEXT        NOT NULL,            -- キー全体の SHA-256
    scopes       TEXT[]      NOT NULL,            -- telemetry:ingest / alarm:ingest / read
    created_by   BIGINT      REFERENCES users (id) ON DELETE SET NULL,
    last_used_at TIMESTAMPTZ,
    revoked_at   TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_logs (
    id          BIGSERIAL PRIMARY KEY,
    actor_id    BIGINT,
    actor_type  TEXT        NOT NULL DEFAULT 'user',   -- user / api_key
    action      TEXT        NOT NULL,                   -- node.created / mask.cancelled など
    target_type TEXT,
    target_id   TEXT,
    ip_address  TEXT,
    request_id  TEXT,
    detail      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX audit_logs_created_idx ON audit_logs (created_at DESC, id DESC);
