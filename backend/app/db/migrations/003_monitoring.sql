-- ============================================================
-- 003: 監視（トラフィック・KPI・アラーム・障害マスク）
-- ============================================================

-- ---------------------------------------------------------------- マスタ
-- アラーム種別の一覧。アラーム登録時に外部キーで「知らない種別」を弾く
CREATE TABLE alarm_types (
    code             TEXT    PRIMARY KEY,
    description      TEXT    NOT NULL,
    source_type      TEXT    NOT NULL CHECK (source_type IN ('node', 'link')),
    default_severity TEXT    NOT NULL CHECK (default_severity IN ('critical', 'major', 'minor', 'warning')),
    -- 根本原因になりうる種別（これが上流で起きていたら、下流のアラームは「派生」として抑止する）
    is_root_cause    BOOLEAN NOT NULL DEFAULT FALSE
);
INSERT INTO alarm_types (code, description, source_type, default_severity, is_root_cause) VALUES
    ('NODE_DOWN',        '装置ダウン（応答なし）',         'node', 'critical', TRUE),
    ('POWER_FAILURE',    '商用電源断',                     'node', 'critical', TRUE),
    ('LINK_DOWN',        'リンク断',                       'link', 'critical', TRUE),
    ('HIGH_UTILIZATION', 'リンク使用率超過（輻輳）',       'link', 'major',    FALSE),
    ('HIGH_ERROR_RATE',  'リンクのエラー率超過',           'link', 'minor',    FALSE),
    ('CPU_HIGH',         'CPU 使用率超過',                 'node', 'major',    FALSE),
    ('MEMORY_HIGH',      'メモリ使用率超過',               'node', 'major',    FALSE),
    ('TEMPERATURE_HIGH', '装置温度異常',                   'node', 'major',    FALSE),
    ('PRB_CONGESTION',   '無線リソース(PRB)逼迫',          'node', 'minor',    FALSE),
    ('SYNC_LOSS',        'GPS/PTP 同期外れ',               'node', 'major',    FALSE),
    ('CELL_OUTAGE',      'セル停波',                       'node', 'critical', FALSE),
    ('FAN_FAILURE',      'ファン故障',                     'node', 'minor',    FALSE);

CREATE OR REPLACE FUNCTION severity_rank(s TEXT) RETURNS INTEGER LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE s WHEN 'critical' THEN 4 WHEN 'major' THEN 3 WHEN 'minor' THEN 2 WHEN 'warning' THEN 1 ELSE 0 END
$$;

-- しきい値（観測値がこれを超えたら自動でアラームを上げる）
CREATE TABLE threshold_rules (
    metric     TEXT        PRIMARY KEY,
    alarm_type TEXT        NOT NULL REFERENCES alarm_types (code),
    warning    NUMERIC     NOT NULL,
    critical   NUMERIC     NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (warning < critical)
);
INSERT INTO threshold_rules (metric, alarm_type, warning, critical) VALUES
    ('link_utilization_pct', 'HIGH_UTILIZATION', 80, 95),
    ('link_error_rate_ppm',  'HIGH_ERROR_RATE',  100, 1000),
    ('node_cpu_pct',         'CPU_HIGH',         85, 95),
    ('node_mem_pct',         'MEMORY_HIGH',      85, 95),
    ('node_temperature_c',   'TEMPERATURE_HIGH', 65, 75),
    ('node_prb_util_pct',    'PRB_CONGESTION',   80, 95);

-- ---------------------------------------------------------------- 観測データ（時系列）
-- 【パーティショニング】
-- 5 分ごとに全リンクの値が届くと、1 万リンク × 288 回/日 = 288 万行/日。1 つの表に入れ続けると
-- インデックスが巨大になり、古いデータの削除（DELETE）も重い。
-- → 月ごとに表を分ける（パーティション）。検索は対象の月だけを見るので速く、
--   古い月は DROP TABLE で一瞬で消せる。アプリからは 1 つの表 traffic_samples に見える。
CREATE TABLE traffic_samples (
    link_id    BIGINT      NOT NULL REFERENCES links (id) ON DELETE CASCADE,
    ts         TIMESTAMPTZ NOT NULL,
    in_bps     BIGINT      NOT NULL CHECK (in_bps >= 0),    -- z → a 方向（下り）
    out_bps    BIGINT      NOT NULL CHECK (out_bps >= 0),   -- a → z 方向（上り）
    in_errors  INTEGER     NOT NULL DEFAULT 0 CHECK (in_errors >= 0),
    out_errors INTEGER     NOT NULL DEFAULT 0 CHECK (out_errors >= 0),
    packets    BIGINT      NOT NULL DEFAULT 0 CHECK (packets >= 0),
    PRIMARY KEY (link_id, ts)     -- パーティションのキー(ts)は主キーに含める必要がある
) PARTITION BY RANGE (ts);

