"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { dt } from "@/lib/format";
import { useShop } from "@/lib/shop-context";
import { ErrorMessage, useAction } from "@/components/ui";

type Key = { id: number; name: string; prefix: string; scopes: string[]; last_used_at: string | null; revoked_at: string | null; created_at: string };
const SCOPES = ["product:read", "product:write", "inventory:write", "order:read", "order:fulfill"];

export default function ApiKeys() {
  const shop = useShop();
  const [list, setList] = useState<Key[]>([]);
  const [name, setName] = useState("在庫連携");
  const [scopes, setScopes] = useState<string[]>(["inventory:write"]);
  const [created, setCreated] = useState<string | null>(null);
  const { error, run } = useAction();
  const base = `/shops/${shop.id}/api-keys`;
  const load = async () => setList(await api<Key[]>(base));

  useEffect(() => {
    run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base]);

  return (
    <>
      <ErrorMessage error={error} />
      {created && (
        <div className="alert info">
          API キー（この 1 回だけ表示。サーバーにはハッシュしか残りません）: <code>{created}</code>
          <pre className="small">{`curl -X PUT ${typeof location !== "undefined" ? location.origin : ""}/api/v1/shops/${shop.id}/inventory \\\n  -H "X-API-Key: ${created}" -H "Content-Type: application/json" \\\n  -d '{"items":[{"sku":"SKU-1","on_hand":100}]}'`}</pre>
        </div>
      )}
      <section className="card stack">
        <h3>API キーを発行</h3>
        <input value={name} onChange={(e) => setName(e.target.value)} />
        <div className="row">{SCOPES.map((s) => (
          <label key={s} className="check"><input type="checkbox" checked={scopes.includes(s)} onChange={(e) => setScopes(e.target.checked ? [...scopes, s] : scopes.filter((x) => x !== s))} />{s}</label>
        ))}</div>
        <button onClick={() => run(async () => { setCreated((await api<{ key: string }>(base, { method: "POST", body: { name, scopes } })).key); await load(); })}>発行</button>
        <p className="muted small">必要な権限(scope)だけを付ける「最小権限の原則」で発行してください。返金などの危険な操作はキーには付与できません。</p>
      </section>
      <table>
        <tbody>{list.map((k) => (
          <tr key={k.id} className={k.revoked_at ? "muted" : ""}>
            <td>{k.name}<div className="small"><code>sk_{k.prefix}_…</code></div></td><td className="small">{k.scopes.join(", ")}</td>
            <td className="small">最終利用 {dt(k.last_used_at)}</td>
            <td>{k.revoked_at ? "失効済み" : <button className="link" onClick={() => run(async () => { await api(`${base}/${k.id}`, { method: "DELETE" }); await load(); })}>失効させる</button>}</td>
          </tr>
        ))}</tbody>
      </table>
    </>
  );
}
