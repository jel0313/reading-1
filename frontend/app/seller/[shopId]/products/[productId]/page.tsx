"use client";
/**
 * 商品編集。保存時に version を送る（楽観的ロック）。
 * 別タブで同じ商品を編集して先に保存されていると 409 PRODUCT_VERSION_CONFLICT になる。
 */
import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api, ApiError, type ProductDetail } from "@/lib/api";
import { yen } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";
import { useShop } from "@/lib/shop-context";

export default function EditProduct() {
  const shop = useShop();
  const productId = useParams<{ productId: string }>().productId;
  const router = useRouter();
  const base = `/shops/${shop.id}/products/${productId}`;
  const [p, setP] = useState<ProductDetail | null>(null);
  const [draft, setDraft] = useState({ name: "", description: "" });
  const [nv, setNv] = useState({ sku: "", name: "", price: "1000", initial_stock: "0" });
  const { error, run, setError } = useAction();

  const load = useCallback(async () => {
    const d = await api<ProductDetail>(base);
    setP(d);
    setDraft({ name: d.name, description: d.description });
  }, [base]);

  useEffect(() => {
    run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);

  const save = (extra: Record<string, unknown> = {}) => run(async () => setP(await api<ProductDetail>(base, { method: "PATCH", body: { version: p!.version, ...draft, ...extra } })));

  if (!p) return <ErrorMessage error={error} />;
  return (
    <>
      <ErrorMessage error={error} />
      {error instanceof ApiError && error.code === "PRODUCT_VERSION_CONFLICT" && <button onClick={() => { setError(null); run(load); }}>最新の内容を読み込む</button>}
      <section className="card stack">
        <div className="row between"><h3>商品情報 <span className="muted small">version {p.version}</span></h3><span className="badge">{p.status}</span></div>
        <input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
        <textarea rows={4} value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
        <div className="row">
          <button onClick={() => save()}>保存</button>
          {p.status !== "published" ? <button className="secondary" onClick={() => save({ status: "published" })}>公開する</button>
            : <button className="secondary" onClick={() => save({ status: "draft" })}>非公開にする</button>}
          <button className="danger" onClick={() => confirm("削除しますか？（注文履歴は残ります）") && run(async () => { await api(base, { method: "DELETE" }); router.push(`/seller/${shop.id}/products`); })}>削除</button>
        </div>
      </section>

      <section className="card">
        <h3>画像</h3>
        <div className="gallery small">{p.images.map((im) => (
          <div key={im.id} className="img-box"><img src={im.url} alt="" />
            <button className="link" onClick={() => run(async () => { await api(`${base}/images/${im.id}`, { method: "DELETE" }); await load(); })}>削除</button></div>
        ))}</div>
        <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" onChange={(e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          const fd = new FormData();
          fd.append("file", file);
          run(async () => setP(await api<ProductDetail>(`${base}/images`, { method: "POST", form: fd })));
        }} />
        <p className="muted small">PNG / JPEG / WebP / GIF、5MB まで。ファイルの中身（マジックナンバー）で形式を判定します。</p>
      </section>

      <section className="card">
        <h3>バリエーション（SKU）</h3>
        <table>
          <thead><tr><th>SKU</th><th>名前</th><th className="num">価格</th><th className="num">実在庫</th><th className="num">確保済み</th><th className="num">販売可能</th><th></th></tr></thead>
          <tbody>{p.variants.map((v) => (
            <tr key={v.id} className={v.is_active ? "" : "muted"}><td>{v.sku}</td><td>{v.name}</td><td className="num">{yen(v.price)}</td>
              <td className="num">{v.on_hand}</td><td className="num">{v.reserved}</td><td className="num">{v.available}</td>
              <td><button className="link" onClick={() => run(async () => setP(await api<ProductDetail>(`/shops/${shop.id}/variants/${v.id}`, { method: "PATCH", body: { is_active: !v.is_active } })))}>
                {v.is_active ? "販売停止" : "販売再開"}</button></td></tr>
          ))}</tbody>
        </table>
        <form className="row" onSubmit={(e) => { e.preventDefault(); run(async () => {
          setP(await api<ProductDetail>(`${base}/variants`, { method: "POST", body: { sku: nv.sku, name: nv.name, price: Number(nv.price), initial_stock: Number(nv.initial_stock) } }));
          setNv({ ...nv, sku: "", name: "" });
        }); }}>
          <input placeholder="SKU" value={nv.sku} onChange={(e) => setNv({ ...nv, sku: e.target.value })} required />
          <input placeholder="名前（例: L サイズ）" value={nv.name} onChange={(e) => setNv({ ...nv, name: e.target.value })} required />
          <input type="number" value={nv.price} onChange={(e) => setNv({ ...nv, price: e.target.value })} style={{ width: 100 }} />
          <input type="number" value={nv.initial_stock} onChange={(e) => setNv({ ...nv, initial_stock: e.target.value })} style={{ width: 80 }} />
          <button className="secondary">追加</button>
        </form>
      </section>
    </>
  );
}
