"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { ErrorMessage, useAction } from "@/components/ui";

export default function Register() {
  const [form, setForm] = useState({ email: "", password: "", display_name: "" });
  const [done, setDone] = useState(false);
  const { error, run, busy } = useAction();

  if (done) return (
    <div className="card narrow">
      <h1>確認メールを送信しました</h1>
      <p>メール内のリンクを開いて登録を完了してください。開発環境では Mailpit（http://localhost:8025）でメールを確認できます。</p>
    </div>
  );
  return (
    <div className="card narrow">
      <h1>新規登録</h1>
      <ErrorMessage error={error} />
      <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => { await api("/auth/register", { method: "POST", body: form }); setDone(true); }); }}>
        <label>表示名<input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} required /></label>
        <label>メールアドレス<input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required /></label>
        <label>パスワード（10文字以上・英字と数字を含む）
          <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="new-password" required /></label>
        <button disabled={busy}>登録する</button>
      </form>
    </div>
  );
}
