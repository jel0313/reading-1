"use client";
/** アカウント設定: プロフィール / 住所録 / パスワード / 2段階認証 / ログイン中の端末 */
import { useCallback, useEffect, useState } from "react";
import { api, type Address } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { dt } from "@/lib/format";
import { ErrorMessage, useAction } from "@/components/ui";

type Session = { id: string; user_agent: string | null; ip_address: string | null; last_used_at: string; current: boolean };
const EMPTY_ADDR = { name: "", postal_code: "", prefecture: "", city: "", line1: "", line2: "", phone: "", is_default: false };

export default function Account() {
  const user = useRequireAuth();
  const { reload } = useAuth();
  const [addresses, setAddresses] = useState<Address[]>([]);
  const [addr, setAddr] = useState(EMPTY_ADDR);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [mfa, setMfa] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState<string[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const { error, run } = useAction();

  const load = useCallback(async () => {
    const [a, s] = await Promise.all([api<Address[]>("/users/me/addresses"), api<Session[]>("/auth/sessions")]);
    setAddresses(a);
    setSessions(s);
  }, []);

  useEffect(() => {
    if (user) run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, load]);

  if (!user) return null;
  return (
    <>
      <h1>アカウント</h1>
      <ErrorMessage error={error} />
      {msg && <div className="alert info">{msg}</div>}
      <section className="card">
        <h3>プロフィール</h3>
        <p>{user.email} {user.email_verified_at ? <span className="badge st-paid">確認済み</span> : <span className="badge st-pending_payment">未確認</span>}</p>
        <p className="muted small">役割: {user.role}</p>
      </section>

      <section className="card">
        <h3>住所録</h3>
        <ul>
          {addresses.map((a) => (
            <li key={a.id}>
              {a.is_default && <span className="badge">既定</span>} {a.name} 〒{a.postal_code} {a.prefecture}{a.city}{a.line1}
              {!a.is_default && <button className="link" onClick={() => run(async () => { await api(`/users/me/addresses/${a.id}`, { method: "PATCH", body: { is_default: true } }); await load(); })}>既定にする</button>}
              <button className="link" onClick={() => run(async () => { await api(`/users/me/addresses/${a.id}`, { method: "DELETE" }); await load(); })}>削除</button>
            </li>
          ))}
        </ul>
        <form className="grid-form" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/users/me/addresses", { method: "POST", body: addr }); setAddr(EMPTY_ADDR); await load(); }); }}>
          {(["name", "postal_code", "prefecture", "city", "line1", "line2", "phone"] as const).map((k) => (
            <input key={k} placeholder={{ name: "氏名", postal_code: "郵便番号 123-4567", prefecture: "都道府県", city: "市区町村", line1: "番地", line2: "建物名", phone: "電話 03-1234-5678" }[k]}
              value={addr[k]} onChange={(e) => setAddr({ ...addr, [k]: e.target.value })} required={k !== "line2"} />
          ))}
          <button>住所を追加</button>
        </form>
      </section>

      <section className="card">
        <h3>パスワード変更</h3>
        <form className="row" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/auth/password", { method: "PUT", body: pw }); setMsg("パスワードを変更しました。他の端末はログアウトされました。"); setPw({ current_password: "", new_password: "" }); }); }}>
          <input type="password" placeholder="現在のパスワード" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} />
          <input type="password" placeholder="新しいパスワード" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} />
          <button>変更</button>
        </form>
      </section>

      <section className="card">
        <h3>2段階認証（TOTP）</h3>
        {user.mfa_enabled ? <p><span className="badge st-paid">有効</span></p> : !mfa ? (
          <button onClick={() => run(async () => setMfa(await api("/auth/mfa/setup", { method: "POST" })))}>セットアップを開始</button>
        ) : (
          <div className="stack">
            <p>Google Authenticator などの認証アプリに、次の秘密鍵を登録してください（実アプリでは QR コードで表示します）。</p>
            <code className="secret">{mfa.secret}</code>
            <code className="small muted">{mfa.otpauth_uri}</code>
            <form className="row" onSubmit={(e) => { e.preventDefault(); run(async () => { setRecovery((await api<{ recovery_codes: string[] }>("/auth/mfa/enable", { method: "POST", body: { code } })).recovery_codes); await reload(); }); }}>
              <input placeholder="6桁のコード" value={code} onChange={(e) => setCode(e.target.value)} />
              <button>有効にする</button>
            </form>
          </div>
        )}
        {recovery && (
          <div className="alert info">
            <strong>リカバリーコード（この画面でしか表示されません。安全な場所に保管してください）</strong>
            <pre>{recovery.join("\n")}</pre>
          </div>
        )}
      </section>

      <section className="card">
        <h3>ログイン中の端末</h3>
        <table>
          <tbody>
            {sessions.map((s) => (
              <tr key={s.id}>
                <td className="small">{s.user_agent?.slice(0, 60) ?? "-"}</td><td>{s.ip_address}</td><td>{dt(s.last_used_at)}</td>
                <td>{s.current ? <span className="badge">この端末</span> : <button className="link" onClick={() => run(async () => { await api(`/auth/sessions/${s.id}`, { method: "DELETE" }); await load(); })}>ログアウトさせる</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}
