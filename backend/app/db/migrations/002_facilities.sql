-- ============================================================
-- 002: 設備（エリア → 局舎 → ノード → インターフェース、リンク）
--
--   areas ─< sites ─< nodes ─< interfaces >─ links ─< interfaces
--
-- 【リンクの向き】
--   a 側 = 下流（無線側）、z 側 = 上流（コア側）。
--   例) gNB(a) ──backhaul── 集約ルーター(z)
--   この向きを使って「上流の障害で下流が影響を受ける」を判定する（障害の抑止・影響範囲分析）。
-- ============================================================

CREATE TABLE areas (
    id         BIGSERIAL PRIMARY KEY,
    code       TEXT        NOT NULL UNIQUE CHECK (code ~ '^[A-Z][A-Z0-9_]{1,19}$'),   -- KANTO
    name       TEXT        NOT NULL,                                                   -- 関東
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 局舎（データセンター・中継局・基地局サイト）
CREATE TABLE sites (
    id         BIGSERIAL PRIMARY KEY,
    area_id    BIGINT       NOT NULL REFERENCES areas (id) ON DELETE RESTRICT,  -- 局舎があるエリアは消せない
    code       TEXT         NOT NULL UNIQUE CHECK (code ~ '^[A-Z]{3}-[A-Z0-9]{2,12}$'), -- TKY-DC01
    name       TEXT         NOT NULL,
    site_type  TEXT         NOT NULL CHECK (site_type IN ('core_dc', 'central_office', 'base_station')),
    prefecture TEXT         NOT NULL,
    address    TEXT         NOT NULL DEFAULT '',
    latitude   NUMERIC(9,6) CHECK (latitude BETWEEN -90 AND 90),
    longitude  NUMERIC(9,6) CHECK (longitude BETWEEN -180 AND 180),
    created_at TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE TRIGGER sites_updated_at BEFORE UPDATE ON sites FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE INDEX sites_area_idx ON sites (area_id);

-- ノード（ネットワーク装置）
CREATE TABLE nodes (
    id               BIGSERIAL PRIMARY KEY,
    site_id          BIGINT      NOT NULL REFERENCES sites (id) ON DELETE RESTRICT,
    hostname         TEXT        NOT NULL UNIQUE CHECK (hostname ~ '^[A-Z]{3}-[A-Z]{2,5}[0-9]{2,4}$'),  -- TKY-GNB0001
    node_type        TEXT        NOT NULL CHECK (node_type IN (
                         'amf', 'smf', 'upf', 'udm', 'mme', 'sgw', 'pgw', 'hss',      -- コア（5GC / EPC）
                         'core_router', 'agg_router', 'access_router',                -- 伝送
                         'cu', 'du', 'ru', 'gnb', 'enb')),                            -- 無線（RAN）
    -- 生成列: node_type から自動で決まる「層」。アプリで計算せず DB に持たせると、検索・集計で使える
    layer            TEXT        GENERATED ALWAYS AS (
                         CASE
                             WHEN node_type IN ('amf', 'smf', 'upf', 'udm', 'mme', 'sgw', 'pgw', 'hss') THEN 'core'
                             WHEN node_type IN ('core_router', 'agg_router', 'access_router') THEN 'transport'
                             ELSE 'ran'
                         END) STORED,
    technology       TEXT        NOT NULL CHECK (technology IN ('5G', 'LTE', '5G/LTE', 'common')),
    vendor           TEXT        NOT NULL,
    model            TEXT        NOT NULL,
    software_version TEXT        NOT NULL DEFAULT '',
    mgmt_ip          INET        NOT NULL UNIQUE,   -- inet 型: IP アドレスとして検証・比較・範囲検索ができる
    -- 運用状態（人が決める）。実際の稼働状態(oper_state)はアラームから計算する（API で返す）
    admin_state      TEXT        NOT NULL DEFAULT 'in_service' CHECK (admin_state IN ('in_service', 'maintenance', 'out_of_service')),
    serial_number    TEXT,
    attributes       JSONB       NOT NULL DEFAULT '{}'::jsonb,   -- 装置ごとに違う項目（セル数・周波数帯など）
    version          INTEGER     NOT NULL DEFAULT 1,            -- 楽観的ロック（ETag / If-Match）
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER nodes_updated_at BEFORE UPDATE ON nodes FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE INDEX nodes_site_idx ON nodes (site_id);
CREATE INDEX nodes_type_idx ON nodes (layer, node_type);

CREATE TABLE interfaces (
    id          BIGSERIAL PRIMARY KEY,
    node_id     BIGINT      NOT NULL REFERENCES nodes (id) ON DELETE CASCADE,
    name        TEXT        NOT NULL CHECK (name ~ '^[A-Za-z0-9/\-.:]{1,40}$'),   -- xe-0/0/1, eth0
    speed_mbps  INTEGER     NOT NULL CHECK (speed_mbps > 0),
    description TEXT        NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (node_id, name),
    UNIQUE (id, node_id)   -- 複合外部キーの参照先にするため（下の links を参照）
);

-- リンク種別ごとに「どのノード種別とどのノード種別をつないでよいか」をデータで持つ。
-- ルールを if 文でコードに書かず表にすると、ルール追加がデータの追加だけで済む。
CREATE TABLE link_type_rules (
    link_type   TEXT NOT NULL,
    a_node_type TEXT NOT NULL,
    z_node_type TEXT NOT NULL,
    PRIMARY KEY (link_type, a_node_type, z_node_type)
);
INSERT INTO link_type_rules (link_type, a_node_type, z_node_type)
SELECT r.link_type, a.t, z.t
FROM (VALUES
    ('fronthaul',   ARRAY['ru'],                                 ARRAY['du']),
    ('midhaul',     ARRAY['du'],                                 ARRAY['cu']),
    ('backhaul',    ARRAY['gnb', 'enb', 'cu'],                   ARRAY['access_router', 'agg_router']),
    ('aggregation', ARRAY['access_router', 'agg_router'],        ARRAY['agg_router', 'core_router']),
    ('core',        ARRAY['core_router'],                        ARRAY['core_router']),
    ('n2',          ARRAY['core_router', 'gnb', 'cu'],           ARRAY['amf']),
    ('n3',          ARRAY['core_router', 'gnb', 'cu'],           ARRAY['upf']),
    ('n4',          ARRAY['upf'],                                ARRAY['smf']),
    ('s1_mme',      ARRAY['core_router', 'enb'],                 ARRAY['mme']),
    ('s1_u',        ARRAY['core_router', 'enb'],                 ARRAY['sgw', 'pgw']),
    ('x2',          ARRAY['enb', 'gnb'],                         ARRAY['enb', 'gnb']),
    ('xn',          ARRAY['gnb'],                                ARRAY['gnb']),
    -- バスリンク: コア装置どうしを局内のサービスバス（SBI 等）でつなぐ
    ('bus',         ARRAY['amf', 'smf', 'upf', 'udm', 'mme', 'sgw', 'pgw', 'hss', 'core_router'],
                    ARRAY['amf', 'smf', 'upf', 'udm', 'mme', 'sgw', 'pgw', 'hss', 'core_router'])
) AS r (link_type, a_types, z_types)
CROSS JOIN LATERAL unnest(r.a_types) AS a (t)
CROSS JOIN LATERAL unnest(r.z_types) AS z (t);

CREATE TABLE links (
    id               BIGSERIAL PRIMARY KEY,
    name             TEXT        NOT NULL UNIQUE,
    link_type        TEXT        NOT NULL CHECK (link_type IN
                         ('fronthaul', 'midhaul', 'backhaul', 'aggregation', 'core', 'n2', 'n3', 'n4', 's1_mme', 's1_u', 'x2', 'xn', 'bus')),
    a_node_id        BIGINT      NOT NULL,
    a_interface_id   BIGINT      NOT NULL,
    z_node_id        BIGINT      NOT NULL,
    z_interface_id   BIGINT      NOT NULL,
    capacity_mbps    INTEGER     NOT NULL CHECK (capacity_mbps > 0),
    admin_state      TEXT        NOT NULL DEFAULT 'in_service' CHECK (admin_state IN ('in_service', 'maintenance', 'out_of_service')),
    redundancy_group TEXT,                  -- 冗長構成（同じグループのリンクは互いに予備）
    description      TEXT        NOT NULL DEFAULT '',
    version          INTEGER     NOT NULL DEFAULT 1,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (a_node_id <> z_node_id),        -- 自分自身へのループは禁止
    -- 複合外部キー: 「a_interface_id は本当に a_node_id のインターフェースか」を DB が保証する
    FOREIGN KEY (a_interface_id, a_node_id) REFERENCES interfaces (id, node_id) ON DELETE RESTRICT,
    FOREIGN KEY (z_interface_id, z_node_id) REFERENCES interfaces (id, node_id) ON DELETE RESTRICT
);
CREATE TRIGGER links_updated_at BEFORE UPDATE ON links FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE INDEX links_a_idx ON links (a_node_id);
CREATE INDEX links_z_idx ON links (z_node_id);

-- 1 つのインターフェースは 1 本のリンクにしか使えない。
-- a 側・z 側の両方の列にまたがる一意性は UNIQUE 制約では書けないので、トリガーで検証する。
CREATE OR REPLACE FUNCTION ensure_interfaces_free() RETURNS trigger AS $$
BEGIN
    IF NEW.a_interface_id = NEW.z_interface_id THEN
        RAISE EXCEPTION 'same interface on both ends' USING ERRCODE = 'check_violation', CONSTRAINT = 'links_interface_in_use';
    END IF;
    IF EXISTS (
        SELECT 1 FROM links
        WHERE id IS DISTINCT FROM NEW.id
          AND (a_interface_id IN (NEW.a_interface_id, NEW.z_interface_id)
               OR z_interface_id IN (NEW.a_interface_id, NEW.z_interface_id))
    ) THEN
        RAISE EXCEPTION 'interface already used by another link'
            USING ERRCODE = 'unique_violation', CONSTRAINT = 'links_interface_in_use';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER links_interfaces_free BEFORE INSERT OR UPDATE OF a_interface_id, z_interface_id ON links
    FOR EACH ROW EXECUTE FUNCTION ensure_interfaces_free();

-- 上流/下流をたどるのは「物理の伝送路」だけ（N2/N3 などの論理リンクは、切れても配下が圏外になるわけではない）
CREATE OR REPLACE FUNCTION is_transport_link(link_type TEXT) RETURNS BOOLEAN
    LANGUAGE sql IMMUTABLE AS $$ SELECT link_type IN ('fronthaul', 'midhaul', 'backhaul', 'aggregation') $$;
