"use client";
import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api, type ProductDetail } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { dt, yen } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";

type Review = { id: number; author_name: string; rating: number; title: string; body: string; created_at: string };
type ReviewPage = { items: Review[]; next_cursor: string | null; distribution: Record<string, number> | null };

export default function ProductPage() {
  const id = Number(useParams<{ id: string }>().id);
  const { user } = useAuth();
  const router = useRouter();
  const [p, setP] = useState<ProductDetail | null>(null);
  const [variantId, setVariantId] = useState<number | null>(null);
  const [qty, setQty] = useState(1);
  const [reviews, setReviews] = useState<ReviewPage | null>(null);
  const [form, setForm] = useState({ rating: 5, title: "", body: "" });
  const { error, run, busy } = useAction();

  const load = useCallback(async () => {
    const [prod, rv] = await Promise.all([api<ProductDetail>(`/products/${id}`), api<ReviewPage>(`/products/${id}/reviews`)]);
    setP(prod);
    setVariantId((v) => v ?? prod.variants.find((x) => x.available > 0)?.id ?? prod.variants[0]?.id ?? null);
    setReviews(rv);
  }, [id]);

  useEffect(() => {
    run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);

  if (!p) return <ErrorMessage error={error} />;
  const v = p.variants.find((x) => x.id === variantId);
  const total = reviews?.distribution ? Object.values(reviews.distribution).reduce((a, b) => a + b, 0) : 0;

  return (
    <>
      <div className="product-detail">
        <div className="gallery">
          {p.images.length ? p.images.map((im) => <img key={im.id} src={im.url} alt="" />) : <div className="thumb big"><span>No Image</span></div>}
        </div>
        <div>
          <p className="muted">{p.shop_name}</p>
          <h1>{p.name}</h1>
          <p>★ {Number(p.rating_avg).toFixed(1)}（{p.rating_count}件）</p>
          <p className="price">{v ? yen(v.price) : "-"} {v?.compare_at_price && <s className="muted">{yen(v.compare_at_price)}</s>}</p>
          <div className="variants">
            {p.variants.map((x) => (
              <button key={x.id} className={x.id === variantId ? "chip active" : "chip"} disabled={x.available === 0} onClick={() => setVariantId(x.id)}>
                {x.name}{x.available === 0 ? "（在庫切れ）" : x.available < 5 ? `（残り${x.available}）` : ""}
              </button>
            ))}
          </div>
          <div className="row">
            <input type="number" min={1} max={99} value={qty} onChange={(e) => setQty(Number(e.target.value))} style={{ width: 80 }} />
            <button disabled={busy || !v || v.available === 0} onClick={() => run(async () => {
              if (!user) return router.push("/login");
              await api(`/cart/items/${variantId}`, { method: "PUT", body: { quantity: qty } });
              router.push("/cart");
            })}>カートに入れる</button>
          </div>
          <ErrorMessage error={error} />
          <p className="desc">{p.description}</p>
        </div>
      </div>

      <section className="card">
        <h2>レビュー</h2>
        {reviews?.distribution && (
          <div className="dist">
            {Object.entries(reviews.distribution).map(([star, n]) => (
              <div key={star} className="dist-row">
                <span>★{star}</span>
                <div className="dist-bar"><div style={{ width: total ? `${(n / total) * 100}%` : 0 }} /></div>
                <span className="muted small">{n}</span>
              </div>
            ))}
          </div>
        )}
        {reviews?.items.map((r) => (
          <div key={r.id} className="review">
            <strong>{"★".repeat(r.rating)}</strong> {r.title} <span className="muted small">{r.author_name} / {dt(r.created_at)}</span>
            <p>{r.body}</p>
          </div>
        ))}
        {user && (
          <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => { await api(`/products/${id}/reviews`, { method: "POST", body: form }); await load(); }); }}>
            <h3>レビューを書く（配達済みの購入者のみ）</h3>
            <select value={form.rating} onChange={(e) => setForm({ ...form, rating: Number(e.target.value) })}>
              {[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{"★".repeat(n)}</option>)}
            </select>
            <input placeholder="タイトル" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            <textarea placeholder="本文" value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />
            <button>投稿</button>
          </form>
        )}
      </section>
    </>
  );
}
