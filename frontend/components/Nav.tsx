"use client";
import Link from "next/link";
import { useAuth } from "@/lib/auth-context";

export function Nav() {
  const { user, logout } = useAuth();
  return (
    <header className="nav">
      <Link href="/projects" className="brand">TaskBoard</Link>
      <div className="nav-right">
        {user ? (
          <>
            <span>
              {user.display_name}
              {user.role === "admin" && <span className="badge">admin</span>}
            </span>
            <button className="link" onClick={logout}>ログアウト</button>
          </>
        ) : (
          <>
            <Link href="/login">ログイン</Link>
            <Link href="/register">新規登録</Link>
          </>
        )}
      </div>
    </header>
  );
}
