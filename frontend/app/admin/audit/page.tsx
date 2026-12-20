"use client";
import { useEffect, useState } from "react";
import { api, type CursorPage } from "@/lib/api";
import { dt } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";

type Log = { id: number; actor_id: number | null; actor_type: string; shop_id: number | null; action: string; target_type: string | null; target_id: string | null; ip_address: string | null; request_id: string | null; detail: Record<string, unknown>; created_at: string };

export default function Audit() {
  const [action, setAction] = useState("");
  const [items, setItems] = useState<Log[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const { error, run } = useAction();
  const load = async (next: string | null) => {
    const r = await api<CursorPage<Log>>("/admin/audit-logs", { query: { action, cursor: next } });
    setItems((p) => (next ? [...p, ...r.items] : r.items));
    setCursor(r.next_cursor);
  };

  useEffect(() => {
    run(() => load(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <>
      <ErrorMessage error={error} />
      <form className="row" onSubmit={(e) => { e.preventDefault(); run(() => load(null)); }}>
        <input placeholder="action の前方一致（例: auth. / order.）" value={action} onChange={(e) => setAction(e.target.value)} /><button className="secondary">絞り込み</button>
      </form>
      <table className="small">
        <thead><tr><th>日時</th><th>操作</th><th>実行者</th><th>対象</th><th>IP</th><th>request_id</th></tr></thead>
        <tbody>{items.map((l) => (
          <tr key={l.id}><td>{dt(l.created_at)}</td><td><code>{l.action}</code></td><td>{l.actor_type}:{l.actor_id ?? "-"}</td>
            <td>{l.target_type ? `${l.target_type}:${l.target_id}` : "-"}{l.shop_id ? ` (shop ${l.shop_id})` : ""}</td><td>{l.ip_address}</td><td><code>{l.request_id?.slice(0, 8)}</code></td></tr>
        ))}</tbody>
      </table>
      {cursor && <button className="secondary" onClick={() => run(() => load(cursor))}>もっと見る</button>}
    </>
  );
}
