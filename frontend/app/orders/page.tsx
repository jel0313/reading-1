"use client";
import { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { api, type CursorPage, type OrderSummary } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { useNotifications } from "@/lib/notifications";
import { dt, yen } from "@/lib/format";
import { Empty, ErrorMessage, StatusBadge, useAction } from "@/components/ui";

function Orders() {
  const user = useRequireAuth();
  const paid = useSearchParams().get("paid");
  const { latest } = useNotifications();
  const [items, setItems] = useState<OrderSummary[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const { error, run } = useAction();

  const load = useCallback(async (next: string | null) => {
    const r = await api<CursorPage<OrderSummary>>("/orders", { query: { cursor: next } });
    setItems((prev) => (next ? [...prev, ...r.items] : r.items));
    setCursor(r.next_cursor);
  }, []);

  // 通知（支払い完了など）が WebSocket で届いたら一覧を取り直す → 画面が自動で「支払い済み」に変わる
  useEffect(() => {
    if (user) run(() => load(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, latest, load]);

  if (!user) return null;
  return (
    <>
      <h1>注文履歴</h1>
      {paid && <div className="alert info">決済を受け付けました。決済サービスからの通知（Webhook）が届くと「支払い済み」になります。</div>}
      <ErrorMessage error={error} />
      <table>
        <thead><tr><th>注文番号</th><th>ショップ</th><th>状態</th><th className="num">点数</th><th className="num">合計</th><th>日時</th></tr></thead>
        <tbody>
          {items.map((o) => (
            <tr key={o.id}>
              <td><Link href={`/orders/${o.id}`}>{o.order_number}</Link></td><td>{o.shop_name}</td><td><StatusBadge status={o.status} /></td>
              <td className="num">{o.item_count}</td><td className="num">{yen(o.total)}</td><td>{dt(o.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {items.length === 0 && <Empty>注文はまだありません。</Empty>}
      {cursor && <div className="center"><button className="secondary" onClick={() => run(() => load(cursor))}>もっと見る</button></div>}
    </>
  );
}

export default function Page() {
  return <Suspense><Orders /></Suspense>;
}
