"use client";
/**
 * アラーム詳細。履歴（いつ・誰が・何をしたか）と、根本原因／派生アラームの関係を表示する。
 * 操作: 確認（ack）・確認取消・手動復旧（clear）・コメント。
 * それぞれ 1 回の POST で、レスポンスに更新後のアラームが返る → 画面を取り直す。
 */
import Link from "next/link";
import { use, useState } from "react";
import { api, ApiError, type Alarm, type AlarmDetail } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { EVENT, ago, dt } from "@/lib/format";
import { ErrorMessage, Kv, SeverityBadge, useAction, useFetch } from "@/components/ui";

function AlarmRow({ a }: { a: Alarm }) {
  return (
    <tr>
      <td><SeverityBadge severity={a.severity} /></td>
      <td><Link href={`/alarms/${a.id}`}>#{a.id} {a.alarm_type}</Link></td>
      <td className="mono">{a.source_name}</td>
      <td>{ago(a.last_seen_at)}</td>
    </tr>
  );
}

export default function AlarmDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const user = useRequireAuth();
  const { can } = useAuth();
  const { data: a, error, reload } = useFetch(() => api<AlarmDetail>(`/alarms/${id}`), [id], 15_000);
  const [note, setNote] = useState("");
  const act = useAction();

  if (!user) return null;
  if (error instanceof ApiError && error.status === 404) return <ErrorMessage error={error} />;
  if (!a) return <ErrorMessage error={error} />;

  const post = (path: string, body?: unknown) => act.run(async () => { await api(path, { method: "POST", body }); setNote(""); await reload(); });

  return (
    <>
      <p className="small"><Link href="/alarms">← アラーム一覧</Link></p>
      <div className="row">
        <h1 style={{ margin: 0 }}>#{a.id} {a.alarm_type}</h1>
        <SeverityBadge severity={a.severity} />
        {a.state === "cleared" ? <span className="badge st-up">✓ 復旧済み</span> : <span className="badge st-down">✕ 発生中</span>}
        {a.masked && <span className="tag">マスク中（#{a.active_mask_id}）</span>}
      </div>
      <ErrorMessage error={act.error} />
      <div className="wide-narrow">
        <div>
          <div className="card">
            <Kv items={[
              ["設備", <Link key="s" className="mono" href={a.node_id ? `/nodes/${a.node_id}` : `/links/${a.link_id}`}>{a.source_name}</Link>],
              ["エリア / 局舎", `${a.area_code} / ${a.site_code}`],
              ["種別の説明", a.type_description],
              ["メッセージ", a.message || "—"],
              ["検知元", { ems: "EMS（装置からの通知）", threshold: "しきい値判定", manual: "手動登録" }[a.origin] ?? a.origin],
              ["初回検知", dt(a.first_seen_at)],
              ["最終検知", `${dt(a.last_seen_at)}（${a.occurrence_count} 回）`],
              ["確認", a.acknowledged_at ? `${a.acknowledged_by_name}（${dt(a.acknowledged_at)}）` : "未確認"],
              ["復旧", dt(a.cleared_at)],
            ]} />
          </div>
          {a.root_cause && (
            <div className="card">
              <h2>根本原因</h2>
              <p className="small muted">このアラームは上流の障害による「派生」と判定され、一覧から抑止されています。根本原因が復旧すると自動で抑止が外れます。</p>
              <table><tbody><AlarmRow a={a.root_cause} /></tbody></table>
            </div>
          )}
          {a.children.length > 0 && (
            <div className="card">
              <h2>このアラームが原因の派生アラーム（{a.children.length} 件）</h2>
              <table><tbody>{a.children.map((c) => <AlarmRow key={c.id} a={c} />)}</tbody></table>
            </div>
          )}
        </div>
        <div>
          {can("alarm:operate") && a.state === "active" && (
            <div className="card stack">
              <h2>操作</h2>
              <div className="row">
                {a.acknowledged_at
                  ? <button className="secondary" disabled={act.busy} onClick={() => post(`/alarms/${a.id}/unack`)}>確認を取り消す</button>
                  : <button disabled={act.busy} onClick={() => post(`/alarms/${a.id}/ack`)}>確認する（ack）</button>}
                <button className="danger" disabled={act.busy} onClick={() => confirm("手動で復旧扱いにしますか？") && post(`/alarms/${a.id}/clear`, { note })}>手動で復旧</button>
              </div>
            </div>
          )}
          <div className="card">
            <h2>履歴</h2>
            <ul className="timeline">
              {a.events.map((e, i) => (
                <li key={i}>
                  <strong>{EVENT[e.event] ?? e.event}</strong> <span className="muted small">{dt(e.created_at)} {e.actor_name ?? "システム"}</span>
                  {e.note && <div className="small">{e.note}</div>}
                </li>
              ))}
            </ul>
            {can("alarm:operate") && (
              <form className="row" style={{ marginTop: 10 }} onSubmit={(e) => { e.preventDefault(); post(`/alarms/${a.id}/comments`, { note }); }}>
                <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="対応メモ（例: 現地作業員を手配済み）" maxLength={1000} />
                <button className="small" disabled={!note || act.busy}>コメント</button>
              </form>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
