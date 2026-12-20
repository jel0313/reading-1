"use client";
/**
 * 管理画面: 利用者・API キー・しきい値・監査ログ。
 * - API キーは作成時の 1 回だけ平文を表示する（DB にはハッシュしか残らないので、二度と表示できない）
 * - しきい値の変更は次の観測データから効く（PUT /thresholds/{metric}: 「その資源を丸ごと置き換える」ので PUT）
 * - 監査ログ: 誰が・いつ・何を変えたか。カーソル方式のページング
 */
import { useState } from "react";
import { api, type ApiKey, type AuditLog, type CursorPage, type Role, type Threshold, type UserRow } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { dt } from "@/lib/format";
import { ErrorMessage, useAction, useFetch } from "@/components/ui";

const ROLES: Role[] = ["viewer", "operator", "engineer", "admin"];
const SCOPES = ["read", "telemetry:ingest", "alarm:ingest"];
const METRIC: Record<string, string> = {
  link_utilization_pct: "リンク使用率 (%)", link_error_rate_ppm: "リンクエラー率 (ppm)", node_cpu_pct: "CPU 使用率 (%)",
  node_mem_pct: "メモリ使用率 (%)", node_temperature_c: "筐体温度 (℃)", node_prb_util_pct: "PRB 使用率 (%)",
};