CREATE TABLE node_kpi_samples (
    node_id       BIGINT       NOT NULL REFERENCES nodes (id) ON DELETE CASCADE,
    ts            TIMESTAMPTZ  NOT NULL,
    cpu_pct       NUMERIC(5,2) CHECK (cpu_pct BETWEEN 0 AND 100),
    mem_pct       NUMERIC(5,2) CHECK (mem_pct BETWEEN 0 AND 100),
    temperature_c NUMERIC(5,2),
    active_ues    INTEGER      CHECK (active_ues >= 0),           -- 接続中の端末数（無線装置）
    prb_util_pct  NUMERIC(5,2) CHECK (prb_util_pct BETWEEN 0 AND 100),
    PRIMARY KEY (node_id, ts)
) PARTITION BY RANGE (ts);

-- 2026-01〜2027-12 の月別パーティションを作る（DO ブロック = その場で実行する無名関数）
DO $$
DECLARE m DATE;
BEGIN
    FOR m IN SELECT generate_series(DATE '2026-01-01', DATE '2027-12-01', INTERVAL '1 month')::date LOOP
        EXECUTE format('CREATE TABLE traffic_samples_%s PARTITION OF traffic_samples FOR VALUES FROM (%L) TO (%L)',
                       to_char(m, 'YYYYMM'), m, m + INTERVAL '1 month');
        EXECUTE format('CREATE TABLE node_kpi_samples_%s PARTITION OF node_kpi_samples FOR VALUES FROM (%L) TO (%L)',
                       to_char(m, 'YYYYMM'), m, m + INTERVAL '1 month');
    END LOOP;
END $$;
-- どのパーティションにも入らない値の受け皿（これがないと範囲外の INSERT がエラーになる）
CREATE TABLE traffic_samples_default PARTITION OF traffic_samples DEFAULT;
CREATE TABLE node_kpi_samples_default PARTITION OF node_kpi_samples DEFAULT;
CREATE INDEX traffic_samples_ts_idx ON traffic_samples (ts DESC);
CREATE INDEX node_kpi_samples_ts_idx ON node_kpi_samples (ts DESC);

-- ---------------------------------------------------------------- アラーム
CREATE TABLE alarms (
    id               BIGSERIAL PRIMARY KEY,
    node_id          BIGINT      REFERENCES nodes (id) ON DELETE CASCADE,
    link_id          BIGINT      REFERENCES links (id) ON DELETE CASCADE,
    -- 生成列: 「どの設備のアラームか」を 1 つの文字列にする（重複判定の一意インデックスに使う）
    source_key       TEXT        GENERATED ALWAYS AS (
                         CASE WHEN node_id IS NOT NULL THEN 'node:' || node_id ELSE 'link:' || link_id END) STORED,
    alarm_type       TEXT        NOT NULL REFERENCES alarm_types (code),
    severity         TEXT        NOT NULL CHECK (severity IN ('critical', 'major', 'minor', 'warning')),
    state            TEXT        NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'cleared')),
    message          TEXT        NOT NULL DEFAULT '',
    origin           TEXT        NOT NULL DEFAULT 'ems' CHECK (origin IN ('ems', 'threshold', 'manual')),
    first_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    occurrence_count INTEGER     NOT NULL DEFAULT 1,   -- 同じアラームが何回届いたか（重複は 1 行にまとめる）
    cleared_at       TIMESTAMPTZ,
    acknowledged_at  TIMESTAMPTZ,
    acknowledged_by  BIGINT      REFERENCES users (id) ON DELETE SET NULL,
    mask_id          BIGINT,                           -- 発生時に適用された障害マスク（記録用）
    suppressed_by    BIGINT      REFERENCES alarms (id) ON DELETE SET NULL,  -- 根本原因のアラーム
    version          INTEGER     NOT NULL DEFAULT 1,
    CHECK (num_nonnulls(node_id, link_id) = 1),       -- ノードかリンクの「どちらか一方」
    CHECK ((state = 'cleared') = (cleared_at IS NOT NULL))
);
-- 部分ユニークインデックス: 「発生中(active)」のアラームは、同じ設備×同じ種別で 1 件だけ。
-- 復旧済み(cleared)は何件あってもよい（履歴）。→ 重複受信を INSERT ... ON CONFLICT で 1 行にまとめられる
CREATE UNIQUE INDEX alarms_active_uq ON alarms (source_key, alarm_type) WHERE state = 'active';
CREATE INDEX alarms_active_idx ON alarms (severity, last_seen_at DESC) WHERE state = 'active';
CREATE INDEX alarms_node_idx ON alarms (node_id, first_seen_at DESC);
CREATE INDEX alarms_link_idx ON alarms (link_id, first_seen_at DESC);
CREATE INDEX alarms_first_seen_idx ON alarms (first_seen_at DESC, id DESC);
CREATE INDEX alarms_suppressed_idx ON alarms (suppressed_by) WHERE suppressed_by IS NOT NULL;

