"use client";
/**
 * ログイン。POST /auth/login にフォーム形式で送る。
 * 成功: 200 + アクセストークン（JSON）+ リフレッシュトークン（httpOnly Cookie）
 * 失敗: 401 AUTH_INVALID_CREDENTIALS / 423 AUTH_ACCOUNT_LOCKED（連続失敗でロック）/ 429（試行回数の制限）
 */
import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth-context";
import { ErrorMessage, useAction } from "@/components/ui";

function LoginForm() {
  const { login, user } = useAuth();
  const router = useRouter();
  const expired = useSearchParams().get("expired");
  const [email, setEmail] = useState("operator@example.com");
  const [password, setPassword] = useState("");
  const { error, busy, run } = useAction();

  useEffect(() => {
    if (user) router.replace("/");
  }, [user, router]);

  return (
    <div className="card narrow">
      <h1>NOC Console ログイン</h1>
      {expired && <div className="alert info">セッションの有効期限が切れました。もう一度ログインしてください。</div>}
      <form className="stack" onSubmit={(e) => { e.preventDefault(); run(() => login(email, password)); }}>
        <label>メールアドレス<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required /></label>
        <label>パスワード<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required /></label>
        <ErrorMessage error={error} />
        <button disabled={busy}>{busy ? "確認中…" : "ログイン"}</button>
      </form>
      <p className="muted small">
        シードの利用者: admin / engineer / operator / viewer @example.com（パスワードは README を参照）。
        ロールによって使える操作が変わります。
      </p>
    </div>
  );
}

export default function LoginPage() {
  return <Suspense><LoginForm /></Suspense>;
}
