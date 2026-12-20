"use client";
/** 注文詳細の表示（購入者・出店者の両方で使う）。状態遷移の履歴をタイムラインで見せる。 */
import type { Order } from "@/lib/api";
import { dt, ORDER_STATUS, yen } from "@/lib/format";
import { StatusBadge } from "./ui";

export function OrderView({ order }: { order: Order }) {
  const a = order.shipping_address;
  return (
    <div className="order-view">
      <div className="row between">
        <h1>{order.order_number}</h1>
        <StatusBadge status={order.status} />
      </div>
      <p className="muted">{order.shop_name} / 注文日時 {dt(order.created_at)}</p>
      <table>
        <tbody>
          {order.items.map((i) => (
            <tr key={i.id}><td>{i.product_name}<div className="muted small">{i.variant_name} / {i.sku}</div></td>
              <td className="num">{yen(i.unit_price)} × {i.quantity}</td><td className="num">{yen(i.line_total)}</td></tr>
          ))}
          <tr><td colSpan={2} className="right">小計</td><td className="num">{yen(order.subtotal)}</td></tr>
          {order.discount > 0 && <tr><td colSpan={2} className="right">割引</td><td className="num">-{yen(order.discount)}</td></tr>}
          <tr><td colSpan={2} className="right">送料</td><td className="num">{yen(order.shipping_fee)}</td></tr>
          <tr><td colSpan={2} className="right">消費税</td><td className="num">{yen(order.tax)}</td></tr>
          <tr><td colSpan={2} className="right"><strong>合計</strong></td><td className="num"><strong>{yen(order.total)}</strong></td></tr>
        </tbody>
      </table>
      <div className="cols">
        <section>
          <h3>お届け先</h3>
          <p>{a.name}<br />〒{a.postal_code} {a.prefecture}{a.city}{a.line1} {a.line2}<br />{a.phone}</p>
          {order.shipment && <p>配送: {order.shipment.carrier} / 追跡番号 {order.shipment.tracking_number}</p>}
        </section>
        <section>
          <h3>状態の履歴</h3>
          <ol className="timeline">
            {order.history.map((h, i) => (
              <li key={i}><strong>{ORDER_STATUS[h.to_status]}</strong> <span className="muted small">{dt(h.created_at)}</span>{h.note && <div className="small">{h.note}</div>}</li>
            ))}
          </ol>
        </section>
      </div>
    </div>
  );
}
