"use client";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api, download, type CursorPage, type Order, type OrderSummary } from "@/lib/api";
import { useNotifications } from "@/lib/notifications";
import { dt, ORDER_STATUS, yen } from "@/lib/format";
import { ErrorMessage, StatusBadge, useAction } from "@/components/ui";
import { OrderView } from "@/components/OrderView";
import { useShop } from "@/lib/shop-context";

function Orders() {
  const shop = useShop();
  const initial = useSearchParams().get("order");
  const { latest } = useNotifications();
  const [status, setStatus] = useState("");
  const [items, setItems] = useState<OrderSummary[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [selected, setSelected] = useState<Order | null>(null);
  const [ship, setShip] = useState({ carrier: "ヤマト運輸", tracking_number: "" });
  const today = new Date().toISOString().slice(0, 10);
  const [range, setRange] = useState({ date_from: today.slice(0, 8) + "01", date_to: today });
  const { error, run, busy } = useAction();
  const base = `/shops/${shop.id}/orders`;

  const load = useCallback(async (next: string | null) => {
    const r = await api<CursorPage<OrderSummary>>(base, { query: { status, cursor: next } });
    setItems((prev) => (next ? [...prev, ...r.items] : r.items));
    setCursor(r.next_cursor);
  }, [base, status]);

  const open = (id: number | string) => run(async () => setSelected(await api<Order>(`${base}/${id}`)));
  const act = (action: string, body: unknown = {}) => run(async () => { setSelected(await api<Order>(`${base}/${selected!.id}/${action}`, { method: "POST", body })); await load(null); });

  useEffect(() => {
    run(() => load(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, latest]);
  useEffect(() => {
    if (initial) open(initial);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial]);

  return (
    <div className="split">
      <div>
        <ErrorMessage error={error} />
        <div className="row">
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">すべて</option>{Object.entries(ORDER_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <input type="date" value={range.date_from} onChange={(e) => setRange({ ...range, date_from: e.target.value })} />
          <input type="date" value={range.date_to} onChange={(e) => setRange({ ...range, date_to: e.target.value })} />
          <button className="secondary" onClick={() => run(() => download(`${base}/export.csv`, range, `orders-${range.date_from}.csv`))}>CSV 出力</button>
        </div>
        <table>
          <tbody>
            {items.map((o) => (
              <tr key={o.id} className={selected?.id === o.id ? "selected" : ""} onClick={() => open(o.id)}>
                <td>{o.order_number}</td><td><StatusBadge status={o.status} /></td><td className="num">{yen(o.total)}</td><td className="small">{dt(o.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {cursor && <button className="secondary" onClick={() => run(() => load(cursor))}>もっと見る</button>}
      </div>
      <div>
        {selected && (
          <section className="card">
            <OrderView order={selected} />
            <div className="row">
              {selected.status === "paid" && <button disabled={busy} onClick={() => act("process")}>発送準備に入る</button>}
              {["paid", "processing"].includes(selected.status) && (
                <form className="row" onSubmit={(e) => { e.preventDefault(); act("ship", ship); }}>
                  <input value={ship.carrier} onChange={(e) => setShip({ ...ship, carrier: e.target.value })} style={{ width: 120 }} />
                  <input placeholder="追跡番号" value={ship.tracking_number} onChange={(e) => setShip({ ...ship, tracking_number: e.target.value })} required />
                  <button disabled={busy}>発送済みにする</button>
                </form>
              )}
              {selected.status === "shipped" && <button disabled={busy} onClick={() => act("deliver")}>配達完了にする</button>}
              {["paid", "processing"].includes(selected.status) && (
                <button className="danger" disabled={busy} onClick={() => confirm("返金しますか？") && act("refund", { reason: "ショップ都合" })}>返金</button>
              )}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}

export default function Page() {
  return <Suspense><Orders /></Suspense>;
}
