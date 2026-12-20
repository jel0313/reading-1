"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api, type Notification } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { useNotifications } from "@/lib/notifications";
import { dt } from "@/lib/format";
import { Empty, ErrorMessage, useAction } from "@/components/ui";

type Page = { items: Notification[]; next_cursor: string | null; unread_count: number };

function linkFor(n: Notification): string | null {
  const d = n.data as Record<string, number>;
  if (d.shop_id && d.order_id) return `/seller/${d.shop_id}/orders?order=${d.order_id}`;
  if (d.order_id) return `/orders/${d.order_id}`;
  if (d.shop_id) return `/seller/${d.shop_id}`;
  return null;
}

export default function Notifications() {
  const user = useRequireAuth();
  const { latest, refresh } = useNotifications();
  const [page, setPage] = useState<Page | null>(null);
  const { error, run } = useAction();

  const load = useCallback(async () => setPage(await api<Page>("/notifications", { query: { limit: 50 } })), []);
  useEffect(() => {
    if (user) run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, latest, load]);

  if (!user) return null;
  return (
    <>
      <div className="row between">
        <h1>通知</h1>
        <button className="secondary" onClick={() => run(async () => { await api("/notifications/read-all", { method: "POST" }); await load(); await refresh(); })}>すべて既読にする</button>
      </div>
      <ErrorMessage error={error} />
      <ul className="notes">
        {page?.items.map((n) => {
          const href = linkFor(n);
          return (
            <li key={n.id} className={n.read_at ? "" : "unread"}>
              <div>{href ? <Link href={href}>{n.title}</Link> : n.title} <span className="muted small">{dt(n.created_at)}</span></div>
              <div className="small">{n.body}</div>
            </li>
          );
        })}
      </ul>
      {page?.items.length === 0 && <Empty>通知はありません。</Empty>}
    </>
  );
}
