-- ============================================================
-- 003: カート・クーポン・チェックアウト・注文・決済・レビュー
-- ============================================================

CREATE TABLE cart_items (
    user_id    BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    variant_id BIGINT      NOT NULL REFERENCES product_variants (id) ON DELETE CASCADE,
    quantity   INTEGER     NOT NULL CHECK (quantity BETWEEN 1 AND 99),
    added_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, variant_id)
);

CREATE TABLE coupons (
    id             BIGSERIAL PRIMARY KEY,
    shop_id        BIGINT      NOT NULL REFERENCES shops (id) ON DELETE CASCADE,
    code           CITEXT      NOT NULL UNIQUE,
    kind           TEXT        NOT NULL CHECK (kind IN ('percent', 'fixed')),
    value          INTEGER     NOT NULL CHECK (value > 0),
    min_subtotal   INTEGER     NOT NULL DEFAULT 0,
    max_discount   INTEGER,                      -- percent の割引上限
    starts_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    ends_at        TIMESTAMPTZ,
    usage_limit    INTEGER,                      -- 全体の利用上限（NULL=無制限）
    per_user_limit INTEGER     NOT NULL DEFAULT 1,
    used_count     INTEGER     NOT NULL DEFAULT 0,
    is_active      BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (kind <> 'percent' OR value <= 100),
    CHECK (usage_limit IS NULL OR used_count <= usage_limit)
);

