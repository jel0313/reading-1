-- ============================================================
-- 002: ショップ（テナント）・カタログ・在庫
-- 【マルチテナント】
--   ショップ = テナント。ショップに属するデータは必ず shop_id を持ち、
--   すべてのクエリで shop_id を条件に入れることでテナント間のデータ漏えいを防ぐ。
-- ============================================================

CREATE TABLE shops (
    id          BIGSERIAL PRIMARY KEY,
    slug        TEXT        NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{2,39}$'),
    name        TEXT        NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
    description TEXT        NOT NULL DEFAULT '',
    -- 出店審査: pending(審査中) → active(公開) / suspended(停止)
    status      TEXT        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'suspended')),
    owner_id    BIGINT      NOT NULL REFERENCES users (id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER shops_updated_at BEFORE UPDATE ON shops FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE shop_members (
    shop_id    BIGINT      NOT NULL REFERENCES shops (id) ON DELETE CASCADE,
    user_id    BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    role       TEXT        NOT NULL CHECK (role IN ('owner', 'manager', 'staff')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (shop_id, user_id)
);
CREATE INDEX shop_members_user_idx ON shop_members (user_id);

-- 外部システム連携用の API キー（例: 在庫管理システムから在庫を更新する）
-- 形式: sk_<prefix>_<secret>。prefix で検索し、全体のハッシュを比較する。
CREATE TABLE api_keys (
    id           BIGSERIAL PRIMARY KEY,
    shop_id      BIGINT      NOT NULL REFERENCES shops (id) ON DELETE CASCADE,
    name         TEXT        NOT NULL,
    prefix       TEXT        NOT NULL UNIQUE,
    key_hash     TEXT        NOT NULL,
    scopes       TEXT[]      NOT NULL,       -- このキーに許可する権限（最小権限の原則）
    created_by   BIGINT      REFERENCES users (id) ON DELETE SET NULL,
    last_used_at TIMESTAMPTZ,
    expires_at   TIMESTAMPTZ,
    revoked_at   TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- カテゴリは木構造（隣接リストモデル）。子孫の取得は再帰 CTE で行う。
CREATE TABLE categories (
    id         BIGSERIAL PRIMARY KEY,
    parent_id  BIGINT REFERENCES categories (id) ON DELETE RESTRICT,
    name       TEXT    NOT NULL,
    slug       TEXT    NOT NULL UNIQUE,
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX categories_parent_idx ON categories (parent_id);

CREATE TABLE products (
    id           BIGSERIAL PRIMARY KEY,
    shop_id      BIGINT       NOT NULL REFERENCES shops (id) ON DELETE CASCADE,
    category_id  BIGINT       REFERENCES categories (id) ON DELETE SET NULL,
    name         TEXT         NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    description  TEXT         NOT NULL DEFAULT '',
    status       TEXT         NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'archived')),
    -- 検索・並び替え用に「最安バリエーション価格」を非正規化して持つ（読み取りを速くするための意図的な重複）
    min_price    INTEGER      NOT NULL DEFAULT 0,
    rating_avg   NUMERIC(3,2) NOT NULL DEFAULT 0,
    rating_count INTEGER      NOT NULL DEFAULT 0,
    version      INTEGER      NOT NULL DEFAULT 1,  -- 楽観的ロック
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    deleted_at   TIMESTAMPTZ                       -- 論理削除（注文履歴から参照されるため物理削除しない）
);
CREATE TRIGGER products_updated_at BEFORE UPDATE ON products FOR EACH ROW EXECUTE FUNCTION set_updated_at();
-- 公開商品一覧用（部分インデックス: 削除済みは索引に含めない）
CREATE INDEX products_public_idx ON products (status, created_at DESC, id DESC) WHERE deleted_at IS NULL;
CREATE INDEX products_shop_idx ON products (shop_id) WHERE deleted_at IS NULL;
CREATE INDEX products_category_idx ON products (category_id) WHERE deleted_at IS NULL;
-- あいまい検索用の GIN インデックス（ILIKE '%キーワード%' を高速化）
CREATE INDEX products_name_trgm_idx ON products USING gin (name gin_trgm_ops);

-- バリエーション（SKU 単位: サイズ・色など）。価格と在庫は SKU 単位で持つ
CREATE TABLE product_variants (
    id               BIGSERIAL PRIMARY KEY,
    product_id       BIGINT      NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    sku              TEXT        NOT NULL UNIQUE,
    name             TEXT        NOT NULL,
    price            INTEGER     NOT NULL CHECK (price >= 0),      -- 円（整数）。お金に float は使わない
    compare_at_price INTEGER     CHECK (compare_at_price IS NULL OR compare_at_price >= price),
    attributes       JSONB       NOT NULL DEFAULT '{}'::jsonb,     -- {"color": "red", "size": "M"}
    is_active        BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX product_variants_product_idx ON product_variants (product_id);

CREATE TABLE product_images (
    id           BIGSERIAL PRIMARY KEY,
    product_id   BIGINT      NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    storage_key  TEXT        NOT NULL,     -- オブジェクトストレージ上のキー（URL は都度生成）
    content_type TEXT        NOT NULL,
    size_bytes   INTEGER     NOT NULL,
    sort_order   INTEGER     NOT NULL DEFAULT 0,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 在庫: on_hand(実在庫) と reserved(注文で確保済み) を分けて持つ。
-- 販売可能数 = on_hand - reserved。CHECK 制約で「マイナス在庫」「確保しすぎ」を DB が拒否する。
CREATE TABLE inventory (
    variant_id BIGINT      PRIMARY KEY REFERENCES product_variants (id) ON DELETE CASCADE,
    on_hand    INTEGER     NOT NULL DEFAULT 0 CHECK (on_hand >= 0),
    reserved   INTEGER     NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (reserved <= on_hand)
);
CREATE TRIGGER inventory_updated_at BEFORE UPDATE ON inventory FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 在庫の増減履歴（台帳）。現在値だけでなく「なぜ変わったか」を必ず記録する
CREATE TABLE stock_movements (
    id             BIGSERIAL PRIMARY KEY,
    variant_id     BIGINT      NOT NULL REFERENCES product_variants (id) ON DELETE CASCADE,
    delta_on_hand  INTEGER     NOT NULL DEFAULT 0,
    delta_reserved INTEGER     NOT NULL DEFAULT 0,
    reason         TEXT        NOT NULL,  -- adjust / reserve / release / commit / restock
    ref_type       TEXT,
    ref_id         TEXT,
    actor_id       BIGINT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX stock_movements_variant_idx ON stock_movements (variant_id, created_at DESC);
