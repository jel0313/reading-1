/**
 * Next.js の設定。
 *
 * 【rewrites（リバースプロキシ）】
 * ブラウザは http://localhost:3000/api/... を呼ぶだけ。Next.js サーバーがそれを
 * バックエンド（http://localhost:8000/api/...）へ転送する。
 * → ブラウザから見ると「同じオリジン」なので、
 *   - CORS の設定が不要になる
 *   - リフレッシュトークンの Cookie (SameSite=Strict) がそのまま使える
 *
 * 【セキュリティヘッダー】
 * バックエンドと同じく、フロントの HTML にもセキュリティヘッダーを付ける。
 */
import type { NextConfig } from "next";

const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";
const isDev = process.env.NODE_ENV !== "production";

// 開発サーバー（ホットリロード）は eval を使うので、開発時だけ緩める
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: http://localhost:9000",
  `connect-src 'self' ${process.env.NEXT_PUBLIC_WS_URL ?? ""}`, // fetch / WebSocket の接続先を限定
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

const nextConfig: NextConfig = {
  poweredByHeader: false, // "X-Powered-By: Next.js" を出さない
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` },
      { source: "/uploads/:path*", destination: `${BACKEND_URL}/uploads/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: csp },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "geolocation=(), camera=(), microphone=()" },
        ],
      },
    ];
  },
};

export default nextConfig;
