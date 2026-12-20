"use client";
/**
 * アラーム一覧。
 * - 絞り込み条件は URL のクエリ（?min_severity=major&unacked_only=true）に持つ → 再読み込み・共有しても同じ画面になる
 * - カーソル方式のページング: 「もっと見る」で next_cursor を付けて次の 50 件を取る（途中で件数が増えてもずれない）
 * - 複数選択して一括確認: POST /alarms/ack {ids: [...]}（1 リクエストでまとめて処理）
 * - 15 秒ごとに 1 ページ目を取り直す
 */
import Link from "next/link";
import { Suspense, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { api, download, type Alarm, type CursorPage } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { SEVERITIES, SEVERITY, ago, dt } from "@/lib/format";
import { Empty, ErrorMessage, SeverityBadge, Updated, useAction, useFetch } from "@/components/ui";

function AlarmsInner() {
  const user = useRequireAuth();
  const { can } = useAuth();
  const router = useRouter();
  const path = usePathname();
  const sp = useSearchParams();
  const f = {
    state: sp.get("state") ?? "active",
    min_severity: sp.get("min_severity") ?? "",
    q: sp.get("q") ?? "",
    unacked_only: sp.get("unacked_only") === "true",
    include_masked: sp.get("include_masked") === "true",
    include_suppressed: sp.get("include_suppressed") === "true",
    sort: sp.get("sort") ?? "severity",
  };
  const query = { ...f, limit: 50 };
  const set = (k: string, v: string | boolean) => {
    const p = new URLSearchParams(sp.toString());
    if (v === "" || v === false) p.delete(k);
    else p.set(k, String(v));
    router.replace(`${path}?${p}`);
  };
  const [more, setMore] = useState<{ items: Alarm[]; cursor: string | null } | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const act = useAction();
  const key = sp.toString();
  const { data, error, reload, updatedAt } = useFetch(async () => {
    setMore(null);
    return api<CursorPage<Alarm>>("/alarms", { query });
  }, [key], 15_000);

  if (!user) return null;
  const items = [...(data?.items ?? []), ...(more?.items ?? [])];
  const nextCursor = more ? more.cursor : data?.next_cursor ?? null;
  const toggle = (id: number) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  async function loadMore() {
    const r = await act.run(() => api<CursorPage<Alarm>>("/alarms", { query: { ...query, cursor: nextCursor } }));
    if (r) setMore({ items: [...(more?.items ?? []), ...r.items], cursor: r.next_cursor });
  }
  async function ackSelected() {
    const ok = await act.run(() => api<{ acknowledged: number }>("/alarms/ack", { method: "POST", body: { ids: [...selected] } }));
    if (ok) { setSelected(new Set()); reload(); }
  }

  return (
    <>
      <div className="row between">
        <h1>アラーム</h1>
        <Updated at={updatedAt} onReload={reload} />
      </div>
      <div className="card">
        <div className="row">
          {(["active", "cleared"] as const).map((s) => (
            <button key={s} className={`chip ${f.state === s ? "active" : ""}`} onClick={() => set("state", s)}>{s === "active" ? "発生中" : "復旧済み"}</button>
          ))}
          <span className="muted small">|</span>
          <button className={`chip ${!f.min_severity ? "active" : ""}`} onClick={() => set("min_severity", "")}>すべて</button>
          {SEVERITIES.map((s) => (
            <button key={s} className={`chip ${f.min_severity === s ? "active" : ""}`} onClick={() => set("min_severity", s)}>{SEVERITY[s].icon} {SEVERITY[s].label}以上</button>
          ))}
        </div>
        <div className="row">
          <input placeholder="設備名・メッセージで検索（例: TKY-GNB）" defaultValue={f.q} onKeyDown={(e) => e.key === "Enter" && set("q", e.currentTarget.value)} style={{ maxWidth: 320 }} />
          <label className="check"><input type="checkbox" checked={f.unacked_only} onChange={(e) => set("unacked_only", e.target.checked)} />未確認のみ</label>
          <label className="check"><input type="checkbox" checked={f.include_masked} onChange={(e) => set("include_masked", e.target.checked)} />マスク中も表示</label>
          <label className="check"><input type="checkbox" checked={f.include_suppressed} onChange={(e) => set("include_suppressed", e.target.checked)} />派生（抑止中）も表示</label>
          <select value={f.sort} onChange={(e) => set("sort", e.target.value)}>
            <option value="severity">重要度順</option>
            <option value="-last_seen">新しい順</option>
          </select>
          <button className="secondary small" onClick={() => act.run(() => download("/alarms/export.csv", { ...f, limit: undefined }, "alarms.csv"))}>CSV 出力</button>
          {can("alarm:operate") && (
            <button className="small" disabled={selected.size === 0 || act.busy} onClick={ackSelected}>選択した {selected.size} 件を確認</button>
          )}
        </div>
      </div>
      <ErrorMessage error={error ?? act.error} />
      <div className="card">
        {data && items.length === 0 ? <Empty>条件に合うアラームはありません。</Empty> : (
          <table>
            <thead>
              <tr>
                {can("alarm:operate") && <th />}
                <th>重要度</th><th>設備</th><th>種別</th><th>メッセージ</th><th>発生</th><th>最終検知</th><th className="num">回数</th><th>確認</th><th>状態</th>
              </tr>
            </thead>
            <tbody>
              {items.map((a) => (
                <tr key={a.id} className={a.suppressed_by || a.masked ? "dim" : ""}>
                  {can("alarm:operate") && (
                    <td><input type="checkbox" aria-label={`アラーム ${a.id} を選択`} checked={selected.has(a.id)} disabled={!!a.acknowledged_at || a.state !== "active"} onChange={() => toggle(a.id)} /></td>
                  )}
                  <td><SeverityBadge severity={a.severity} /></td>
                  <td>
                    <Link href={a.node_id ? `/nodes/${a.node_id}` : `/links/${a.link_id}`} className="mono">{a.source_name}</Link>
                    <div className="small muted">{a.area_code} / {a.site_code}</div>
                  </td>
                  <td><Link href={`/alarms/${a.id}`}>{a.alarm_type}</Link>{a.is_root_cause && <span className="tag">根本原因候補</span>}</td>
                  <td>{a.message || <span className="muted">{a.type_description}</span>}</td>
                  <td title={dt(a.first_seen_at)}>{ago(a.first_seen_at)}</td>
                  <td title={dt(a.last_seen_at)}>{ago(a.last_seen_at)}</td>
                  <td className="num">{a.occurrence_count}</td>
                  <td>{a.acknowledged_at ? <span className="small">✓ {a.acknowledged_by_name}</span> : <span className="muted small">未確認</span>}</td>
                  <td className="small">
                    {a.state === "cleared" && <span className="badge st-up">✓ 復旧</span>}
                    {a.child_count > 0 && <span className="tag">派生 {a.child_count} 件を抑止</span>}
                    {a.suppressed_by && <Link className="tag" href={`/alarms/${a.suppressed_by}`}>#{a.suppressed_by} の派生</Link>}
                    {a.masked && <Link className="tag" href="/masks">マスク中</Link>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {nextCursor && <div className="row" style={{ justifyContent: "center", marginTop: 10 }}><button className="secondary" onClick={loadMore} disabled={act.busy}>もっと見る</button></div>}
      </div>
    </>
  );
}

export default function AlarmsPage() {
  return <Suspense><AlarmsInner /></Suspense>;
}
