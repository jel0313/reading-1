"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { yen } from "@/lib/format";
import { BarChart } from "@/components/BarChart";
import { ErrorMessage, useAction } from "@/components/ui";
import { useShop } from "@/lib/shop-context";

type Sales = {
  daily: { day: string; revenue: number; orders: number; revenue_7d_avg: number }[];
  summary: { revenue: number; orders: number; average_order_value: number; customers: number };
  top_products: { product_id: number; product_name: string; quantity: number; revenue: number; rank: number }[];
};

export default function SellerDashboard() {
  const shop = useShop();
  const [days, setDays] = useState(30);
  const [s, setS] = useState<Sales | null>(null);
  const { error, run } = useAction();

  useEffect(() => {
    run(async () => setS(await api<Sales>(`/shops/${shop.id}/analytics/sales`, { query: { days } })));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shop.id, days]);

  return (
    <>
      <ErrorMessage error={error} />
      <div className="row">
        {[7, 30, 90].map((d) => <button key={d} className={d === days ? "chip active" : "chip"} onClick={() => setDays(d)}>{d}日</button>)}
      </div>
      {s && (
        <>
          <div className="tiles">
            <div className="tile"><span className="muted">売上</span><strong>{yen(s.summary.revenue)}</strong></div>
            <div className="tile"><span className="muted">注文数</span><strong>{s.summary.orders}</strong></div>
            <div className="tile"><span className="muted">平均注文額</span><strong>{yen(s.summary.average_order_value)}</strong></div>
            <div className="tile"><span className="muted">購入者数</span><strong>{s.summary.customers}</strong></div>
          </div>
          <BarChart title="日別売上（円）" data={s.daily.map((d) => ({ label: d.day, value: d.revenue }))} format={yen} />
          <section className="card">
            <h3>売れ筋ランキング</h3>
            <table>
              <thead><tr><th>順位</th><th>商品</th><th className="num">数量</th><th className="num">商品売上（割引・税抜前）</th></tr></thead>
              <tbody>{s.top_products.map((p) => <tr key={p.product_id}><td>{p.rank}</td><td>{p.product_name}</td><td className="num">{p.quantity}</td><td className="num">{yen(p.revenue)}</td></tr>)}</tbody>
            </table>
          </section>
        </>
      )}
    </>
  );
}
