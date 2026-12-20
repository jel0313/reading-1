"use client";
/**
 * ダッシュボード。GET /dashboard を 15 秒ごとに 1 回呼ぶだけで全部の情報がそろう。
 * 数字のタイルは「対応が必要な（マスク・抑止されていない）アラーム」の件数。押すとその条件のアラーム一覧へ。
 */
import Link from "next/link";
import { api, type Dashboard, type OperState } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { LAYER, OPER, SEVERITIES, SEVERITY, ago, hm } from "@/lib/format";
import { ErrorMessage, StateBadge, Updated, useFetch } from "@/components/ui";
import { BarChart, UtilBar } from "@/components/charts";

const STATES: OperState[] = ["up", "degraded", "down", "unreachable"];

function StateBar({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((a, b) => a + b, 0) || 1;
  return (
    <div className="state-bar" role="img" aria-label={Object.entries(counts).map(([k, v]) => `${OPER[k as OperState].label} ${v}`).join("、")}>
      {Object.entries(counts).filter(([, v]) => v > 0).map(([k, v]) => (
        <span key={k} className={`fill-${k}`} style={{ width: `${(v / total) * 100}%` }} title={`${OPER[k as OperState].label}: ${v}`} />
      ))}
    </div>
  );
}

export default function DashboardPage() {
  const user = useRequireAuth();
  const { data: d, error, reload, updatedAt } = useFetch(() => api<Dashboard>("/dashboard"), [], 15_000);
  if (!user) return null;
  const stale = d?.last_sample_at ? Date.now() - new Date(d.last_sample_at).getTime() > 10 * 60_000 : true;

  return (
    <>
      <div className="row between">
        <h1>ダッシュボード</h1>
        <Updated at={updatedAt} onReload={reload} />
      </div>
      <ErrorMessage error={error} />
      {d && (
        <>
          <div className="tiles">
            {SEVERITIES.map((s) => {
              const c = d.alarms[s];
              return (
                <Link key={s} href={`/alarms?min_severity=${s}`} className={`tile ${s} ${c.actionable === 0 ? "zero" : ""}`}>
                  <div className="row between">
                    <span><span aria-hidden>{SEVERITY[s].icon}</span> {SEVERITY[s].label}</span>
                    <span className="sub">未確認 {c.unacked}</span>
                  </div>
                  <div className="value">{c.actionable}</div>
                  <div className="sub">マスク中 {c.masked} ／ 抑止中（派生） {c.suppressed}</div>
                </Link>
              );
            })}
          </div>

          <div className="wide-narrow">
            <div className="card">
              <BarChart title="直近 24 時間のアラーム発生件数（1 時間ごと）" data={d.alarms_per_hour.map((h) => ({ label: hm(h.hour), value: h.raised }))} />
            </div>
            <div className="card">
              <h2>設備の状態</h2>
              <p className="small muted">ノード {d.nodes.total} 台（状態はアラームとトポロジーから計算）</p>
              {Object.entries(d.nodes.by_layer).sort().map(([layer, counts]) => (
                <div key={layer} style={{ marginBottom: 8 }}>
                  <div className="row between small" style={{ marginBottom: 0 }}>
                    <span>{LAYER[layer] ?? layer}</span>
                    <span>{STATES.filter((s) => counts[s]).map((s) => <span key={s} style={{ marginLeft: 6 }}>{OPER[s].icon} {OPER[s].label} {counts[s]}</span>)}</span>
                  </div>
                  <StateBar counts={counts} />
                </div>
              ))}
              <h3 style={{ marginTop: 12 }}>リンク</h3>
              <div className="row">
                {Object.entries(d.links).map(([s, n]) => <span key={s}><StateBadge state={s as OperState} /> {n}</span>)}
              </div>
              <p className="small" style={{ marginTop: 10 }}>
                有効な障害マスク: <Link href="/masks">{d.active_masks} 件</Link>
                <br />
                最新の観測データ:{" "}
                <span className={stale ? "badge st-degraded" : ""}>{d.last_sample_at ? ago(d.last_sample_at) : "なし"}</span>
                {stale && <span className="muted"> 収集が止まっていないか確認してください</span>}
              </p>
            </div>
          </div>

          <div className="card">
            <h2>使用率の高いリンク（直近 15 分の平均）</h2>
            {d.top_links.length === 0 ? <p className="muted">直近 15 分の観測データがありません。シミュレーターを動かすと表示されます。</p> : (
              <table>
                <thead><tr><th>リンク</th><th>種別</th><th>使用率</th></tr></thead>
                <tbody>
                  {d.top_links.map((l) => (
                    <tr key={l.link_id}>
                      <td><Link href={`/links/${l.link_id}`} className="mono">{l.name}</Link></td>
                      <td>{l.link_type}</td>
                      <td><UtilBar value={l.utilization_pct} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
    </>
  );
}
