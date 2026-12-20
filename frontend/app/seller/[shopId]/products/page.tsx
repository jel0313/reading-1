"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, type Category, type OffsetPage, type ProductSummary } from "@/lib/api";
import { yen } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";
import { useShop } from "@/lib/shop-context";

function flatten(nodes: Category[], depth = 0): { id: number; label: string }[] {
  return nodes.flatMap((c) => [{ id: c.id, label: `${"　".repeat(depth)}${c.name}` }, ...flatten(c.children, depth + 1)]);
}

export default function SellerProducts() {
  const shop = useShop();
  const [page, setPage] = useState<OffsetPage<ProductSummary> | null>(null);
  const [cats, setCats] = useState<{ id: number; label: string }[]>([]);
  const [status, setStatus] = useState("");
  const [form, setForm] = useState({ name: "", category_id: "", description: "", sku: "", variant: "標準", price: "1000", stock: "10" });
  const { error, run } = useAction();
  const load = async () => setPage(await api(`/shops/${shop.id}/products`, { query: { status, limit: 50 } }));

  useEffect(() => {
    run(async () => { setCats(flatten(await api<Category[]>("/categories"))); await load(); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shop.id, status]);

  return (
    <>
      <ErrorMessage error={error} />
      <section className="card">
        <h3>商品を登録</h3>
        <form className="grid-form" onSubmit={(e) => { e.preventDefault(); run(async () => {
          await api(`/shops/${shop.id}/products`, { method: "POST", body: {
            name: form.name, description: form.description, category_id: form.category_id ? Number(form.category_id) : null, status: "draft",
            variants: [{ sku: form.sku, name: form.variant, price: Number(form.price), initial_stock: Number(form.stock) }] } });
          setForm({ ...form, name: "", sku: "" });
          await load();
        }); }}>
          <input placeholder="商品名" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
          <select value={form.category_id} onChange={(e) => setForm({ ...form, category_id: e.target.value })}>
            <option value="">カテゴリなし</option>{cats.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
          <input placeholder="SKU（例: TS-WHITE-M）" value={form.sku} onChange={(e) => setForm({ ...form, sku: e.target.value })} required />
          <input placeholder="バリエーション名" value={form.variant} onChange={(e) => setForm({ ...form, variant: e.target.value })} required />
          <input type="number" placeholder="価格" value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} />
          <input type="number" placeholder="初期在庫" value={form.stock} onChange={(e) => setForm({ ...form, stock: e.target.value })} />
          <button>下書きとして登録</button>
        </form>
      </section>
      <div className="row">
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">すべての状態</option><option value="draft">下書き</option><option value="published">公開中</option><option value="archived">アーカイブ</option>
        </select>
        <span className="muted">{page?.total ?? 0} 件</span>
      </div>
      <table>
        <thead><tr><th>商品名</th><th>状態</th><th className="num">価格</th><th>在庫</th></tr></thead>
        <tbody>
          {page?.items.map((p) => (
            <tr key={p.id}><td><Link href={`/seller/${shop.id}/products/${p.id}`}>{p.name}</Link></td><td><span className="badge">{p.status}</span></td>
              <td className="num">{yen(p.min_price)}</td><td>{p.in_stock ? "あり" : <span className="warn">なし</span>}</td></tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
