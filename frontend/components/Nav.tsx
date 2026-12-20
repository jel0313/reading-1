"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth-context";
import { useNotifications } from "@/lib/notifications";

export function Nav() {
  const { user, logout } = useAuth();
  const { unread, latest, connected } = useNotifications();
  const [toast, setToast] = useState<string | null>(null);

  // 新しい通知が WebSocket で届いたらトーストを数秒表示
  useEffect(() => {
    if (!latest) return;
    setToast(latest.title);
    const t = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(t);
  }, [latest]);

  return (
    <header className="nav">
      <Link href="/" className="brand">Marketplace</Link>
      <nav className="nav-links">
        {user ? (
          <>
            <Link href="/cart">カート</Link>
            <Link href="/orders">注文履歴</Link>
            <Link href="/seller">出店者</Link>
            {(user.role === "admin" || user.role === "support") && <Link href="/admin">管理</Link>}
            <Link href="/notifications" className="bell" title={connected ? "リアルタイム接続中" : "未接続"}>
              通知{unread > 0 && <span className="count">{unread}</span>}
              <span className={connected ? "dot on" : "dot"} />
            </Link>
            <Link href="/account">{user.display_name}</Link>
            <button className="link" onClick={logout}>ログアウト</button>
          </>
        ) : (
          <>
            <Link href="/login">ログイン</Link>
            <Link href="/register" className="btn small">新規登録</Link>
          </>
        )}
      </nav>
      {toast && <div className="toast" role="status">🔔 {toast}</div>}
    </header>
  );
}
