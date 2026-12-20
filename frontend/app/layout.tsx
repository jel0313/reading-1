import type { Metadata } from "next";
import "./globals.css";
import { AuthProvider } from "@/lib/auth-context";
import { NotificationProvider } from "@/lib/notifications";
import { Nav } from "@/components/Nav";

export const metadata: Metadata = { title: "Marketplace", description: "FastAPI 学習用 EC マーケットプレイス" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ja">
      <body>
        <AuthProvider>
          <NotificationProvider>
            <Nav />
            <main className="container">{children}</main>
          </NotificationProvider>
        </AuthProvider>
      </body>
    </html>
  );
}
