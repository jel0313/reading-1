"use client";
/**
 * ストアトップ（商品検索）。
 * - 検索条件は URL には載せず state で管理（シンプルさ優先）。条件が変わったら 1 ページ目から取り直す
 * - 「もっと見る」は next_cursor を使ったカーソルページング
 * - ファセット（カテゴリ別件数）は 1 ページ目のレスポンスにだけ含まれる
 */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api, type Category, type ProductSummary, type SearchResult } from "@/lib/api";
import { yen } from "@/lib/format";
import { Empty, ErrorMessage } from "@/components/ui";

type Filters = { q: string; category_id: number | null; min_price: string; max_price: string; in_stock: boolean; sort: string };

function CategoryTree({ nodes, selected, onSelect }: { nodes: Category[]; selected: number | null; onSelect: (id: number | null) => void }) {
  return (
    <ul className="tree">
      {nodes.map((c) => (
        <li key={c.id}>
          <button className={selected === c.id ? "link active" : "link"} onClick={() => onSelect(c.id)}>{c.name}</button>
          {c.children.length > 0 && <CategoryTree nodes={c.children} selected={selected} onSelect={onSelect} />}
        </li>
      ))}
    </ul>
  );
}

export default function Home() {
  const [categories, setCategories] = useState<Category[]>([]);
  const [f, setF] = useState<Filters>({ q: "", category_id: null, min_price: "", max_price: "", in_stock: false, sort: "new" });
  const [qInput, setQInput] = useState("");
  const [items, setItems] = useState<ProductSummary[]>([]);
  const [facets, setFacets] = useState<SearchResult["facets"]>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    api<Category[]>("/categories").then(setCategories).catch(setError);
  }, []);

  const load = useCallback(async (next: string | null) => {
    try {
      const r = await api<SearchResult>("/products", { query: { ...f, cursor: next, limit: 12 } });
      setItems((prev) => (next ? [...prev, ...r.items] : r.items));
      if (!next) setFacets(r.facets);
      setCursor(r.next_cursor);
    } catch (e) {
      setError(e);
    }
  }, [f]);

  useEffect(() => {
    load(null);
  }, [load]);

  return (
    <div className="store">
      <aside className="sidebar">
        <h3>カテゴリ</h3>
        <button className={f.category_id === null ? "link active" : "link"} onClick={() => setF({ ...f, category_id: null })}>すべて</button>
        <CategoryTree nodes={categories} selected={f.category_id} onSelect={(id) => setF({ ...f, category_id: id })} />
        <h3>価格</h3>
        <div className="row">
          <input type="number" placeholder="下限" value={f.min_price} onChange={(e) => setF({ ...f, min_price: e.target.value })} />
          <input type="number" placeholder="上限" value={f.max_price} onChange={(e) => setF({ ...f, max_price: e.target.value })} />
        </div>
        <label className="check"><input type="checkbox" checked={f.in_stock} onChange={(e) => setF({ ...f, in_stock: e.target.checked })} /> 在庫ありのみ</label>
        {facets && facets.categories.length > 0 && (
          <>
            <h3>絞り込み結果</h3>
            <ul className="facets">
              {facets.categories.map((c) => (
                <li key={c.id}><button className="link" onClick={() => setF({ ...f, category_id: c.id })}>{c.name}</button> <span className="muted">({c.count})</span></li>
              ))}
            </ul>
          </>
        )}
      </aside>
      <section>
        <form className="row search" onSubmit={(e) => { e.preventDefault(); setF({ ...f, q: qInput }); }}>
          <input placeholder="商品を検索（あいまい検索に対応）" value={qInput} onChange={(e) => setQInput(e.target.value)} />
          <select value={f.sort} onChange={(e) => setF({ ...f, sort: e.target.value })}>
            <option value="new">新着順</option><option value="price_asc">価格が安い順</option>
            <option value="price_desc">価格が高い順</option><option value="rating">評価が高い順</option>
          </select>
          <button>検索</button>
        </form>
        <ErrorMessage error={error} />
        {facets && <p className="muted">{facets.total} 件</p>}
        <div className="grid">
          {items.map((p) => (
            <Link key={p.id} href={`/products/${p.id}`} className="card product">
              <div className="thumb">{p.thumbnail_url ? <img src={p.thumbnail_url} alt="" /> : <span>No Image</span>}</div>
              <div className="pname">{p.name}</div>
              <div className="muted small">{p.shop_name}</div>
              <div className="row between">
                <strong>{yen(p.min_price)}〜</strong>
                <span className="small">★ {Number(p.rating_avg).toFixed(1)} ({p.rating_count})</span>
              </div>
              {!p.in_stock && <span className="badge st-cancelled">在庫切れ</span>}
            </Link>
          ))}
        </div>
        {items.length === 0 && <Empty>該当する商品がありません。</Empty>}
        {cursor && <div className="center"><button className="secondary" onClick={() => load(cursor)}>もっと見る</button></div>}
      </section>
    </div>
  );
}
