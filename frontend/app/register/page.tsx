"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, type User } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { ErrorMessage } from "@/components/ErrorMessage";

export default function RegisterPage() {
  const { login } = useAuth();
  const router = useRouter();
  const [form, setForm] = useState({ email: "", password: "", display_name: "" });
  const [error, setError] = useState<unknown>(null);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api<User>("/api/auth/register", { method: "POST", body: form });
      await login(form.email, form.password);
      router.push("/projects");
    } catch (err) {
      setError(err);
    }
  }

  return (
    <div className="card narrow">
      <h1>新規登録</h1>
      <ErrorMessage error={error} />
      <form onSubmit={onSubmit}>
        <label>表示名<input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} required /></label>
        <label>メールアドレス<input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required /></label>
        <label>
          パスワード（10文字以上・英字と数字を含む）
          <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required autoComplete="new-password" />
        </label>
        <button>登録する</button>
      </form>
    </div>
  );
}
