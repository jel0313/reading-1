"use client";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api, type Order } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { useNotifications } from "@/lib/notifications";
import { ErrorMessage, useAction } from "@/components/ui";
import { OrderView } from "@/components/OrderView";

export default function OrderPage() {
  const user = useRequireAuth();
  const id = useParams<{ id: string }>().id;
  const { latest } = useNotifications();
  const [order, setOrder] = useState<Order | null>(null);
  const { error, run, busy } = useAction();

  useEffect(() => {
    if (user) run(async () => setOrder(await api<Order>(`/orders/${id}`)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, id, latest]);

  if (!order) return <ErrorMessage error={error} />;
  return (
    <>
      <ErrorMessage error={error} />
      <OrderView order={order} />
      {["pending_payment", "paid"].includes(order.status) && (
        <button className="danger" disabled={busy} onClick={() => confirm("この注文をキャンセルしますか？（支払い済みの場合は返金されます）") &&
          run(async () => setOrder(await api<Order>(`/orders/${id}/cancel`, { method: "POST", body: { reason: "購入者によるキャンセル" } })))}>
          注文をキャンセル
        </button>
      )}
    </>
  );
}
