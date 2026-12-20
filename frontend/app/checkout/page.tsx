"use client";
/**
 * レジ画面。
 * 【冪等キー】画面を開いたときに 1 回だけ UUID を作り、「注文確定」はそのキーで送る。
 *   ボタンの連打・通信エラー後の再送でも、サーバー側で同じ注文として扱われ二重注文にならない。
 */
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { api, newIdempotencyKey, type Address, type Checkout } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { yen } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";

type Preview = { shops: { shop_id: number; shop_name: string; subtotal: number; discount: number; shipping_fee: number; tax: number; total: number; coupon_code: string | null }[]; total: number };

export default function CheckoutPage() {
  const user = useRequireAuth();
  const idemKey = useMemo(() => newIdempotencyKey(), []);
  const [addresses, setAddresses] = useState<Address[]>([]);
  const [addressId, setAddressId] = useState<number | null>(null);
  const [coupons, setCoupons] = useState<string[]>([]);
  const [couponInput, setCouponInput] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const { error, run, busy } = useAction();

  useEffect(() => {
    if (!user) return;
    run(async () => {
      const a = await api<Address[]>("/users/me/addresses");
      setAddresses(a);
      setAddressId(a.find((x) => x.is_default)?.id ?? a[0]?.id ?? null);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  useEffect(() => {
    if (addressId) run(async () => setPreview(await api<Preview>("/checkout/preview", { method: "POST", body: { address_id: addressId, coupon_codes: coupons } })));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [addressId, coupons]);

  async function placeOrder() {
    await run(async () => {
      const co = await api<Checkout>("/checkout", { method: "POST", body: { address_id: addressId, coupon_codes: coupons }, headers: { "Idempotency-Key": idemKey } });
      const pay = await api<{ redirect_url: string }>(`/checkouts/${co.id}/pay`, { method: "POST" });
      window.location.href = new URL(pay.redirect_url).pathname; // 決済サービス（MockPay）の画面へ
    });
  }

  if (!user) return null;
  return (
    <>
      <h1>レジ</h1>
      <ErrorMessage error={error} />
      <section className="card">
        <h3>お届け先</h3>
        {addresses.length === 0 && <p>住所が未登録です。<Link href="/account">アカウント画面</Link>で登録してください。</p>}
        {addresses.map((a) => (
          <label key={a.id} className="check">
            <input type="radio" checked={addressId === a.id} onChange={() => setAddressId(a.id)} />
            {a.name} 〒{a.postal_code} {a.prefecture}{a.city}{a.line1}
          </label>
        ))}
      </section>
      <section className="card">
        <h3>クーポン</h3>
        <form className="row" onSubmit={(e) => { e.preventDefault(); if (couponInput) setCoupons([...coupons, couponInput]); setCouponInput(""); }}>
          <input placeholder="例: WELCOME10" value={couponInput} onChange={(e) => setCouponInput(e.target.value)} />
          <button className="secondary">適用</button>
        </form>
        {coupons.map((c) => <span key={c} className="chip">{c} <button className="link" onClick={() => setCoupons(coupons.filter((x) => x !== c))}>×</button></span>)}
      </section>
      {preview && (
        <section className="card">
          <h3>ご注文内容（ショップごとに注文が分かれます）</h3>
          <table>
            <thead><tr><th>ショップ</th><th className="num">小計</th><th className="num">割引</th><th className="num">送料</th><th className="num">税</th><th className="num">合計</th></tr></thead>
            <tbody>
              {preview.shops.map((s) => (
                <tr key={s.shop_id}><td>{s.shop_name}{s.coupon_code && <span className="badge">{s.coupon_code}</span>}</td>
                  <td className="num">{yen(s.subtotal)}</td><td className="num">-{yen(s.discount)}</td><td className="num">{yen(s.shipping_fee)}</td>
                  <td className="num">{yen(s.tax)}</td><td className="num">{yen(s.total)}</td></tr>
              ))}
            </tbody>
          </table>
          <p className="right big">お支払い合計 <strong>{yen(preview.total)}</strong></p>
          <button disabled={busy || !addressId} onClick={placeOrder}>{busy ? "処理中…" : "注文を確定して支払いへ"}</button>
          <p className="muted small">30 分以内にお支払いがない場合、注文は自動でキャンセルされます。</p>
        </section>
      )}
    </>
  );
}
