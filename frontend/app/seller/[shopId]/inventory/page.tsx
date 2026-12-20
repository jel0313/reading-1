"use client";
import { useEffect, useState } from "react";
import { api, type OffsetPage } from "@/lib/api";
import { dt } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";
import { useShop } from "@/lib/shop-context";

type Row = { variant_id: number; sku: string; variant_name: string; product_name: string; on_hand: number; reserved: number; available: number; updated_at: string };

export default function Inventory() {
  const shop = useShop();
  const [rows, setRows] = useState<Row[]>([]);
  const [lowOnly, setLowOnly] = useState(false);
  const [delta, setDelta] = useState<Record<number, string>>({});
  const { error, run } = useAction();
  const load = async () => setRows((await api<OffsetPage<Row>>(`/shops/${shop.id}/inventory`, { query: { low_stock: lowOnly, limit: 200 } })).items);

  useEffect(() => {
    run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shop.id, lowOnly]);

  return (
    <>
      <ErrorMessage error={error} />
      <label className="check"><input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} /> 在庫が少ないものだけ（5 未満）</label>
      <p className="muted small">外部の在庫管理システムからは、API キー（inventory:write）で <code>PUT /api/v1/shops/{shop.id}/inventory</code> を呼んで一括更新できます。</p>
      <table>
        <thead><tr><th>商品 / SKU</th><th className="num">実在庫</th><th className="num">確保済み</th><th className="num">販売可能</th><th>更新</th><th>増減</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.variant_id}>
              <td>{r.product_name}<div className="muted small">{r.variant_name} / {r.sku}</div></td>
              <td className="num">{r.on_hand}</td><td className="num">{r.reserved}</td>
              <td className={r.available < 5 ? "num warn" : "num"}>{r.available}</td><td className="small">{dt(r.updated_at)}</td>
              <td>
                <form className="row" onSubmit={(e) => { e.preventDefault(); run(async () => { await api(`/shops/${shop.id}/inventory/${r.variant_id}/adjust`, { method: "POST", body: { delta: Number(delta[r.variant_id] ?? 0), note: "手動調整" } }); setDelta({ ...delta, [r.variant_id]: "" }); await load(); }); }}>
                  <input type="number" placeholder="+10 / -2" value={delta[r.variant_id] ?? ""} onChange={(e) => setDelta({ ...delta, [r.variant_id]: e.target.value })} style={{ width: 90 }} />
                  <button className="secondary small">反映</button>
                </form>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
