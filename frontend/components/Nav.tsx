"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/lib/auth-context";

const ROLE: Record<string, string> = { viewer: "閲覧", operator: "監視オペレーター", engineer: "設備担当", admin: "管理者" };

export function Nav() {
  const { user, logout, can } = useAuth();
  const path = usePathname();
  if (!user) return null;
  const items: [string, string, boolean][] = [
    ["/", "ダッシュボード", true],
    ["/alarms", "アラーム", true],
    ["/topology", "トポロジー", true],
    ["/nodes", "ノード", true],
    ["/links", "リンク", true],
    ["/masks", "障害マスク", true],
    ["/facilities", "エリア・局舎", true],
    ["/admin", "管理", can("user:manage") || can("threshold:write")],
  ];
  return (
    <header className="nav">
      <Link href="/" className="brand">NOC Console<small>学習用ネットワーク監視</small></Link>
      <nav className="nav-links">
        {items.filter(([, , show]) => show).map(([href, label]) => (
          <Link key={href} href={href} className={(href === "/" ? path === "/" : path.startsWith(href)) ? "active" : ""}>{label}</Link>
        ))}
        <span className="who">{user.display_name}（{ROLE[user.role]}）</span>
        <button className="secondary small" onClick={logout}>ログアウト</button>
      </nav>
    </header>
  );
}
