"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, type Cart } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { yen } from "@/lib/format";
import { Empty, ErrorMessage, useAction } from "@/components/ui";

export default function CartPage() {
  const user = useRequireAuth();
  const [cart, setCart] = useState<Cart | null>(null);
  const { error, run } = useAction();

  useEffect(() => {
    if (user) run(async () => setCart(await api<Cart>("/cart")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  if (!user || !cart) return <ErrorMessage error={error} />;
  return (
    <>
      <h1>カート</h1>
      <ErrorMessage error={error} />
      {cart.groups.length === 0 && <Empty>カートは空です。<Link href="/">商品を探す</Link></Empty>}
      {cart.groups.map((g) => (
        <section key={g.shop_id} className="card">
          <h3>{g.shop_name}</h3>
          <table>
            <tbody>
              {g.lines.map((l) => (
                <tr key={l.variant_id}>
                  <td><Link href={`/products/${l.product_id}`}>{l.product_name}</Link><div className="muted small">{l.variant_name} / {l.sku}</div>
                    {l.warning && <div className="warn small">{l.warning}</div>}</td>
                  <td className="num">{yen(l.price)}</td>
                  <td>
                    <input type="number" min={1} max={99} defaultValue={l.quantity} style={{ width: 70 }}
                      onBlur={(e) => run(async () => setCart(await api<Cart>(`/cart/items/${l.variant_id}`, { method: "PUT", body: { quantity: Number(e.target.value) } })))} />
                  </td>
                  <td className="num">{yen(l.line_total)}</td>
                  <td><button className="link" onClick={() => run(async () => setCart(await api<Cart>(`/cart/items/${l.variant_id}`, { method: "DELETE" })))}>削除</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="right">小計 <strong>{yen(g.subtotal)}</strong></p>
        </section>
      ))}
      {cart.groups.length > 0 && (
        <div className="row between">
          <span>合計 {cart.item_count} 点 <strong>{yen(cart.subtotal)}</strong>（送料・税は次の画面で計算）</span>
          {cart.has_problems ? <span className="warn">在庫不足・販売終了の商品を削除してください</span> : <Link href="/checkout" className="btn">レジに進む</Link>}
        </div>
      )}
    </>
  );
}
