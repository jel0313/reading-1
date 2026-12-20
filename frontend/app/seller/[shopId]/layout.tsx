"use client";
/**
 * 出店者画面の共通レイアウト。
 * ショップ情報（自分の役割・権限）を読み込み、権限があるタブだけを表示する。
 * ※ 画面でタブを隠すのは「使いやすさ」のため。本当の権限チェックは必ずサーバー側（shop_perm）で行う。
 */
import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, usePathname } from "next/navigation";
import { api, type Shop } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { SHOP_STATUS } from "@/lib/format";
import { ShopCtx } from "@/lib/shop-context";
import { ErrorMessage } from "@/components/ui";

const TABS = [
  { href: "", label: "売上", perm: "analytics:read" },
  { href: "/products", label: "商品", perm: "product:read" },
  { href: "/inventory", label: "在庫", perm: "product:read" },
  { href: "/orders", label: "注文", perm: "order:read" },
  { href: "/coupons", label: "クーポン", perm: "coupon:manage" },
  { href: "/webhooks", label: "Webhook", perm: "webhook:manage" },
  { href: "/members", label: "メンバー", perm: "product:read" },
  { href: "/api-keys", label: "API キー", perm: "apikey:manage" },
];

export default function SellerLayout({ children }: { children: React.ReactNode }) {
  const user = useRequireAuth();
  const shopId = useParams<{ shopId: string }>().shopId;
  const path = usePathname();
  const [shop, setShop] = useState<Shop | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (user) api<Shop>(`/shops/${shopId}`).then(setShop).catch(setError);
  }, [user, shopId]);

  if (!shop) return <ErrorMessage error={error} />;
  const base = `/seller/${shopId}`;
  const perms = new Set(user?.role === "admin" ? TABS.map((t) => t.perm) : shop.my_permissions ?? []);
  return (
    <ShopCtx.Provider value={shop}>
      <div className="row between">
        <h1>{shop.name}</h1>
        <span className={`badge sh-${shop.status}`}>{SHOP_STATUS[shop.status]}</span>
      </div>
      {shop.status === "pending" && <div className="alert info">管理者の審査待ちです。承認されるまで商品はストアに表示されません。</div>}
      <nav className="tabs">
        {TABS.filter((t) => perms.has(t.perm)).map((t) => (
          <Link key={t.href} href={base + t.href} className={path === base + t.href ? "active" : ""}>{t.label}</Link>
        ))}
      </nav>
      {children}
    </ShopCtx.Provider>
  );
}
