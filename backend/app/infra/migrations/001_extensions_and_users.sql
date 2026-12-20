-- ============================================================
-- 001: 拡張機能・ユーザー・認証関連
-- ============================================================
-- citext : 大文字小文字を区別しない文字列型（メールアドレスに最適）
-- pg_trgm: 3文字単位(トライグラム)のあいまい検索。日本語の部分一致検索にも使える
CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- updated_at 自動更新トリガー関数（全テーブル共通）
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TABLE users (
    id                 BIGSERIAL PRIMARY KEY,
    email              CITEXT      NOT NULL UNIQUE,
    password_hash      TEXT,                       -- OAuth だけで登録したユーザーは NULL
    display_name       TEXT        NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 50),
    -- プラットフォーム全体での役割（ショップ内の役割は shop_members.role）
    role               TEXT        NOT NULL DEFAULT 'customer' CHECK (role IN ('customer', 'support', 'admin')),
    status             TEXT        NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
    email_verified_at  TIMESTAMPTZ,
    -- TOTP(2段階認証)の秘密鍵は「暗号化して」保存する（ハッシュではダメ。検証時に元の値が必要なため）
    totp_secret_enc    TEXT,
    totp_enabled_at    TIMESTAMPTZ,
    failed_login_count INTEGER     NOT NULL DEFAULT 0,
    locked_until       TIMESTAMPTZ,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER users_updated_at BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 外部 ID プロバイダ(Google 等)との紐付け。1 ユーザーが複数の連携を持てる
CREATE TABLE user_identities (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    provider   TEXT        NOT NULL,
    subject    TEXT        NOT NULL,  -- プロバイダ側のユーザー ID（sub）
    email      CITEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (provider, subject)
);

-- 2FA のリカバリーコード（使い捨て・ハッシュで保存）
CREATE TABLE recovery_codes (
    id        BIGSERIAL PRIMARY KEY,
    user_id   BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    code_hash TEXT        NOT NULL,
    used_at   TIMESTAMPTZ
);
CREATE INDEX recovery_codes_user_idx ON recovery_codes (user_id);

CREATE TABLE refresh_tokens (
    id           UUID        PRIMARY KEY,
    user_id      BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash   TEXT        NOT NULL UNIQUE,
    family_id    UUID        NOT NULL,
    expires_at   TIMESTAMPTZ NOT NULL,
    revoked_at   TIMESTAMPTZ,
    replaced_by  UUID,
    user_agent   TEXT,
    ip_address   TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX refresh_tokens_user_idx ON refresh_tokens (user_id);
CREATE INDEX refresh_tokens_family_idx ON refresh_tokens (family_id);

-- メール認証・パスワードリセット用の使い捨てトークン（ハッシュで保存）
CREATE TABLE one_time_tokens (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    purpose    TEXT        NOT NULL CHECK (purpose IN ('email_verify', 'password_reset')),
    token_hash TEXT        NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at    TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE addresses (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name        TEXT        NOT NULL,
    postal_code TEXT        NOT NULL CHECK (postal_code ~ '^\d{3}-?\d{4}$'),
    prefecture  TEXT        NOT NULL,
    city        TEXT        NOT NULL,
    line1       TEXT        NOT NULL,
    line2       TEXT        NOT NULL DEFAULT '',
    phone       TEXT        NOT NULL,
    is_default  BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- 部分ユニークインデックス: 「1 ユーザーにつきデフォルト住所は 1 件まで」を DB で保証する
CREATE UNIQUE INDEX addresses_one_default_per_user ON addresses (user_id) WHERE is_default;
