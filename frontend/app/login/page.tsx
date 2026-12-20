"use client";
/**
 * ログイン画面。2段階に分かれる:
 *   ① メール＋パスワード → 2FA 無効ならログイン完了
 *   ② 2FA 有効なら mfa_token が返る → 認証アプリの 6 桁コード（またはリカバリーコード）を入力
 */
import { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { api, type TokenOut } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { ErrorMessage, useAction } from "@/components/ui";

function LoginForm() {
  const { login, completeLogin } = useAuth();
  const router = useRouter();
  const expired = useSearchParams().get("expired");
  const [email, setEmail] = useState("carol@example.com");
  const [password, setPassword] = useState("Password123");
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const { error, run, busy } = useAction();

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      const r = await login(email, password);
      if (r.mfaToken) setMfaToken(r.mfaToken);
      else router.push("/");
    });
  };

  const submitMfa = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      const t = await api<TokenOut>("/auth/login/mfa", { method: "POST", body: { mfa_token: mfaToken, code } });
      await completeLogin(t.access_token!);
      router.push("/");
    });
  };

  const oauth = () => run(async () => {
    const r = await api<{ authorize_url: string }>("/auth/oauth/mock/start", { query: { redirect_uri: `${location.origin}/oauth/callback` } });
    window.location.href = r.authorize_url;
  });

  return (
    <div className="card narrow">
      <h1>ログイン</h1>
      {expired && <div className="alert info">セッションの有効期限が切れました。もう一度ログインしてください。</div>}
      <ErrorMessage error={error} />
      {!mfaToken ? (
        <>
          <form className="stack" onSubmit={submit}>
            <label>メールアドレス<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required /></label>
            <label>パスワード<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required /></label>
            <button disabled={busy}>ログイン</button>
          </form>
          <button className="secondary wide" onClick={oauth}>モック Google でログイン（OAuth + PKCE）</button>
          <p className="muted small">サンプル: carol（購入者）/ alice・bob（出店者）/ admin（管理者）@example.com、パスワード Password123</p>
          <p><Link href="/forgot-password">パスワードを忘れた</Link> ・ <Link href="/register">新規登録</Link></p>
        </>
      ) : (
        <form className="stack" onSubmit={submitMfa}>
          <p>認証アプリに表示されている 6 桁のコード、またはリカバリーコードを入力してください。</p>
          <input value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" inputMode="numeric" autoFocus required />
          <button disabled={busy}>確認</button>
        </form>
      )}
    </div>
  );
}

export default function Page() {
  return <Suspense><LoginForm /></Suspense>;
}
