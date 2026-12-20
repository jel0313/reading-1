"use client";
/** OAuth の戻り先。URL の code と state を API に渡してログインを完了する。 */
import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api, type TokenOut } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { ErrorMessage } from "@/components/ui";

function Callback() {
  const params = useSearchParams();
  const router = useRouter();
  const { completeLogin } = useAuth();
  const [error, setError] = useState<unknown>(null);
  const sent = useRef(false); // React の StrictMode で 2 回実行されても、code は 1 回しか使えないので 1 回だけ送る
  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    api<TokenOut>("/auth/oauth/mock/callback", { method: "POST", body: { code: params.get("code"), state: params.get("state") } })
      .then(async (t) => {
        if (t.mfa_required) return router.push("/login");
        await completeLogin(t.access_token!);
        router.push("/");
      })
      .catch(setError);
  }, [params, router, completeLogin]);
  return <div className="card narrow"><h1>ログイン中…</h1><ErrorMessage error={error} /></div>;
}

export default function Page() {
  return <Suspense><Callback /></Suspense>;
}
