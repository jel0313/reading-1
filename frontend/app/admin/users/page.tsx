"use client";
import { useEffect, useState } from "react";
import { api, type OffsetPage, type User } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { dt } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";

export default function AdminUsers() {
  const { user: me } = useAuth();
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<OffsetPage<User> | null>(null);
  const { error, run } = useAction();
  const load = async () => setPage(await api<OffsetPage<User>>("/admin/users", { query: { q, offset, limit: 20 } }));

  useEffect(() => {
    run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [offset]);

  const patch = (id: number, body: object) => run(async () => { await api(`/admin/users/${id}`, { method: "PATCH", body }); await load(); });
  return (
    <>
      <ErrorMessage error={error} />
      <form className="row" onSubmit={(e) => { e.preventDefault(); setOffset(0); run(load); }}>
        <input placeholder="メール・名前で検索" value={q} onChange={(e) => setQ(e.target.value)} /><button className="secondary">検索</button>
      </form>
      <table>
        <tbody>{page?.items.map((u) => (
          <tr key={u.id}>
            <td>{u.display_name}<div className="muted small">{u.email}</div></td>
            <td>{me?.role === "admin" && u.id !== me.id ? (
              <select value={u.role} onChange={(e) => patch(u.id, { role: e.target.value })}>
                <option value="customer">customer</option><option value="support">support</option><option value="admin">admin</option>
              </select>) : u.role}</td>
            <td>{u.mfa_enabled && <span className="badge">2FA</span>} {u.status === "suspended" && <span className="badge st-cancelled">停止中</span>}</td>
            <td className="small">{dt(u.created_at)}</td>
            <td>{me?.role === "admin" && u.id !== me.id && (
              <button className="link" onClick={() => patch(u.id, { status: u.status === "active" ? "suspended" : "active" })}>{u.status === "active" ? "停止" : "再開"}</button>)}</td>
          </tr>
        ))}</tbody>
      </table>
      {page && (
        <div className="row center">
          <button className="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>前へ</button>
          <span>{offset + 1}–{Math.min(offset + 20, page.total)} / {page.total}</span>
          <button className="secondary" disabled={offset + 20 >= page.total} onClick={() => setOffset(offset + 20)}>次へ</button>
        </div>
      )}
    </>
  );
}
