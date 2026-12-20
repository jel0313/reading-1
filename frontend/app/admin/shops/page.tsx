"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { dt, SHOP_STATUS } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";

type ShopRow = { id: number; slug: string; name: string; status: string; owner_email: string; product_count: number; created_at: string };

export default function AdminShops() {
  const { user } = useAuth();
  const [status, setStatus] = useState("pending");
  const [rows, setRows] = useState<ShopRow[]>([]);
  const { error, run } = useAction();
  const load = async () => setRows(await api<ShopRow[]>("/admin/shops", { query: { status } }));

  useEffect(() => {
    run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  const set = (id: number, s: string) => run(async () => { await api(`/admin/shops/${id}/status`, { method: "POST", body: { status: s, reason: "" } }); await load(); });
  return (
    <>
      <ErrorMessage error={error} />
      <select value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">すべて</option>{Object.entries(SHOP_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
      <table>
        <tbody>{rows.map((s) => (
          <tr key={s.id}><td>{s.name}<div className="muted small">/{s.slug} ・ {s.owner_email}</div></td><td>{SHOP_STATUS[s.status]}</td>
            <td className="num">{s.product_count} 商品</td><td className="small">{dt(s.created_at)}</td>
            <td>{user?.role === "admin" && (s.status !== "active" ? <button onClick={() => set(s.id, "active")}>承認</button>
              : <button className="danger" onClick={() => set(s.id, "suspended")}>停止</button>)}</td></tr>
        ))}</tbody>
      </table>
    </>
  );
}
