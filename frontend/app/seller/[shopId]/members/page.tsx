"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useShop } from "@/lib/shop-context";
import { ErrorMessage, useAction } from "@/components/ui";

type Member = { user_id: number; email: string; display_name: string; role: string };
const ROLE_LABEL: Record<string, string> = { owner: "オーナー（全権限）", manager: "マネージャー（メンバー・APIキー以外）", staff: "スタッフ（商品・在庫・発送）" };

export default function Members() {
  const shop = useShop();
  const canManage = shop.my_permissions?.includes("member:manage");
  const [list, setList] = useState<Member[]>([]);
  const [f, setF] = useState({ email: "", role: "staff" });
  const { error, run } = useAction();
  const base = `/shops/${shop.id}/members`;

  useEffect(() => {
    run(async () => setList(await api<Member[]>(base)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base]);

  return (
    <>
      <ErrorMessage error={error} />
      <table>
        <tbody>{list.map((m) => (
          <tr key={m.user_id}><td>{m.display_name}<div className="muted small">{m.email}</div></td>
            <td>{canManage && m.role !== "owner" ? (
              <select value={m.role} onChange={(e) => run(async () => setList(await api<Member[]>(`${base}/${m.user_id}`, { method: "PATCH", body: { role: e.target.value } })))}>
                <option value="manager">{ROLE_LABEL.manager}</option><option value="staff">{ROLE_LABEL.staff}</option>
              </select>) : ROLE_LABEL[m.role]}</td>
            <td>{canManage && m.role !== "owner" && <button className="link" onClick={() => run(async () => { await api(`${base}/${m.user_id}`, { method: "DELETE" }); setList(await api<Member[]>(base)); })}>外す</button>}</td></tr>
        ))}</tbody>
      </table>
      {canManage && (
        <form className="row card" onSubmit={(e) => { e.preventDefault(); run(async () => { setList(await api<Member[]>(base, { method: "POST", body: f })); setF({ ...f, email: "" }); }); }}>
          <input type="email" placeholder="追加するユーザーのメール" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} required />
          <select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}><option value="staff">スタッフ</option><option value="manager">マネージャー</option></select>
          <button>追加</button>
        </form>
      )}
    </>
  );
}