-- チェックアウト = 1 回の支払い単位。複数ショップの商品を買うと、ショップごとに注文(orders)が分かれる
CREATE TABLE checkouts (
    id               UUID        PRIMARY KEY,
    user_id          BIGINT      NOT NULL REFERENCES users (id),
    status           TEXT        NOT NULL DEFAULT 'pending_payment'
                     CHECK (status IN ('pending_payment', 'paid', 'expired', 'cancelled')),
    total_amount     INTEGER     NOT NULL,
    shipping_address JSONB       NOT NULL,    -- 住所は注文時点のスナップショットを保存（後で住所を変えても注文は変わらない）
    expires_at       TIMESTAMPTZ NOT NULL,    -- これを過ぎても未払いなら在庫確保を解放する
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER checkouts_updated_at BEFORE UPDATE ON checkouts FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE INDEX checkouts_pending_idx ON checkouts (expires_at) WHERE status = 'pending_payment';

-- 注文番号用のシーケンス
CREATE SEQUENCE order_number_seq START 100001;

CREATE TABLE orders (
    id               BIGSERIAL PRIMARY KEY,
    order_number     TEXT        NOT NULL UNIQUE,
    checkout_id      UUID        NOT NULL REFERENCES checkouts (id),
    user_id          BIGINT      NOT NULL REFERENCES users (id),
    shop_id          BIGINT      NOT NULL REFERENCES shops (id),
    -- 状態遷移（ステートマシン）は app/modules/orders/state.py で定義
    status           TEXT        NOT NULL DEFAULT 'pending_payment' CHECK (status IN
                     ('pending_payment', 'paid', 'processing', 'shipped', 'delivered', 'cancelled', 'refunded')),
    subtotal         INTEGER     NOT NULL,
    discount         INTEGER     NOT NULL DEFAULT 0,
    shipping_fee     INTEGER     NOT NULL DEFAULT 0,
    tax              INTEGER     NOT NULL DEFAULT 0,
    total            INTEGER     NOT NULL,
    coupon_id        BIGINT      REFERENCES coupons (id),
    shipping_address JSONB       NOT NULL,
    version          INTEGER     NOT NULL DEFAULT 1,
    paid_at          TIMESTAMPTZ,
    shipped_at       TIMESTAMPTZ,
    delivered_at     TIMESTAMPTZ,
    cancelled_at     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (total = subtotal - discount + shipping_fee + tax)
);
CREATE TRIGGER orders_updated_at BEFORE UPDATE ON orders FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE INDEX orders_user_idx ON orders (user_id, created_at DESC, id DESC);
CREATE INDEX orders_shop_idx ON orders (shop_id, created_at DESC, id DESC);
CREATE INDEX orders_checkout_idx ON orders (checkout_id);

CREATE TABLE order_items (
    id           BIGSERIAL PRIMARY KEY,
    order_id     BIGINT  NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    variant_id   BIGINT  NOT NULL REFERENCES product_variants (id),
    product_id   BIGINT  NOT NULL REFERENCES products (id),
    -- 商品名・価格は注文時点のスナップショット（後から商品を値上げしても過去の注文は変わらない）
    product_name TEXT    NOT NULL,
    variant_name TEXT    NOT NULL,
    sku          TEXT    NOT NULL,
    unit_price   INTEGER NOT NULL,
    quantity     INTEGER NOT NULL CHECK (quantity > 0),
    line_total   INTEGER NOT NULL
);
CREATE INDEX order_items_order_idx ON order_items (order_id);
CREATE INDEX order_items_product_idx ON order_items (product_id);

CREATE TABLE order_status_history (
    id          BIGSERIAL PRIMARY KEY,
    order_id    BIGINT      NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    from_status TEXT,
    to_status   TEXT        NOT NULL,
    actor_id    BIGINT,
    note        TEXT        NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX order_status_history_order_idx ON order_status_history (order_id, created_at);

CREATE TABLE coupon_redemptions (
    id         BIGSERIAL PRIMARY KEY,
    coupon_id  BIGINT      NOT NULL REFERENCES coupons (id),
    user_id    BIGINT      NOT NULL REFERENCES users (id),
    order_id   BIGINT      NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX coupon_redemptions_user_idx ON coupon_redemptions (coupon_id, user_id);

CREATE TABLE shipments (
    id              BIGSERIAL PRIMARY KEY,
    order_id        BIGINT      NOT NULL UNIQUE REFERENCES orders (id) ON DELETE CASCADE,
    carrier         TEXT        NOT NULL,
    tracking_number TEXT        NOT NULL,
    shipped_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at    TIMESTAMPTZ
);

-- 決済（外部の決済代行サービスを想定。開発用に「MockPay」というモックを内蔵）
CREATE TABLE payment_intents (
    id           UUID        PRIMARY KEY,
    checkout_id  UUID        NOT NULL REFERENCES checkouts (id),
    provider     TEXT        NOT NULL,
    provider_ref TEXT        NOT NULL UNIQUE,
    amount       INTEGER     NOT NULL,
    status       TEXT        NOT NULL DEFAULT 'requires_payment'
                 CHECK (status IN ('requires_payment', 'succeeded', 'failed', 'cancelled', 'refunded')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER payment_intents_updated_at BEFORE UPDATE ON payment_intents FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 決済サービスから届いた Webhook イベント。主キーをイベント ID にして「同じ通知の二重処理」を防ぐ
CREATE TABLE payment_events (
    id           TEXT        PRIMARY KEY,
    provider     TEXT        NOT NULL,
    type         TEXT        NOT NULL,
    payload      JSONB       NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE refunds (
    id                BIGSERIAL PRIMARY KEY,
    order_id          BIGINT      NOT NULL REFERENCES orders (id),
    payment_intent_id UUID        NOT NULL REFERENCES payment_intents (id),
    amount            INTEGER     NOT NULL CHECK (amount > 0),
    reason            TEXT        NOT NULL DEFAULT '',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE reviews (
    id         BIGSERIAL PRIMARY KEY,
    product_id BIGINT      NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    user_id    BIGINT      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    rating     SMALLINT    NOT NULL CHECK (rating BETWEEN 1 AND 5),
    title      TEXT        NOT NULL DEFAULT '',
    body       TEXT        NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (product_id, user_id)    -- 1 商品につき 1 人 1 レビュー
);
CREATE TRIGGER reviews_updated_at BEFORE UPDATE ON reviews FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE INDEX reviews_product_idx ON reviews (product_id, created_at DESC);
