"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { ORDER_STATUS, yen } from "@/lib/format";
import { BarChart } from "@/components/BarChart";
import { ErrorMessage, useAction } from "@/components/ui";

type Dash = {
  daily: { day: string; gmv: number; orders: number }[];
  orders_by_status: { status: string; n: number }[];
  top_products: { product_id: number; product_name: string; quantity: number; revenue: number }[];
  totals: Record<string, number>;
};
const TOTAL_LABEL: Record<string, string> = {
  users: "ユーザー", active_shops: "公開ショップ", pending_shops: "審査待ち", published_products: "公開商品", dead_jobs: "失敗ジョブ", outbox_backlog: "未配信イベント",
};

export default function AdminDashboard() {
  const [d, setD] = useState<Dash | null>(null);
  const { error, run } = useAction();
  useEffect(() => {
    run(async () => setD(await api<Dash>("/admin/dashboard", { query: { days: 30 } })));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!d) return <ErrorMessage error={error} />;
  return (
    <>
      <div className="tiles">
        {Object.entries(d.totals).map(([k, v]) => (
          <div key={k} className={`tile ${k === "dead_jobs" && v > 0 ? "alert-tile" : ""}`}><span className="muted">{TOTAL_LABEL[k] ?? k}</span><strong>{v}</strong></div>
        ))}
      </div>
      <BarChart title="日別流通額 GMV（円・直近30日）" data={d.daily.map((x) => ({ label: x.day, value: x.gmv }))} format={yen} />
      <div className="cols">
        <section className="card">
          <h3>注文の状態</h3>
          <table><tbody>{d.orders_by_status.map((s) => <tr key={s.status}><td>{ORDER_STATUS[s.status]}</td><td className="num">{s.n}</td></tr>)}</tbody></table>
        </section>
        <section className="card">
          <h3>売れ筋（全ショップ）</h3>
          <table><tbody>{d.top_products.map((p) => <tr key={p.product_id}><td>{p.product_name}</td><td className="num">{p.quantity}</td><td className="num">{yen(p.revenue)}</td></tr>)}</tbody></table>
        </section>
      </div>
    </>
  );
}
