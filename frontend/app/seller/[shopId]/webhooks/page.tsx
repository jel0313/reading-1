"use client";
/** Webhook 設定。作成時に表示される secret で、受信側は X-Webhook-Signature を検証する。 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { dt } from "@/lib/format";
import { useShop } from "@/lib/shop-context";
import { ErrorMessage, useAction } from "@/components/ui";

type Endpoint = { id: number; url: string; events: string[]; is_active: boolean; failure_count: number };
type Delivery = { id: number; event_type: string; status: string; attempts: number; last_status_code: number | null; last_error: string | null; created_at: string };
const EVENTS = ["order.created", "order.paid", "order.shipped", "order.cancelled", "order.refunded", "inventory.low_stock", "product.updated"];

export default function Webhooks() {
  const shop = useShop();
  const [list, setList] = useState<Endpoint[]>([]);
  const [url, setUrl] = useState("https://");
  const [events, setEvents] = useState<string[]>(["order.paid"]);
  const [secret, setSecret] = useState<string | null>(null);
  const [deliveries, setDeliveries] = useState<{ id: number; items: Delivery[] } | null>(null);
  const { error, run } = useAction();
  const base = `/shops/${shop.id}/webhooks`;
  const load = async () => setList(await api<Endpoint[]>(base));

  useEffect(() => {
    run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shop.id]);

  return (
    <>
      <ErrorMessage error={error} />
      {secret && <div className="alert info">署名用シークレット（この 1 回だけ表示）: <code>{secret}</code></div>}
      <section className="card stack">
        <h3>送信先を追加</h3>
        <input value={url} onChange={(e) => setUrl(e.target.value)} />
        <div className="row">{EVENTS.map((ev) => (
          <label key={ev} className="check"><input type="checkbox" checked={events.includes(ev)} onChange={(e) => setEvents(e.target.checked ? [...events, ev] : events.filter((x) => x !== ev))} />{ev}</label>
        ))}</div>
        <button onClick={() => run(async () => { setSecret((await api<{ secret: string }>(base, { method: "POST", body: { url, events } })).secret); await load(); })}>追加</button>
        <p className="muted small">社内ネットワーク・localhost などのアドレスは SSRF 対策のため指定できません。</p>
      </section>
      <table>
        <tbody>{list.map((ep) => (
          <tr key={ep.id}>
            <td>{ep.url}<div className="muted small">{ep.events.join(", ")}</div></td>
            <td>{ep.is_active ? <span className="badge st-paid">有効</span> : <span className="badge st-cancelled">停止</span>} 連続失敗 {ep.failure_count}</td>
            <td className="row">
              <button className="link" onClick={() => run(async () => { await api(`${base}/${ep.id}/test`, { method: "POST" }); })}>テスト送信</button>
              <button className="link" onClick={() => run(async () => setDeliveries({ id: ep.id, items: await api<Delivery[]>(`${base}/${ep.id}/deliveries`) }))}>送信履歴</button>
              <button className="link" onClick={() => run(async () => { await api(`${base}/${ep.id}`, { method: "PATCH", body: { is_active: !ep.is_active } }); await load(); })}>{ep.is_active ? "停止" : "再開"}</button>
              <button className="link" onClick={() => run(async () => { await api(`${base}/${ep.id}`, { method: "DELETE" }); await load(); })}>削除</button>
            </td>
          </tr>
        ))}</tbody>
      </table>
      {deliveries && (
        <section className="card">
          <h3>送信履歴</h3>
          <table><tbody>{deliveries.items.map((d) => (
            <tr key={d.id}><td>{d.event_type}</td><td><span className="badge">{d.status}</span></td><td>試行 {d.attempts}</td>
              <td>{d.last_status_code ?? "-"}</td><td className="small">{d.last_error}</td><td className="small">{dt(d.created_at)}</td></tr>
          ))}</tbody></table>
        </section>
      )}
    </>
  );
}
