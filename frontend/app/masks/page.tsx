"use client";
/**
 * 障害マスク（計画工事などで「出ると分かっているアラーム」を一時的に隠す）。
 *
 * ① 範囲（エリア / 局舎 / ノード / リンク）・期間・対象の種別と重要度を入力
 * ② 「プレビュー」 POST /masks/preview
 *    サーバーは実際にマスクを作り、影響を数え、最後に ROLLBACK（取り消し）する＝何も残らない「お試し実行」
 * ③ 「登録」 POST /masks → 201 Created
 * マスクは時間が来れば自動で効かなくなる（毎回「今」と期間を比べているので、終了処理のバッチは不要）。
 */
import { useState } from "react";
import { api, type Alarm, type AlarmType, type Area, type Mask, type MaskPreview, type Node, type OffsetPage, type Site } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { MASK_STATUS, SEVERITIES, SEVERITY, dt, fromLocalInput, toLocalInput } from "@/lib/format";
import { Empty, ErrorMessage, SeverityBadge, useAction, useFetch } from "@/components/ui";

type Scope = "area" | "site" | "node" | "link";

function MaskForm({ onCreated }: { onCreated: () => void }) {
  const now = new Date();
  const [f, setF] = useState({
    name: "", scope_type: "site" as Scope, scope_id: "", reason: "", ticket_no: "",
    starts_at: toLocalInput(now), ends_at: toLocalInput(new Date(now.getTime() + 2 * 3600_000)),
  });
  const [types, setTypes] = useState<string[]>([]);
  const [sevs, setSevs] = useState<string[]>([]);
  const [preview, setPreview] = useState<MaskPreview | null>(null);
  const act = useAction();
  const { data: areas } = useFetch(() => api<Area[]>("/areas"), []);
  const { data: sites } = useFetch(() => api<OffsetPage<Site>>("/sites", { query: { limit: 500 } }), []);
  const { data: nodes } = useFetch(() => api<OffsetPage<Node>>("/nodes", { query: { limit: 500 } }), []);
  const { data: alarmTypes } = useFetch(() => api<AlarmType[]>("/alarm-types"), []);

  const body = () => ({
    name: f.name, scope_type: f.scope_type, scope_id: Number(f.scope_id), reason: f.reason, ticket_no: f.ticket_no || null,
    starts_at: fromLocalInput(f.starts_at), ends_at: fromLocalInput(f.ends_at),   // タイムゾーン付きの ISO 8601 で送る
    alarm_types: types.length ? types : null, severities: sevs.length ? sevs : null,
  });
  const toggle = (list: string[], set: (v: string[]) => void, v: string) => set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const upd = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => { setPreview(null); setF({ ...f, [k]: e.target.value }); };

  const options: Record<Scope, { id: number; label: string }[]> = {
    area: areas?.map((a) => ({ id: a.id, label: `${a.code} ${a.name}` })) ?? [],
    site: sites?.items.map((s) => ({ id: s.id, label: `${s.code} ${s.name}` })) ?? [],
    node: nodes?.items.map((n) => ({ id: n.id, label: n.hostname })) ?? [],
    link: [],
  };

  return (
    <div className="card">
      <h2>マスクを作成</h2>
      <div className="grid-form">
        <label>名前<input value={f.name} onChange={upd("name")} placeholder="TKY-BS0003 アンテナ交換" /></label>
        <label>範囲<select value={f.scope_type} onChange={(e) => { setPreview(null); setF({ ...f, scope_type: e.target.value as Scope, scope_id: "" }); }}>
          <option value="area">エリア</option><option value="site">局舎</option><option value="node">ノード</option><option value="link">リンク（ID）</option>
        </select></label>
        <label>対象{f.scope_type === "link"
          ? <input type="number" value={f.scope_id} onChange={upd("scope_id")} placeholder="リンク ID" />
          : <select value={f.scope_id} onChange={upd("scope_id")}><option value="">選択…</option>{options[f.scope_type].map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select>}
        </label>
        <label>開始<input type="datetime-local" value={f.starts_at} onChange={upd("starts_at")} /></label>
        <label>終了（最長 14 日）<input type="datetime-local" value={f.ends_at} onChange={upd("ends_at")} /></label>
        <label>理由<input value={f.reason} onChange={upd("reason")} placeholder="計画工事" /></label>
        <label>工事番号<input value={f.ticket_no} onChange={upd("ticket_no")} placeholder="CHG-0001" /></label>
      </div>
      <p className="small muted" style={{ marginBottom: 4 }}>対象のアラーム種別（未選択＝すべて）</p>
      <div className="row">
        {alarmTypes?.map((t) => (
          <label key={t.code} className="check small"><input type="checkbox" checked={types.includes(t.code)} onChange={() => { setPreview(null); toggle(types, setTypes, t.code); }} />{t.code}</label>
        ))}
      </div>
      <p className="small muted" style={{ marginBottom: 4 }}>対象の重要度（未選択＝すべて）</p>
      <div className="row">
        {SEVERITIES.map((s) => (
          <label key={s} className="check small"><input type="checkbox" checked={sevs.includes(s)} onChange={() => { setPreview(null); toggle(sevs, setSevs, s); }} />{SEVERITY[s].icon} {SEVERITY[s].label}</label>
        ))}
      </div>
      <ErrorMessage error={act.error} />
      {preview && (
        <div className="alert info">
          ノード <strong>{preview.affected_nodes}</strong> 台・リンク <strong>{preview.affected_links}</strong> 本が範囲に入ります。
          今発生中のアラームのうち <strong>{preview.active_alarms_to_mask}</strong> 件が隠れます。
          {preview.sample_alarms.length > 0 && (
            <ul>{(preview.sample_alarms as Alarm[]).map((a) => <li key={a.id}><SeverityBadge severity={a.severity} /> {a.source_name} {a.alarm_type}</li>)}</ul>
          )}
        </div>
      )}
      <div className="row" style={{ marginTop: 10 }}>
        <button className="secondary" disabled={act.busy || !f.scope_id} onClick={() => act.run(async () => setPreview(await api<MaskPreview>("/masks/preview", { method: "POST", body: body() })))}>プレビュー（登録しない）</button>
        <button disabled={act.busy || !preview} onClick={async () => { if (await act.run(() => api<Mask>("/masks", { method: "POST", body: body() }))) { setPreview(null); onCreated(); } }}>登録</button>
        {!preview && <span className="small muted">影響を確認してから登録します</span>}
      </div>
    </div>
  );
}

export default function MasksPage() {
  const user = useRequireAuth();
  const { can } = useAuth();
  const [status, setStatus] = useState("current");
  const [show, setShow] = useState(false);
  const { data, error, reload } = useFetch(() => api<Mask[]>("/masks", { query: { status } }), [status], 30_000);
  const act = useAction();
  if (!user) return null;

  const extend = (m: Mask) => act.run(async () => {
    await api(`/masks/${m.id}`, { method: "PATCH", body: { ends_at: new Date(new Date(m.ends_at).getTime() + 3600_000).toISOString() } });
    await reload();
  });

  return (
    <>
      <div className="row between">
        <h1>障害マスク</h1>
        {can("mask:write") && <button className="secondary" onClick={() => setShow(!show)}>{show ? "閉じる" : "＋ 作成"}</button>}
      </div>
      {show && <MaskForm onCreated={() => { setShow(false); setStatus("current"); reload(); }} />}
      <div className="row">
        {[["current", "有効・予定"], ["active", "有効"], ["scheduled", "予定"], ["ended", "終了"], ["cancelled", "取消"], ["all", "すべて"]].map(([k, v]) => (
          <button key={k} className={`chip ${status === k ? "active" : ""}`} onClick={() => setStatus(k)}>{v}</button>
        ))}
      </div>
      <ErrorMessage error={error ?? act.error} />
      <div className="card">
        {data && data.length === 0 ? <Empty>該当するマスクはありません。</Empty> : (
          <table>
            <thead><tr><th>状態</th><th>名前</th><th>範囲</th><th>条件</th><th>期間</th><th className="num">隠れている</th><th>作成者</th><th /></tr></thead>
            <tbody>
              {data?.map((m) => (
                <tr key={m.id} className={m.status === "ended" || m.status === "cancelled" ? "dim" : ""}>
                  <td><span className={`badge ${m.status === "active" ? "st-degraded" : "st-unreachable"}`}>{MASK_STATUS[m.status]}</span></td>
                  <td>{m.name}<div className="small muted">{m.reason}{m.ticket_no && ` / ${m.ticket_no}`}</div></td>
                  <td>{m.scope_type}: <span className="mono">{m.scope_name}</span></td>
                  <td className="small">{m.alarm_types?.join(", ") ?? "全種別"}<br />{m.severities?.map((s) => SEVERITY[s].label).join(", ") ?? "全重要度"}</td>
                  <td className="small">{dt(m.starts_at)}<br />〜 {dt(m.ends_at)}</td>
                  <td className="num">{m.masked_alarm_count}</td>
                  <td className="small">{m.created_by_name ?? "—"}</td>
                  <td>
                    {can("mask:write") && (m.status === "active" || m.status === "scheduled") && (
                      <span className="row" style={{ margin: 0 }}>
                        <button className="secondary small" onClick={() => extend(m)}>1 時間延長</button>
                        <button className="danger small" onClick={() => confirm("マスクを取り消しますか？隠れていたアラームが一覧に出ます。") && act.run(async () => { await api(`/masks/${m.id}/cancel`, { method: "POST" }); await reload(); })}>取消</button>
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
