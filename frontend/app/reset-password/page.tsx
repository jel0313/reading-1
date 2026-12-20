"use client";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { ErrorMessage, useAction } from "@/components/ui";

function Form() {
  const token = useSearchParams().get("token") ?? "";
  const [pw, setPw] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const { error, run } = useAction();
  return (
    <div className="card narrow">
      <h1>新しいパスワード</h1>
      <ErrorMessage error={error} />
      {msg ? <div className="alert info">{msg} <a href="/login">ログインへ</a></div> : (
        <form className="stack" onSubmit={(e) => { e.preventDefault(); run(async () => setMsg((await api<{ message: string }>("/auth/reset-password", { method: "POST", body: { token, new_password: pw } })).message)); }}>
          <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" required />
          <button>変更する</button>
        </form>
      )}
    </div>
  );
}

export default function Page() {
  return <Suspense><Form /></Suspense>;
}
