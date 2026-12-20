"use client";
/**
 * リンク詳細とトラフィックグラフ。
 * GET /links/{id}/traffic?from=...&bucket=5m → バケット（5 分など）ごとの平均・最大と、95 パーセンタイル
 * 期間を変えると bucket も変える（24 時間なら 5 分、7 日なら 1 時間）。点が多すぎると画面もサーバーも重くなるため。
 */
import Link from "next/link";
import { use, useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiWithEtag, ApiError, type Link as LinkT, type TrafficSeries } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { ADMIN_STATE, LINK_TYPE, bps, dt, hm, mbps, pct } from "@/lib/format";
import { ErrorMessage, Kv, StateBadge, useAction, useFetch } from "@/components/ui";
import { LineChart, UtilBar } from "@/components/charts";

const RANGES = [
  { label: "1 時間", hours: 1, bucket: "1m" },
  { label: "6 時間", hours: 6, bucket: "5m" },
  { label: "24 時間", hours: 24, bucket: "15m" },
  { label: "7 日", hours: 168, bucket: "1h" },
];

export default function LinkPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const user = useRequireAuth();
  const { can } = useAuth();
  const router = useRouter();
  const [range, setRange] = useState(RANGES[2]);
  const { data, error, reload } = useFetch(() => apiWithEtag<LinkT>(`/links/${id}`), [id], 30_000);
  const { data: ts, error: tsErr } = useFetch(() => api<TrafficSeries>(`/links/${id}/traffic`, {
    query: { from: new Date(Date.now() - range.hours * 3600_000).toISOString(), bucket: range.bucket },
  }), [id, range], 60_000);
  const [cap, setCap] = useState("");
  const act = useAction();
  if (!user) return null;
  if (!data) return <ErrorMessage error={error} />;
  const l = data.data;
  const labels = ts?.points.map((p) => (range.hours > 24 ? new Date(p.t).toLocaleDateString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit" }) : hm(p.t))) ?? [];

  return (
    <>
      <p className="small"><Link href="/links">← リンク一覧</Link></p>
      <div className="row between">
        <div className="row" style={{ margin: 0 }}>
          <h1 className="mono" style={{ margin: 0, fontSize: 17 }}>{l.name}</h1>
          <StateBadge state={l.oper_state} /><span className="tag">{LINK_TYPE[l.link_type] ?? l.link_type}</span>
        </div>
        {can("facility:write") && (
          <button className="danger small" onClick={async () => {
            if (confirm("このリンクを削除しますか？") && (await act.run(async () => { await api(`/links/${l.id}`, { method: "DELETE" }); return true; }))) router.push("/links");
          }}>削除</button>
        )}
      </div>
      <ErrorMessage error={act.error} />
      <div className="card">
        <Kv items={[
          ["A 端（下流）", <span key="a"><Link className="mono" href={`/nodes/${l.a_node_id}`}>{l.a_hostname}</Link> <span className="muted mono">{l.a_interface}</span></span>],
          ["Z 端（上流）", <span key="z"><Link className="mono" href={`/nodes/${l.z_node_id}`}>{l.z_hostname}</Link> <span className="muted mono">{l.z_interface}</span></span>],
          ["容量", mbps(l.capacity_mbps)], ["運用状態", ADMIN_STATE[l.admin_state]],
          ["冗長グループ", l.redundancy_group ?? "—"],
          ["最新の観測", <span key="u">{bps(l.in_bps)} / {bps(l.out_bps)} <UtilBar value={l.utilization_pct} /></span>],
          ["最終観測時刻", dt(l.last_sample_at)], ["版", `v${l.version}`],
        ]} />
      </div>

      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>トラフィック</h2>
          <div className="row" style={{ margin: 0 }}>
            {RANGES.map((r) => <button key={r.label} className={`chip ${r === range ? "active" : ""}`} onClick={() => setRange(r)}>{r.label}</button>)}
          </div>
        </div>
        <ErrorMessage error={tsErr} />
        {ts && (
          <>
            <p className="small muted">
              集計単位 {ts.bucket} ／ サンプル {ts.summary.samples} 件 ／ 最大 {bps(ts.summary.max_bps)} ／ 平均 {bps(ts.summary.avg_bps)} ／
              95 パーセンタイル <strong>{bps(ts.summary.p95_bps)}</strong>（{pct(ts.summary.p95_utilization_pct)}）
            </p>
            <LineChart title={`入出力トラフィック（各 ${ts.bucket} の最大値）`} labels={labels} format={bps}
              threshold={{ value: ts.capacity_mbps * 1_000_000 * 0.8, label: "容量の 80%" }}
              series={[
                { name: "受信 (in)", color: "var(--series-1)", values: ts.points.map((p) => p.in_bps_max) },
                { name: "送信 (out)", color: "var(--series-2)", values: ts.points.map((p) => p.out_bps_max) },
              ]} />
          </>
        )}
      </div>

      {can("facility:write") && data.etag && (
        <form className="card row" onSubmit={async (e) => {
          e.preventDefault();
          const ok = await act.run(() => apiWithEtag(`/links/${l.id}`, { method: "PATCH", body: { capacity_mbps: Number(cap) }, headers: { "If-Match": data.etag! } }));
          if (ok) { setCap(""); reload(); }
        }}>
          <h2 style={{ margin: 0 }}>容量の変更</h2>
          <input type="number" min={1} value={cap} onChange={(e) => setCap(e.target.value)} placeholder={String(l.capacity_mbps)} style={{ maxWidth: 160 }} required />
          <span className="muted small">Mbps（If-Match: {data.etag}）</span>
          <button className="small" disabled={act.busy}>変更</button>
          {act.error instanceof ApiError && act.error.status === 412 && <button type="button" className="link" onClick={reload}>最新を読み直す</button>}
        </form>
      )}
    </>
  );
}
