"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { User } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";

const ROLES: User["role"][] = ["admin", "support"]; // 毎回新しい配列を作らないよう外に出す
const TABS = [
  { href: "/admin", label: "ダッシュボード" }, { href: "/admin/shops", label: "出店審査" }, { href: "/admin/users", label: "ユーザー" },
  { href: "/admin/audit", label: "監査ログ" }, { href: "/admin/system", label: "フラグ・ジョブ" },
];

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const user = useRequireAuth(ROLES);
  const path = usePathname();
  if (!user) return null;
  return (
    <>
      <h1>管理画面 <span className="badge">{user.role}</span></h1>
      <nav className="tabs">{TABS.map((t) => <Link key={t.href} href={t.href} className={path === t.href ? "active" : ""}>{t.label}</Link>)}</nav>
      {children}
    </>
  );
}
