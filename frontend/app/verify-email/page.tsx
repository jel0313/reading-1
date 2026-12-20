"use client";
import { TokenAction } from "@/components/TokenAction";

export default function Page() {
  return <TokenAction path="/auth/verify-email" title="メールアドレスの確認" />;
}
