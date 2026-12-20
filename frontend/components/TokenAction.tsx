"use client";
/** URL の ?token= を読んで API に送るページ（メール認証など）の共通部品。 */
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { ErrorMessage } from "./ui";

function Inner({ path, title }: { path: string; title: string }) {
  const token = useSearchParams().get("token");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (token) api<{ message: string }>(path, { method: "POST", body: { token } }).then((r) => setMsg(r.message)).catch(setError);
  }, [token, path]);
  return (
    <div className="card narrow">
      <h1>{title}</h1>
      <ErrorMessage error={error} />
      {msg && <div className="alert info">{msg} <a href="/login">ログインへ</a></div>}
    </div>
  );
}

export function TokenAction(props: { path: string; title: string }) {
  return <Suspense><Inner {...props} /></Suspense>;
}
