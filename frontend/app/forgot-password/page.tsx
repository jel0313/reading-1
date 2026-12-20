"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { ErrorMessage, useAction } from "@/components/ui";

export default function Page() {
  const [email, setEmail] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const { error, run } = useAction();
  return (
    <div className="card narrow">
      <h1>パスワードの再設定</h1>
      <ErrorMessage error={error} />
      {msg ? <div className="alert info">{msg}</div> : (
        <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => setMsg((await api<{ message: string }>("/auth/forgot-password", { method: "POST", body: { email } })).message)); }}>
          <label>登録したメールアドレス<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
          <button>再設定メールを送る</button>
        </form>
      )}
    </div>
  );
}
