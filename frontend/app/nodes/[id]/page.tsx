"use client";
/**
 * ノード詳細。
 *
 * 【楽観ロック（ETag / If-Match）の流れ】
 *   ① GET /nodes/1            → 200 ＋ ETag: "v3"（このデータの版）
 *   ② PATCH /nodes/1 に If-Match: "v3" を付けて送る
 *      - 版が同じ → 200 ＋ ETag: "v4"（更新できた）
 *      - 誰かが先に更新していた → 412 Precondition Failed（上書きしない。画面で「最新を読み直す」を促す）
 *      - If-Match を付け忘れた → 428 Precondition Required
 *
 * そのほか: インターフェース・KPI グラフ・上流経路・影響範囲（このノードが止まったら？）
 */
import Link from "next/link";
import { use, useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiWithEtag, ApiError, type Alarm, type CursorPage, type Hop, type Impact, type Interface, type KpiPoint, type NodeDetail } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { ADMIN_STATE, LAYER, NODE_TYPE, dt, hm, mbps } from "@/lib/format";
import { ErrorMessage, Kv, SeverityBadge, StateBadge, useAction, useFetch } from "@/components/ui";
import { LineChart } from "@/components/charts";

function EditNode({ node, etag, onSaved }: { node: NodeDetail; etag: string; onSaved: () => void }) {
  const [f, setF] = useState({ admin_state: node.admin_state, software_version: node.software_version, vendor: node.vendor, model: node.model });
  const act = useAction();
  async function save(e: React.FormEvent) {
    e.preventDefault();
    // 変わった項目だけ送る（PATCH = 部分更新）
    const body = Object.fromEntries(Object.entries(f).filter(([k, v]) => v !== node[k as keyof NodeDetail]));
    if (Object.keys(body).length === 0) return;
    const ok = await act.run(() => apiWithEtag(`/nodes/${node.id}`, { method: "PATCH", body, headers: { "If-Match": etag } }));
    if (ok) onSaved();
  }
  const conflict = act.error instanceof ApiError && act.error.status === 412;
  return (
    <form className="card" onSubmit={save}>
      <h2>編集 <span className="muted small mono">If-Match: {etag}</span></h2>
      <div className="grid-form">
        <label>運用状態<select value={f.admin_state} onChange={(e) => setF({ ...f, admin_state: e.target.value as NodeDetail["admin_state"] })}>
          {Object.entries(ADMIN_STATE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>ソフトウェア版数<input value={f.software_version} onChange={(e) => setF({ ...f, software_version: e.target.value })} /></label>
        <label>ベンダー<input value={f.vendor} onChange={(e) => setF({ ...f, vendor: e.target.value })} /></label>
        <label>型番<input value={f.model} onChange={(e) => setF({ ...f, model: e.target.value })} /></label>
      </div>
      {conflict ? (
        <div className="alert error">
          <strong>他の人が先にこのノードを更新しました（412）。</strong> 上書きを防ぐため保存していません。
          <button type="button" className="link" onClick={onSaved}>最新の内容を読み直す</button>
        </div>
      ) : <ErrorMessage error={act.error} />}
      <button style={{ marginTop: 10 }} disabled={act.busy}>保存</button>
    </form>
  );
}

function Interfaces({ node, canEdit, onChange }: { node: NodeDetail; canEdit: boolean; onChange: () => void }) {
  const [name, setName] = useState("");
  const [speed, setSpeed] = useState("10000");
  const act = useAction();
  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (await act.run(() => api<Interface>(`/nodes/${node.id}/interfaces`, { method: "POST", body: { name, speed_mbps: Number(speed) } }))) {
      setName("");
      onChange();
    }
  };
  const remove = async (i: Interface) => {
    if (!confirm(`${i.name} を削除しますか？`)) return;
    // DELETE は成功すると 204 No Content（本文なし）。リンクが付いていれば 409 INTERFACE_IN_USE
    const ok = await act.run(async () => { await api(`/interfaces/${i.id}`, { method: "DELETE" }); return true; });
    if (ok) onChange();
  };
  return (
    <div className="card">
      <h2>インターフェース（{node.interfaces.length}）</h2>
      <table>
        <thead><tr><th>名前</th><th className="num">速度</th><th>接続先</th><th>リンク</th>{canEdit && <th />}</tr></thead>
        <tbody>
          {node.interfaces.map((i) => (
            <tr key={i.id}>
              <td className="mono">{i.name}</td>
              <td className="num">{mbps(i.speed_mbps)}</td>
              <td className="mono">{i.peer_hostname ?? <span className="muted">空き</span>}</td>
              <td>{i.link_id ? <Link href={`/links/${i.link_id}`} className="small mono">{i.link_name}</Link> : "—"}</td>
              {canEdit && <td><button className="link small" onClick={() => remove(i)}>削除</button></td>}
            </tr>
          ))}
        </tbody>
      </table>
      {canEdit && (
        <form className="row" style={{ marginTop: 8 }} onSubmit={add}>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="xe-0/0/9" required style={{ maxWidth: 160 }} />
          <input value={speed} onChange={(e) => setSpeed(e.target.value)} type="number" min={1} style={{ maxWidth: 120 }} />
          <span className="muted small">Mbps</span>
          <button className="small" disabled={act.busy}>追加</button>
        </form>
      )}
      <ErrorMessage error={act.error} />
    </div>
  );
}

export default function NodePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const user = useRequireAuth();
  const { can } = useAuth();
  const router = useRouter();
  const { data, error, reload } = useFetch(() => apiWithEtag<NodeDetail>(`/nodes/${id}`), [id], 30_000);
  const { data: kpis } = useFetch(() => api<KpiPoint[]>(`/nodes/${id}/kpis`, { query: { bucket: "15m" } }), [id], 60_000);
  const { data: alarms } = useFetch(() => api<CursorPage<Alarm>>("/alarms", { query: { node_id: id, include_masked: true, include_suppressed: true, limit: 20 } }), [id], 30_000);
  const { data: upstream } = useFetch(() => api<Hop[]>(`/nodes/${id}/upstream`), [id]);
  const [impact, setImpact] = useState<Impact | null>(null);
  const act = useAction();

  if (!user) return null;
  if (!data) return <ErrorMessage error={error} />;
  const n = data.data;
  const k = n.latest_kpi;

  return (
    <>
      <p className="small"><Link href="/nodes">← ノード一覧</Link></p>
      <div className="row between">
        <div className="row" style={{ margin: 0 }}>
          <h1 className="mono" style={{ margin: 0 }}>{n.hostname}</h1>
          <StateBadge state={n.oper_state} />
          <span className="tag">{NODE_TYPE[n.node_type]}</span><span className="tag">{LAYER[n.layer]}</span><span className="tag">{n.technology}</span>
        </div>
        {can("facility:write") && (
          <button className="danger small" onClick={async () => {
            if (confirm(`${n.hostname} を削除しますか？`) && (await act.run(async () => { await api(`/nodes/${n.id}`, { method: "DELETE" }); return true; }))) router.push("/nodes");
          }}>削除</button>
        )}
      </div>
      <ErrorMessage error={act.error} />
      <div className="card">
        <Kv items={[
          ["局舎", `${n.area_code} / ${n.site_code}`], ["管理 IP", <span key="ip" className="mono">{n.mgmt_ip}</span>],
          ["ベンダー / 型番", `${n.vendor} ${n.model}`], ["ソフトウェア", n.software_version || "—"],
          ["運用状態", ADMIN_STATE[n.admin_state]], ["シリアル", n.serial_number ?? "—"],
          ["属性", <code key="a">{JSON.stringify(n.attributes)}</code>], ["更新", `${dt(n.updated_at)}（v${n.version}）`],
          ["最新 KPI", k ? `CPU ${k.cpu_pct ?? "—"}% / MEM ${k.mem_pct ?? "—"}% / ${k.temperature_c ?? "—"}℃${k.active_ues !== null ? ` / 端末 ${k.active_ues}` : ""}` : "—"],
        ]} />
      </div>

      <div className="cols">
        <div className="card">
          {kpis && <LineChart title="CPU・メモリ使用率（15 分ごとの平均, %）" labels={kpis.map((p) => hm(p.t))} max={100}
            format={(v) => `${v.toFixed(0)}%`} threshold={{ value: 85, label: "警告 85%" }}
            series={[{ name: "CPU", color: "var(--series-1)", values: kpis.map((p) => p.cpu_pct) },
                     { name: "メモリ", color: "var(--series-2)", values: kpis.map((p) => p.mem_pct) }]} />}
        </div>
        <div className="card">
          {kpis && (kpis.some((p) => p.active_ues !== null)   // 端末数は gNB / eNB / DU だけが報告する
            ? <LineChart title="接続端末数（15 分ごとの最大）" labels={kpis.map((p) => hm(p.t))} format={(v) => v.toFixed(0)}
                series={[{ name: "端末数", color: "var(--series-1)", values: kpis.map((p) => p.active_ues) }]} />
            : <LineChart title="筐体温度（15 分ごとの最大, ℃）" labels={kpis.map((p) => hm(p.t))} format={(v) => `${v.toFixed(0)}℃`}
                threshold={{ value: 65, label: "警告 65℃" }}
                series={[{ name: "温度", color: "var(--series-1)", values: kpis.map((p) => p.temperature_c) }]} />)}
        </div>
      </div>

      <div className="card">
        <h2>このノードのアラーム</h2>
        {alarms?.items.length === 0 ? <p className="muted">発生中のアラームはありません。</p> : (
          <table><tbody>
            {alarms?.items.map((a) => (
              <tr key={a.id} className={a.suppressed_by || a.masked ? "dim" : ""}>
                <td><SeverityBadge severity={a.severity} /></td><td><Link href={`/alarms/${a.id}`}>#{a.id} {a.alarm_type}</Link></td>
                <td>{a.message}</td><td className="small">{a.suppressed_by ? `#${a.suppressed_by} の派生` : ""}{a.masked ? " マスク中" : ""}</td>
              </tr>
            ))}
          </tbody></table>
        )}
      </div>

      <div className="cols">
        <div className="card">
          <h2>上流経路（コアまで）</h2>
          <p className="small muted">物理リンクを上流方向にたどった結果（再帰 CTE）。冗長構成なら同じ深さに複数並ぶ。</p>
          <table><tbody>
            {upstream?.map((h, i) => (
              <tr key={i}>
                <td className="num muted">{h.depth}</td>
                <td><Link className="mono" href={`/nodes/${h.node_id}`}>{h.hostname}</Link></td>
                <td>{NODE_TYPE[h.node_type]}</td><td><StateBadge state={h.oper_state} /></td>
                <td className="small mono muted">{h.via_link_name}</td>
              </tr>
            ))}
          </tbody></table>
        </div>
        <div className="card">
          <h2>影響範囲シミュレーション</h2>
          <p className="small muted">「このノードが止まったら、どこが圏外になるか」を計算します（実際には何も止めません）。別経路がある装置は影響を受けません。</p>
          <button className="secondary" onClick={() => act.run(async () => setImpact(await api<Impact>(`/nodes/${n.id}/impact`)))}>計算する</button>
          {impact && (
            <div style={{ marginTop: 10 }}>
              <p>
                圏外になる装置 <strong>{impact.impacted_nodes.length}</strong> 台（冗長経路で守られる {impact.protected_nodes} 台）／
                影響を受ける端末 約 <strong>{impact.estimated_ues.toLocaleString()}</strong> 台
              </p>
              <p className="small">{Object.entries(impact.impacted_by_type).map(([t, c]) => `${NODE_TYPE[t]} ${c}`).join("、") || "影響なし"}</p>
              <table><tbody>
                {impact.impacted_nodes.map((h) => (
                  <tr key={h.node_id}><td className="num muted">{h.depth}</td><td><Link className="mono" href={`/nodes/${h.node_id}`}>{h.hostname}</Link></td><td>{NODE_TYPE[h.node_type]}</td></tr>
                ))}
              </tbody></table>
            </div>
          )}
        </div>
      </div>

      <Interfaces node={n} canEdit={can("facility:write")} onChange={reload} />
      {can("facility:write") && data.etag && <EditNode key={data.etag} node={n} etag={data.etag} onSaved={reload} />}
    </>
  );
}