function Users() {
  const { data, reload } = useFetch(() => api<UserRow[]>("/admin/users"), []);
  const [f, setF] = useState({ email: "", display_name: "", role: "viewer", password: "" });
  const act = useAction();
  return (
    <div className="card">
      <h2>利用者</h2>
      <table>
        <thead><tr><th>メール</th><th>名前</th><th>ロール</th><th>状態</th><th /></tr></thead>
        <tbody>
          {data?.map((u) => (
            <tr key={u.id} className={u.is_active ? "" : "dim"}>
              <td>{u.email}</td><td>{u.display_name}</td>
              <td><select value={u.role} onChange={(e) => act.run(async () => { await api(`/admin/users/${u.id}`, { method: "PATCH", body: { role: e.target.value } }); await reload(); })}>
                {ROLES.map((r) => <option key={r}>{r}</option>)}
              </select></td>
              <td>{u.is_active ? "有効" : "無効"}</td>
              <td><button className="link small" onClick={() => act.run(async () => { await api(`/admin/users/${u.id}`, { method: "PATCH", body: { is_active: !u.is_active } }); await reload(); })}>{u.is_active ? "無効にする" : "有効にする"}</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <form className="grid-form" style={{ marginTop: 10 }} onSubmit={async (e) => { e.preventDefault(); if (await act.run(() => api("/admin/users", { method: "POST", body: f }))) { setF({ ...f, email: "", display_name: "", password: "" }); reload(); } }}>
        <label>メール<input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} required /></label>
        <label>名前<input value={f.display_name} onChange={(e) => setF({ ...f, display_name: e.target.value })} required /></label>
        <label>ロール<select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></label>
        <label>初期パスワード<input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} autoComplete="new-password" required /></label>
        <button disabled={act.busy}>追加</button>
      </form>
      <ErrorMessage error={act.error} />
    </div>
  );
}

function ApiKeys() {
  const { data, reload } = useFetch(() => api<ApiKey[]>("/admin/api-keys"), []);
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["telemetry:ingest"]);
  const [created, setCreated] = useState<string | null>(null);
  const act = useAction();
  return (
    <div className="card">
      <h2>API キー（収集装置・EMS 用）</h2>
      {created && (
        <div className="alert info">
          このキーは今だけ表示されます。安全な場所に保存してください。
          <code className="secret">{created}</code>
          <button className="small secondary" onClick={() => setCreated(null)}>保存したので閉じる</button>
        </div>
      )}
      <table>
        <thead><tr><th>名前</th><th>接頭辞</th><th>権限</th><th>最終使用</th><th /></tr></thead>
        <tbody>
          {data?.map((k) => (
            <tr key={k.id} className={k.revoked_at ? "dim" : ""}>
              <td>{k.name}</td><td className="mono">nk_{k.prefix}_…</td><td className="small">{k.scopes.join(", ")}</td><td className="small">{dt(k.last_used_at)}</td>
              <td>{k.revoked_at ? <span className="small muted">失効済み</span> : <button className="link small" onClick={() => confirm("失効させますか？このキーを使っている装置は 401 になります。") && act.run(async () => { await api(`/admin/api-keys/${k.id}`, { method: "DELETE" }); await reload(); })}>失効</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <form className="row" style={{ marginTop: 10 }} onSubmit={async (e) => {
        e.preventDefault();
        const r = await act.run(() => api<ApiKey & { key: string }>("/admin/api-keys", { method: "POST", body: { name, scopes } }));
        if (r) { setCreated(r.key); setName(""); reload(); }
      }}>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="SNMP 収集装置 #2" required style={{ maxWidth: 220 }} />
        {SCOPES.map((s) => <label key={s} className="check small"><input type="checkbox" checked={scopes.includes(s)} onChange={() => setScopes(scopes.includes(s) ? scopes.filter((x) => x !== s) : [...scopes, s])} />{s}</label>)}
        <button className="small" disabled={act.busy}>発行</button>
      </form>
      <ErrorMessage error={act.error} />
    </div>
  );
}

function Thresholds() {
  const { data, reload } = useFetch(() => api<Threshold[]>("/thresholds"), []);
  const [edit, setEdit] = useState<Record<string, { warning: string; critical: string }>>({});
  const act = useAction();
  return (
    <div className="card">
      <h2>しきい値</h2>
      <p className="small muted">警告値以上で「重要」、重大値以上で「重大」のアラームを自動発報。警告値の 90% を下回ると自動復旧（値が境目を行き来しても発報と復旧を繰り返さない）。</p>
      <table>
        <thead><tr><th>項目</th><th>アラーム種別</th><th className="num">警告</th><th className="num">重大</th><th>更新</th><th /></tr></thead>
        <tbody>
          {data?.map((t) => {
            const e = edit[t.metric] ?? { warning: String(t.warning), critical: String(t.critical) };
            return (
              <tr key={t.metric}>
                <td>{METRIC[t.metric] ?? t.metric}</td><td className="mono small">{t.alarm_type}</td>
                <td className="num"><input type="number" value={e.warning} onChange={(x) => setEdit({ ...edit, [t.metric]: { ...e, warning: x.target.value } })} style={{ width: 90 }} /></td>
                <td className="num"><input type="number" value={e.critical} onChange={(x) => setEdit({ ...edit, [t.metric]: { ...e, critical: x.target.value } })} style={{ width: 90 }} /></td>
                <td className="small">{dt(t.updated_at)}</td>
                <td><button className="small secondary" disabled={!edit[t.metric] || act.busy} onClick={async () => {
                  if (await act.run(() => api(`/thresholds/${t.metric}`, { method: "PUT", body: { warning: Number(e.warning), critical: Number(e.critical) } }))) {
                    const { [t.metric]: _, ...rest } = edit;
                    setEdit(rest);
                    reload();
                  }
                }}>保存</button></td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <ErrorMessage error={act.error} />
    </div>
  );
}

function Audit() {
  const [pages, setPages] = useState<AuditLog[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const { data } = useFetch(() => api<CursorPage<AuditLog>>("/admin/audit-logs", { query: { limit: 30 } }), []);
  const act = useAction();
  const items = [...(data?.items ?? []), ...pages];
  const next = pages.length ? cursor : data?.next_cursor ?? null;
  return (
    <div className="card">
      <h2>監査ログ</h2>
      <table>
        <thead><tr><th>日時</th><th>操作者</th><th>操作</th><th>対象</th><th>詳細</th><th>IP / request_id</th></tr></thead>
        <tbody>
          {items.map((l) => (
            <tr key={l.id}>
              <td className="small">{dt(l.created_at)}</td><td className="small">{l.actor_name ?? l.actor_type}</td>
              <td className="mono small">{l.action}</td><td className="small">{l.target_type}{l.target_id && ` #${l.target_id}`}</td>
              <td><code>{JSON.stringify(l.detail)}</code></td><td className="small muted mono">{l.ip_address}<br />{l.request_id?.slice(0, 12)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {next && <button className="secondary small" style={{ marginTop: 8 }} onClick={async () => {
        const r = await act.run(() => api<CursorPage<AuditLog>>("/admin/audit-logs", { query: { limit: 30, cursor: next } }));
        if (r) { setPages([...pages, ...r.items]); setCursor(r.next_cursor); }
      }}>もっと見る</button>}
    </div>
  );
}

export default function AdminPage() {
  const user = useRequireAuth();
  const { can } = useAuth();
  if (!user) return null;
  if (!can("user:manage") && !can("threshold:write")) return <p className="muted">この画面を見る権限がありません。</p>;
  return (
    <>
      <h1>管理</h1>
      {can("threshold:write") && <Thresholds />}
      {can("user:manage") && <><Users /><ApiKeys /><Audit /></>}
    </>
  );
}
