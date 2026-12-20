"use client";
/**
 * リンク一覧と登録。
 * 登録 POST /links で、サーバーは次を検証する（エラーコードで理由が分かる）:
 *   - 両端のインターフェースが存在するか（INTERFACE_NOT_FOUND）
 *   - リンク種別と両端の装置の組み合わせが正しいか（LINK_TYPE_NOT_ALLOWED: 例 fronthaul は RU→DU だけ）
 *   - 容量がインターフェースの速度を超えないか（LINK_CAPACITY_EXCEEDS_INTERFACE）
 *   - インターフェースが別のリンクで使用中でないか（INTERFACE_IN_USE: DB のトリガーが判定）
 */
import Link from "next/link";
import { useState } from "react";
import { api, type Interface, type Link as LinkT, type Node, type OffsetPage } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { LINK_TYPE, mbps } from "@/lib/format";
import { Empty, ErrorMessage, StateBadge, useAction, useFetch } from "@/components/ui";
import { UtilBar } from "@/components/charts";

type Rule = { link_type: string; a_node_types: string[]; z_node_types: string[] };

function NodeIfPicker({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  const [q, setQ] = useState("");
  const { data: nodes } = useFetch(() => api<OffsetPage<Node>>("/nodes", { query: { q, limit: 20 } }), [q]);
  const [nodeId, setNodeId] = useState("");
  const { data: ifs } = useFetch(async () => (nodeId ? api<Interface[]>(`/nodes/${nodeId}/interfaces`) : []), [nodeId]);
  return (
    <fieldset className="card" style={{ margin: 0 }}>
      <legend className="small muted">{label}</legend>
      <input placeholder="ホスト名で検索" value={q} onChange={(e) => setQ(e.target.value)} />
      <select value={nodeId} onChange={(e) => { setNodeId(e.target.value); onChange(""); }} style={{ width: "100%", marginTop: 6 }}>
        <option value="">ノードを選択…</option>
        {nodes?.items.map((n) => <option key={n.id} value={n.id}>{n.hostname}（{n.node_type}）</option>)}
      </select>
      <select value={value} onChange={(e) => onChange(e.target.value)} style={{ width: "100%", marginTop: 6 }} required>
        <option value="">インターフェースを選択…</option>
        {ifs?.map((i) => <option key={i.id} value={i.id} disabled={!!i.link_id}>{i.name} {mbps(i.speed_mbps)}{i.link_id ? "（使用中）" : ""}</option>)}
      </select>
    </fieldset>
  );
}

function CreateLink({ rules, onCreated }: { rules: Rule[]; onCreated: (id: number) => void }) {
  const [type, setType] = useState("backhaul");
  const [a, setA] = useState("");
  const [z, setZ] = useState("");
  const [cap, setCap] = useState("");
  const act = useAction();
  const rule = rules.find((r) => r.link_type === type);
  return (
    <form className="card" onSubmit={async (e) => {
      e.preventDefault();
      const r = await act.run(() => api<LinkT>("/links", { method: "POST", body: { link_type: type, a_interface_id: Number(a), z_interface_id: Number(z), capacity_mbps: cap ? Number(cap) : null } }));
      if (r) onCreated(r.id);
    }}>
      <h2>リンクを登録</h2>
      <div className="row">
        <label>種別<select value={type} onChange={(e) => setType(e.target.value)}>
          {rules.map((r) => <option key={r.link_type} value={r.link_type}>{LINK_TYPE[r.link_type] ?? r.link_type}</option>)}
        </select></label>
        <label>容量 Mbps（省略可）<input type="number" value={cap} onChange={(e) => setCap(e.target.value)} min={1} /></label>
        {rule && <span className="small muted">許可: [{rule.a_node_types.join(", ")}] → [{rule.z_node_types.join(", ")}]</span>}
      </div>
      <div className="cols">
        <NodeIfPicker label="A 端（下流・無線側）" value={a} onChange={setA} />
        <NodeIfPicker label="Z 端（上流・コア側）" value={z} onChange={setZ} />
      </div>
      <ErrorMessage error={act.error} />
      <button style={{ marginTop: 10 }} disabled={act.busy}>登録</button>
    </form>
  );
}

export default function LinksPage() {
  const user = useRequireAuth();
  const { can } = useAuth();
  const [type, setType] = useState("");
  const [sort, setSort] = useState("-utilization");
  const [minUtil, setMinUtil] = useState("");
  const [q, setQ] = useState("");
  const [show, setShow] = useState(false);
  const { data, error } = useFetch(() => api<OffsetPage<LinkT>>("/links", { query: { link_type: type, sort, min_utilization: minUtil, q, limit: 200 } }), [type, sort, minUtil, q], 30_000);
  const { data: rules } = useFetch(() => api<Rule[]>("/link-types"), []);
  if (!user) return null;
  const types = rules ?? [];   // GET /link-types: 種別ごとに「A 端・Z 端に置ける装置の種類」
  return (
    <>
      <div className="row between">
        <h1>リンク</h1>
        {can("facility:write") && <button className="secondary" onClick={() => setShow(!show)}>{show ? "閉じる" : "＋ 登録"}</button>}
      </div>
      {show && types.length > 0 && <CreateLink rules={types} onCreated={(id) => (window.location.href = `/links/${id}`)} />}
      <div className="card row">
        <input placeholder="リンク名・ホスト名" onKeyDown={(e) => e.key === "Enter" && setQ(e.currentTarget.value)} style={{ maxWidth: 260 }} />
        <select value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">全種別</option>
          {Object.entries(LINK_TYPE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select value={minUtil} onChange={(e) => setMinUtil(e.target.value)}>
          <option value="">使用率: すべて</option><option value="50">50% 以上</option><option value="80">80% 以上</option>
        </select>
        <select value={sort} onChange={(e) => setSort(e.target.value)}>
          <option value="-utilization">使用率の高い順</option><option value="name">名前順</option>
        </select>
        {data && <span className="muted small">{data.total} 本</span>}
      </div>
      <ErrorMessage error={error} />
      <div className="card">
        {data && data.items.length === 0 ? <Empty>該当するリンクはありません。</Empty> : (
          <table>
            <thead><tr><th>リンク</th><th>状態</th><th>種別</th><th>A 端 → Z 端</th><th className="num">容量</th><th>使用率（最新）</th><th className="num">アラーム</th></tr></thead>
            <tbody>
              {data?.items.map((l) => (
                <tr key={l.id}>
                  <td><Link className="mono small" href={`/links/${l.id}`}>{l.name}</Link></td>
                  <td><StateBadge state={l.oper_state} /></td>
                  <td>{LINK_TYPE[l.link_type] ?? l.link_type}{l.redundancy_group && <span className="tag">冗長 {l.redundancy_group}</span>}</td>
                  <td className="mono small">{l.a_hostname} → {l.z_hostname}</td>
                  <td className="num">{mbps(l.capacity_mbps)}</td>
                  <td><UtilBar value={l.utilization_pct} /></td>
                  <td className="num">{l.active_alarm_count || <span className="muted">0</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
