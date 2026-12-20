-- ============================================================
-- 004: 稼働状態ビュー
--
-- ノードの「実際の稼働状態(oper_state)」は保存せず、アラームとトポロジーから毎回計算する。
--   保存すると「アラームは復旧したのに状態が down のまま」のようなズレが起きるため。
--
--   down        : 自分に根本原因アラーム（NODE_DOWN / POWER_FAILURE）が出ている
--   unreachable : 自分は無事だが、上流がすべて切れていてコアまで届かない（圏外）
--   degraded    : major 以上のアラームが出ている
--   up          : 正常
--
-- 【到達可能性の計算（再帰 CTE）】
--   ① 根（上流リンクを持たないノード＝ツリーの頂点）から出発
--   ② 切れていないリンクを a ← z 方向（上流 → 下流）にたどって「到達できるノード」を広げる
--   ③ 冗長構成（上流リンクが 2 本）なら、片方が切れても、もう片方から到達できれば unreachable にならない
-- ============================================================
CREATE VIEW node_status AS
WITH RECURSIVE
    root_alarms AS (
        SELECT a.node_id, a.link_id
        FROM alarms a JOIN alarm_types t ON t.code = a.alarm_type
        WHERE a.state = 'active' AND t.is_root_cause
    ),
    down_nodes AS (SELECT node_id FROM root_alarms WHERE node_id IS NOT NULL),
    cut_links AS (SELECT link_id FROM root_alarms WHERE link_id IS NOT NULL),
    -- 上流/下流の判定に使うのは物理の伝送リンクだけ（運用停止中のリンクは無いものとして扱う）
    tlinks AS (
        SELECT id, a_node_id, z_node_id FROM links
        WHERE is_transport_link(link_type) AND admin_state <> 'out_of_service'
    ),
    reachable (node_id) AS (
        SELECT n.id FROM nodes n
        WHERE NOT EXISTS (SELECT 1 FROM tlinks l WHERE l.a_node_id = n.id)       -- 根
          AND n.id NOT IN (SELECT node_id FROM down_nodes)
        UNION                                                                     -- UNION（ALL なし）で重複を除く → 循環しても止まる
        SELECT l.a_node_id FROM tlinks l JOIN reachable r ON l.z_node_id = r.node_id
        WHERE l.id NOT IN (SELECT link_id FROM cut_links)
          AND l.a_node_id NOT IN (SELECT node_id FROM down_nodes)
    ),
    flags AS (
        SELECT n.id AS node_id,
               n.id IN (SELECT node_id FROM down_nodes) AS is_down,
               -- 上流が健全か: 根である、または「切れていない上流リンクの先が到達可能」なものが 1 本でもある
               (NOT EXISTS (SELECT 1 FROM tlinks l WHERE l.a_node_id = n.id)
                OR EXISTS (SELECT 1 FROM tlinks l
                           WHERE l.a_node_id = n.id
                             AND l.id NOT IN (SELECT link_id FROM cut_links)
                             AND l.z_node_id IN (SELECT node_id FROM reachable))) AS upstream_ok,
               EXISTS (SELECT 1 FROM alarms a WHERE a.node_id = n.id AND a.state = 'active'
                       AND a.severity IN ('critical', 'major')) AS has_major
        FROM nodes n
    )
SELECT node_id, is_down, upstream_ok,
       CASE WHEN is_down THEN 'down'
            WHEN NOT upstream_ok THEN 'unreachable'
            WHEN has_major THEN 'degraded'
            ELSE 'up' END AS oper_state
FROM flags;

-- リンクの状態: 断(down) / 端のノードが落ちている・圏外(impacted) / 重いアラームあり(degraded) / 正常(up)
CREATE VIEW link_status AS
SELECT l.id AS link_id,
       CASE
           WHEN EXISTS (SELECT 1 FROM alarms a JOIN alarm_types t ON t.code = a.alarm_type
                        WHERE a.link_id = l.id AND a.state = 'active' AND t.is_root_cause) THEN 'down'
           WHEN za.oper_state IN ('down', 'unreachable') OR aa.oper_state = 'down' THEN 'impacted'
           WHEN EXISTS (SELECT 1 FROM alarms a WHERE a.link_id = l.id AND a.state = 'active'
                        AND a.severity IN ('critical', 'major')) THEN 'degraded'
           ELSE 'up'
       END AS oper_state
FROM links l
JOIN node_status aa ON aa.node_id = l.a_node_id
JOIN node_status za ON za.node_id = l.z_node_id;
