"use client";
/**
 * 決済サービス（MockPay）の画面のつもりのページ。本物なら Stripe などの外部サイトになる。
 * 「支払う」を押すと、決済サービス → こちらの API に Webhook が飛び（ワーカー経由で数秒後）、注文が支払い済みになる。
 */
import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { yen } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";

export default function MockPay() {
  const ref = useParams<{ ref: string }>().ref;
  const router = useRouter();
  const [info, setInfo] = useState<{ amount: number; status: string } | null>(null);
  const { error, run, busy } = useAction();

  useEffect(() => {
    run(async () => setInfo(await api(`/mockpay/${ref}`)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ref]);

  const complete = (result: "succeeded" | "failed") => run(async () => {
    await api(`/mockpay/${ref}/complete`, { method: "POST", body: { result } });
    router.push(result === "succeeded" ? "/orders?paid=1" : "/orders");
  });

  return (
    <div className="card narrow mockpay">
      <p className="muted small">MockPay（開発用の決済サービス）</p>
      <ErrorMessage error={error} />
      {info && (
        <>
          <h1>{yen(info.amount)}</h1>
          <p>状態: {info.status}</p>
          <p className="muted small">テスト用カード 4242 4242 4242 4242 で支払ったことにします。</p>
          <div className="row">
            <button disabled={busy || info.status !== "open"} onClick={() => complete("succeeded")}>支払う</button>
            <button className="secondary" disabled={busy || info.status !== "open"} onClick={() => complete("failed")}>カードエラーにする</button>
          </div>
        </>
      )}
    </div>
  );
}
