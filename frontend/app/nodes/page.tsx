"use client";
/**
 * ノード一覧と登録。
 * - 一覧: GET /nodes?layer=ran&q=...&limit=50&offset=0 → 本文 {items,total} ＋ ヘッダー X-Total-Count
 *   q には「ホスト名の一部」か「IP / CIDR（10.0.0.0/24）」を入れられる（DB の inet 型で範囲検索）
 * - 登録: POST /nodes → 201 Created ＋ Location: /api/v1/nodes/{id}（作ったものの場所）
 *   重複は 409（HOSTNAME_ALREADY_EXISTS / MGMT_IP_ALREADY_EXISTS）、形式の誤りは 422（項目ごとの理由つき）
 */
import Link from "next/link";
import { useState } from "react";
import { api, apiWithEtag, type Node, type OffsetPage, type Site } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { ADMIN_STATE, LAYER, NODE_TYPE } from "@/lib/format";
import { Empty, ErrorMessage, StateBadge, useAction, useFetch } from "@/components/ui";

const PAGE = 50;

function CreateNode({ onCreated }: { onCreated: (id: number) => void }) {
  const { data: sites } = useFetch(() => api<OffsetPage<Site>>("/sites", { query: { limit: 500 } }), []);
  const [f, setF] = useState({ site_id: "", hostname: "", node_type: "gnb", technology: "5G", vendor: "", model: "", mgmt_ip: "", interfaces: "xe-0/0/0:10000" });
  const act = useAction();
  const upd = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const r = await act.run(() => apiWithEtag<Node>("/nodes", {
      method: "POST",
      body: {
        ...f, site_id: Number(f.site_id),
        // "名前:速度" をカンマ区切りで入力 → [{name, speed_mbps}] に変換
        interfaces: f.interfaces.split(",").map((s) => s.trim()).filter(Boolean).map((s) => {
          const [name, speed] = s.split(":");
          return { name, speed_mbps: Number(speed || 10000) };
        }),
      },
    }));
    if (r) onCreated(r.data.id);
  }
  return (
    <form className="card" onSubmit={submit}>
      <h2>ノードを登録</h2>
      <div className="grid-form">
        <label>局舎<select value={f.site_id} onChange={upd("site_id")} required>
          <option value="">選択…</option>
          {sites?.items.map((s) => <option key={s.id} value={s.id}>{s.code} {s.name}</option>)}
        </select></label>
        <label>ホスト名<input value={f.hostname} onChange={upd("hostname")} placeholder="TKY-GNB0101" required /></label>
        <label>種別<select value={f.node_type} onChange={upd("node_type")}>
          {Object.entries(NODE_TYPE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select></label>
        <label>方式<select value={f.technology} onChange={upd("technology")}>{["5G", "LTE", "5G/LTE", "common"].map((t) => <option key={t}>{t}</option>)}</select></label>
        <label>ベンダー<input value={f.vendor} onChange={upd("vendor")} required /></label>
        <label>型番<input value={f.model} onChange={upd("model")} required /></label>
        <label>管理 IP<input value={f.mgmt_ip} onChange={upd("mgmt_ip")} placeholder="10.99.0.1" required /></label>
        <label>インターフェース（名前:Mbps, …）<input value={f.interfaces} onChange={upd("interfaces")} /></label>
      </div>
      <ErrorMessage error={act.error} />
      <button style={{ marginTop: 10 }} disabled={act.busy}>登録</button>
    </form>
  );
}

export default function NodesPage() {
  const user = useRequireAuth();
  const { can } = useAuth();
  const [q, setQ] = useState("");
  const [layer, setLayer] = useState("");
  const [oper, setOper] = useState("");
  const [offset, setOffset] = useState(0);
  const [showCreate, setShowCreate] = useState(false);
  const { data, error } = useFetch(
    () => api<OffsetPage<Node>>("/nodes", { query: { q, layer, oper_state: oper, limit: PAGE, offset } }),
    [q, layer, oper, offset], 30_000);
  if (!user) return null;

  return (
    <>
      <div className="row between">
        <h1>ノード</h1>
        {can("facility:write") && <button className="secondary" onClick={() => setShowCreate(!showCreate)}>{showCreate ? "閉じる" : "＋ 登録"}</button>}
      </div>
      {showCreate && <CreateNode onCreated={(id) => (window.location.href = `/nodes/${id}`)} />}
      <div className="card row">
        <input placeholder="ホスト名 または IP / CIDR（例: 10.0.0.0/24）" onKeyDown={(e) => { if (e.key === "Enter") { setOffset(0); setQ(e.currentTarget.value); } }} style={{ maxWidth: 340 }} />
        <select value={layer} onChange={(e) => { setOffset(0); setLayer(e.target.value); }}>
          <option value="">全レイヤー</option>
          {Object.entries(LAYER).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select value={oper} onChange={(e) => { setOffset(0); setOper(e.target.value); }}>
          <option value="">全状態</option>
          <option value="up">正常</option><option value="degraded">劣化</option><option value="down">停止</option><option value="unreachable">圏外</option>
        </select>
        {data && <span className="muted small">{data.total} 台中 {data.total === 0 ? 0 : offset + 1}–{Math.min(offset + PAGE, data.total)}</span>}
      </div>
      <ErrorMessage error={error} />
      <div className="card">
        {data && data.items.length === 0 ? <Empty>該当するノードはありません。</Empty> : (
          <table>
            <thead><tr><th>ホスト名</th><th>状態</th><th>種別</th><th>レイヤー</th><th>方式</th><th>局舎</th><th>管理 IP</th><th>運用</th><th className="num">アラーム</th></tr></thead>
            <tbody>
              {data?.items.map((n) => (
                <tr key={n.id}>
                  <td><Link className="mono" href={`/nodes/${n.id}`}>{n.hostname}</Link></td>
                  <td><StateBadge state={n.oper_state} /></td>
                  <td>{NODE_TYPE[n.node_type]}</td>
                  <td>{LAYER[n.layer]}</td>
                  <td>{n.technology}</td>
                  <td>{n.site_code}</td>
                  <td className="mono">{n.mgmt_ip}</td>
                  <td>{ADMIN_STATE[n.admin_state]}</td>
                  <td className="num">{n.active_alarm_count || <span className="muted">0</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data && data.total > PAGE && (
          <div className="row" style={{ justifyContent: "center", marginTop: 10 }}>
            <button className="secondary small" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>← 前へ</button>
            <button className="secondary small" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>次へ →</button>
          </div>
        )}
      </div>
    </>
  );
}