-- アラームの履歴（いつ発生・確認・復旧・コメントされたか）
CREATE TABLE alarm_events (
    id         BIGSERIAL PRIMARY KEY,
    alarm_id   BIGINT      NOT NULL REFERENCES alarms (id) ON DELETE CASCADE,
    event      TEXT        NOT NULL CHECK (event IN
                   ('raised', 'repeated', 'severity_changed', 'acknowledged', 'unacknowledged', 'cleared', 'commented', 'suppressed', 'unsuppressed')),
    actor_id   BIGINT,
    note       TEXT        NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX alarm_events_alarm_idx ON alarm_events (alarm_id, created_at);

-- ---------------------------------------------------------------- 障害マスク
-- 工事・計画停止の間、対象設備のアラームを「出さない（画面に上げない）」ための設定。
-- アラーム自体は記録する（後から「工事中に何が起きたか」を確認できる）。
CREATE TABLE masks (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT        NOT NULL,
    scope_type  TEXT        NOT NULL CHECK (scope_type IN ('area', 'site', 'node', 'link')),
    scope_id    BIGINT      NOT NULL,
    alarm_types TEXT[],                 -- NULL = すべての種別
    severities  TEXT[],                 -- NULL = すべての重要度
    starts_at   TIMESTAMPTZ NOT NULL,
    ends_at     TIMESTAMPTZ NOT NULL,
    -- 範囲型（tstzrange）の生成列。「ある時刻を含むか」を @> 演算子で書け、GiST インデックスが効く
    period      TSTZRANGE   GENERATED ALWAYS AS (tstzrange(starts_at, ends_at, '[)')) STORED,
    reason      TEXT        NOT NULL,
    ticket_no   TEXT,                   -- 工事の管理番号など
    created_by  BIGINT      REFERENCES users (id) ON DELETE SET NULL,
    cancelled_at TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (ends_at > starts_at)
);
CREATE INDEX masks_period_idx ON masks USING gist (period) WHERE cancelled_at IS NULL;
ALTER TABLE alarms ADD FOREIGN KEY (mask_id) REFERENCES masks (id) ON DELETE SET NULL;

-- 指定時刻にアラームを覆う「有効なマスク」を 1 件返す（なければ NULL）。
-- マスクは時間が来れば自動的に効かなくなる（定期処理なしで「今」を基準に毎回判定するため）。
CREATE OR REPLACE FUNCTION matching_mask(p_node_id BIGINT, p_link_id BIGINT, p_alarm_type TEXT, p_severity TEXT, p_at TIMESTAMPTZ)
RETURNS BIGINT LANGUAGE sql STABLE AS $$
    WITH target_nodes AS (           -- リンクのアラームなら、両端のノードも対象に含める
        SELECT n.id, n.site_id, s.area_id FROM nodes n JOIN sites s ON s.id = n.site_id
        WHERE n.id = p_node_id
           OR n.id IN (SELECT a_node_id FROM links WHERE id = p_link_id
                       UNION SELECT z_node_id FROM links WHERE id = p_link_id)
    )
    SELECT m.id FROM masks m
    WHERE m.cancelled_at IS NULL
      AND m.period @> p_at
      AND (m.alarm_types IS NULL OR p_alarm_type = ANY (m.alarm_types))
      AND (m.severities IS NULL OR p_severity = ANY (m.severities))
      AND ((m.scope_type = 'link' AND m.scope_id = p_link_id)
        OR (m.scope_type = 'node' AND m.scope_id IN (SELECT id FROM target_nodes))
        OR (m.scope_type = 'site' AND m.scope_id IN (SELECT site_id FROM target_nodes))
        OR (m.scope_type = 'area' AND m.scope_id IN (SELECT area_id FROM target_nodes)))
    ORDER BY m.id
    LIMIT 1
$$;
