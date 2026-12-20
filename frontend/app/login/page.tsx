"use client";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { useAuth } from "@/lib/auth-context";
import { ErrorMessage } from "@/components/ErrorMessage";

function LoginForm() {
  const { login } = useAuth();
  const router = useRouter();
  const expired = useSearchParams().get("expired");
  const [email, setEmail] = useState("alice@example.com");
  const [password, setPassword] = useState("Password123");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      router.push("/projects");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card narrow">
      <h1>ログイン</h1>
      {expired && <div className="info">セッションの有効期限が切れました。再度ログインしてください。</div>}
      <ErrorMessage error={error} />
      <form onSubmit={onSubmit}>
        <label>メールアドレス<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" /></label>
        <label>パスワード<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" /></label>
        <button disabled={busy}>{busy ? "送信中…" : "ログイン"}</button>
      </form>
      <p className="muted">サンプル: alice@example.com / bob@example.com / admin@example.com（Password123）</p>
      <p><Link href="/register">新規登録はこちら</Link></p>
    </div>
  );
}

export default function LoginPage() {
  // useSearchParams を使うコンポーネントは Suspense で囲む（Next.js の要件）
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}
