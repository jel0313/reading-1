"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { dt, yen } from "@/lib/format";
import { useShop } from "@/lib/shop-context";
import { ErrorMessage, useAction } from "@/components/ui";

type Coupon = { id: number; code: string; kind: string; value: number; min_subtotal: number; max_discount: number | null; usage_limit: number | null; used_count: number; is_active: boolean; ends_at: string | null };

export default function Coupons() {
  const shop = useShop();
  const [list, setList] = useState<Coupon[]>([]);
  const [f, setF] = useState({ code: "", kind: "percent", value: "10", min_subtotal: "0", usage_limit: "" });
  const { error, run } = useAction();
  const load = async () => setList(await api<Coupon[]>(`/shops/${shop.id}/coupons`));

  useEffect(() => {
    run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shop.id]);

  return (
    <>
      <ErrorMessage error={error} />
      <form className="row card" onSubmit={(e) => { e.preventDefault(); run(async () => {
        await api(`/shops/${shop.id}/coupons`, { method: "POST", body: { code: f.code, kind: f.kind, value: Number(f.value), min_subtotal: Number(f.min_subtotal), usage_limit: f.usage_limit ? Number(f.usage_limit) : null } });
        setF({ ...f, code: "" });
        await load();
      }); }}>
        <input placeholder="コード（英数字）" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} required />
        <select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}><option value="percent">% 割引</option><option value="fixed">円引き</option></select>
        <input type="number" value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} style={{ width: 90 }} />
        <input type="number" placeholder="最低購入額" value={f.min_subtotal} onChange={(e) => setF({ ...f, min_subtotal: e.target.value })} style={{ width: 110 }} />
        <input type="number" placeholder="利用上限（空=無制限）" value={f.usage_limit} onChange={(e) => setF({ ...f, usage_limit: e.target.value })} />
        <button>作成</button>
      </form>
      <table>
        <thead><tr><th>コード</th><th>内容</th><th>条件</th><th className="num">利用</th><th>期限</th><th>状態</th></tr></thead>
        <tbody>{list.map((c) => (
          <tr key={c.id}><td><code>{c.code}</code></td><td>{c.kind === "percent" ? `${c.value}%OFF` : `${yen(c.value)}引き`}</td>
            <td>{yen(c.min_subtotal)}以上</td><td className="num">{c.used_count}/{c.usage_limit ?? "∞"}</td><td>{dt(c.ends_at)}</td>
            <td><button className="link" onClick={() => run(async () => { await api(`/shops/${shop.id}/coupons/${c.id}`, { method: "PATCH", body: { is_active: !c.is_active } }); await load(); })}>
              {c.is_active ? "有効（停止する）" : "停止中（再開する）"}</button></td></tr>
        ))}</tbody>
      </table>
    </>
  );
}
