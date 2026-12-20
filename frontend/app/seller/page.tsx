"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, type Shop } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { SHOP_STATUS } from "@/lib/format";
import { Empty, ErrorMessage, useAction } from "@/components/ui";

export default function SellerHome() {
  const user = useRequireAuth();
  const [shops, setShops] = useState<Shop[]>([]);
  const [form, setForm] = useState({ slug: "", name: "", description: "" });
  const { error, run } = useAction();
  const load = async () => setShops(await api<Shop[]>("/shops/mine"));

  useEffect(() => {
    if (user) run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  if (!user) return null;
  return (
    <>
      <h1>出店者メニュー</h1>
      <ErrorMessage error={error} />
      <div className="grid">
        {shops.map((s) => (
          <Link key={s.id} href={`/seller/${s.id}`} className="card">
            <h3>{s.name}</h3>
            <p className="muted">/{s.slug}</p>
            <span className={`badge sh-${s.status}`}>{SHOP_STATUS[s.status]}</span> <span className="badge">{s.my_role}</span>
          </Link>
        ))}
      </div>
      {shops.length === 0 && <Empty>参加しているショップはありません。</Empty>}
      <section className="card">
        <h3>出店を申請する</h3>
        <p className="muted small">申請後、管理者が承認すると商品が公開されます（メールアドレスの確認が必要です）。</p>
        <form className="row" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/shops", { method: "POST", body: form }); setForm({ slug: "", name: "", description: "" }); await load(); }); }}>
          <input placeholder="URL 用の英数字（例: my-shop）" value={form.slug} onChange={(e) => setForm({ ...form, slug: e.target.value })} required />
          <input placeholder="ショップ名" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
          <button>申請</button>
        </form>
      </section>
    </>
  );
}
