"use client";
/**
 * トポロジー図。GET /topology で「ノードとリンクの一覧」をもらい、画面側で配置して SVG で描く。
 * 上から コア装置 → コアルーター → 収容ルーター → CU/gNB/eNB → DU → RU の段に並べる。
 * 線の色: 停止＝赤の太線、影響（上流が止まって通信できない）＝オレンジの点線、論理リンク（N2/S1 など）＝灰色の点線。
 * 30 秒ごとに取り直すので、障害が起きると色が変わる。
 */
import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { api, type Area, type Topology } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { NODE_TYPE, OPER } from "@/lib/format";
import { ErrorMessage, StateBadge, Updated, useFetch } from "@/components/ui";

const TIER: Record<string, number> = {
  amf: 0, smf: 0, upf: 0, udm: 0, mme: 0, sgw: 0, pgw: 0, hss: 0,
  core_router: 1, agg_router: 2, access_router: 2, cu: 3, gnb: 3, enb: 3, du: 4, ru: 5,
};
const TIER_LABEL = ["コア（5GC / EPC）", "コアルーター", "収容ルーター", "CU / gNB / eNB", "DU", "RU"];
const LOGICAL = new Set(["n2", "n3", "n4", "s1_mme", "s1_u", "x2", "xn"]);   // 論理リンク（点線で描く）
const STATE_COLOR: Record<string, string> = { up: "var(--good)", degraded: "var(--warning)", down: "var(--critical)", unreachable: "var(--neutral)" };
const BOX = { w: 96, h: 34 };
const ROW = 92;
const TOP = 64;   // 同じ段どうしの弧（バスリンク）が上にはみ出さないよう余白をとる
const LEFT = 140;

export default function TopologyPage() {
  const user = useRequireAuth();
  const router = useRouter();
  const { data: areas } = useFetch(() => api<Area[]>("/areas"), []);
  const [areaId, setAreaId] = useState<string>("");
  const [logical, setLogical] = useState(false);
  const area = areaId || (areas?.[0] ? String(areas[0].id) : "");
  const { data, error, reload, updatedAt } = useFetch(
    async () => (area ? api<Topology>("/topology", { query: { area_id: area, include_logical: logical } }) : null), [area, logical], 30_000);

  const layout = useMemo(() => {
    if (!data) return null;
    const tiers: Topology["nodes"][] = TIER_LABEL.map(() => []);
    data.nodes.forEach((n) => tiers[TIER[n.node_type] ?? 3].push(n));
    tiers.forEach((t) => t.sort((a, b) => a.hostname.localeCompare(b.hostname)));
    const widest = Math.max(...tiers.map((t) => t.length), 1);
    const width = LEFT + widest * (BOX.w + 18) + 20;
    const pos = new Map<number, { x: number; y: number }>();
    tiers.forEach((t, ti) => {
      const span = width - LEFT - 20;
      t.forEach((n, i) => pos.set(n.id, { x: LEFT + (span / t.length) * (i + 0.5), y: TOP + ti * ROW }));
    });
    return { tiers, pos, width, height: TOP + (TIER_LABEL.length - 0.5) * ROW };
  }, [data]);

  if (!user) return null;
  return (
    <>
      <div className="row between">
        <h1>トポロジー</h1>
        <Updated at={updatedAt} onReload={reload} />
      </div>
      <div className="card row">
        <select value={area} onChange={(e) => setAreaId(e.target.value)}>
          {areas?.map((a) => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}
        </select>
        <label className="check"><input type="checkbox" checked={logical} onChange={(e) => setLogical(e.target.checked)} />論理リンク（N2 / N3 / S1 / X2 / Xn）も表示</label>
        <span className="small muted">凡例:</span>
        {(["up", "degraded", "down", "unreachable"] as const).map((s) => <StateBadge key={s} state={s} />)}
      </div>
      <ErrorMessage error={error} />
      {layout && data && (
        <div className="card topo">
          <svg viewBox={`0 0 ${layout.width} ${layout.height}`} role="img" aria-label="ネットワークトポロジー図">
            {TIER_LABEL.map((l, i) => <text key={l} x={10} y={TOP + i * ROW + 4} className="layer-label">{l}</text>)}
            {data.links.map((l) => {
              const a = layout.pos.get(l.a_node_id);
              const z = layout.pos.get(l.z_node_id);
              if (!a || !z) return null;
              const cls = ["edge", LOGICAL.has(l.link_type) ? "logical" : "", l.oper_state].join(" ");
              // 同じ段どうし（バスリンクなど）は弧にして、箱と重ならないようにする
              const d = a.y === z.y ? `M${a.x},${a.y - BOX.h / 2} Q${(a.x + z.x) / 2},${a.y - BOX.h / 2 - 26} ${z.x},${z.y - BOX.h / 2}` : `M${a.x},${a.y} L${z.x},${z.y}`;
              return (
                <path key={l.id} d={d} fill="none" className={cls} onClick={() => router.push(`/links/${l.id}`)} style={{ cursor: "pointer" }}>
                  <title>{`${l.name}\n${l.link_type} / ${OPER[l.oper_state].label}${l.utilization_pct !== null ? ` / 使用率 ${l.utilization_pct}%` : ""}`}</title>
                </path>
              );
            })}
            {data.nodes.map((n) => {
              const p = layout.pos.get(n.id)!;
              return (
                <g key={n.id} className="node" transform={`translate(${p.x - BOX.w / 2},${p.y - BOX.h / 2})`} onClick={() => router.push(`/nodes/${n.id}`)} style={{ cursor: "pointer" }}>
                  <title>{`${n.hostname}（${NODE_TYPE[n.node_type]}）\n状態: ${OPER[n.oper_state].label} / アラーム ${n.active_alarm_count} 件`}</title>
                  <rect width={BOX.w} height={BOX.h} rx={5} fill={n.oper_state === "down" ? "#3a1416" : "#111"} stroke={STATE_COLOR[n.oper_state]}
                    strokeDasharray={n.oper_state === "unreachable" ? "4 3" : undefined} />
                  <text x={6} y={14} className="mono">{n.hostname.slice(4)}</text>
                  <text x={6} y={27} style={{ fill: STATE_COLOR[n.oper_state], fontSize: 9.5 }}>
                    {OPER[n.oper_state].icon} {OPER[n.oper_state].label}{n.active_alarm_count > 0 ? ` ・${n.active_alarm_count}件` : ""}
                  </text>
                </g>
              );
            })}
          </svg>
          <p className="small muted">箱や線をクリックすると詳細へ移動します。冗長構成（2 本の上り）がある装置は、片方の上流が止まっても「正常」のままです。</p>
        </div>
      )}
    </>
  );
}
