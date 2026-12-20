/**
 * API クライアント（フロントエンドで一番大事なファイル）。
 *
 * - アクセストークン: メモリ（変数）に保持。localStorage には置かない（XSS で盗まれると永続的に悪用されるため）
 * - リフレッシュトークン: httpOnly Cookie（JS から読めない）。期限切れ時に自動で /auth/refresh を呼ぶ
 * - エラー: サーバーの {"error": {code, message, details, request_id}} を ApiError に変換。画面は err.code で分岐する
 * - 冪等キー: 注文確定などは newIdempotencyKey() で作ったキーを付けて送る
 */

export type ApiErrorBody = { code: string; message: string; details?: Array<Record<string, unknown>>; request_id: string };

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: Array<Record<string, unknown>>,
    public requestId?: string,
  ) {
    super(message);
  }
}

const BASE = "/api/v1";
let accessToken: string | null = null;
let refreshPromise: Promise<boolean> | null = null;
let onSessionExpired: (() => void) | null = null;

export const setAccessToken = (t: string | null) => (accessToken = t);
export const getAccessToken = () => accessToken;
export const setOnSessionExpired = (fn: () => void) => (onSessionExpired = fn);
export const newIdempotencyKey = () => crypto.randomUUID();

const CSRF = { "X-Requested-With": "XMLHttpRequest" };

async function toError(res: Response): Promise<ApiError> {
  try {
    const b = (await res.json()) as { error: ApiErrorBody };
    return new ApiError(res.status, b.error.code, b.error.message, b.error.details, b.error.request_id);
  } catch {
    return new ApiError(res.status, "NETWORK_ERROR", "サーバーと通信できませんでした。");
  }
}

/** 同時に複数の API が 401 になっても、refresh は 1 回だけ実行する */
export function refreshAccessToken(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const res = await fetch(`${BASE}/auth/refresh`, { method: "POST", headers: CSRF, credentials: "same-origin" });
        if (!res.ok) return false;
        accessToken = ((await res.json()) as { access_token: string }).access_token;
        return true;
      } catch {
        return false;
      } finally {
        setTimeout(() => (refreshPromise = null), 0);
      }
    })();
  }
  return refreshPromise;
}

type Opts = {
  method?: string;
  body?: unknown;
  form?: FormData;
  query?: Record<string, string | number | boolean | undefined | null>;
  headers?: Record<string, string>;
};

export async function api<T>(path: string, opts: Opts = {}, retried = false): Promise<T> {
  const url = new URL(BASE + path, window.location.origin);
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    if (v !== undefined && v !== null && v !== "" && v !== false) url.searchParams.set(k, String(v));
  }
  const headers: Record<string, string> = { ...CSRF, ...opts.headers };
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";

  let res: Response;
  try {
    res = await fetch(url, {
      method: opts.method ?? "GET",
      headers,
      body: opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "サーバーと通信できませんでした。");
  }
  if (res.ok) return (res.status === 204 ? undefined : await res.json()) as T;

  const err = await toError(res);
  if (res.status === 401 && !retried && ["AUTH_TOKEN_EXPIRED", "AUTH_NOT_AUTHENTICATED"].includes(err.code)) {
    if (await refreshAccessToken()) return api<T>(path, opts, true);
    onSessionExpired?.();
  }
  throw err;
}

/** CSV などファイルのダウンロード（Authorization ヘッダーが必要なので <a href> ではなく fetch で取る） */
export async function download(path: string, query: Record<string, string>, filename: string) {
  const url = new URL(BASE + path, window.location.origin);
  Object.entries(query).forEach(([k, v]) => url.searchParams.set(k, v));
  const res = await fetch(url, { headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {} });
  if (!res.ok) throw await toError(res);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await res.blob());
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

export type TokenOut = { access_token: string | null; expires_in: number | null; mfa_required: boolean; mfa_token: string | null };

export async function loginRequest(email: string, password: string): Promise<TokenOut> {
  const res = await fetch(`${BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ username: email, password }),
    credentials: "same-origin",
  });
  if (!res.ok) throw await toError(res);
  const t = (await res.json()) as TokenOut;
  if (t.access_token) accessToken = t.access_token;
  return t;
}

export async function logoutRequest() {
  await fetch(`${BASE}/auth/logout`, { method: "POST", headers: CSRF, credentials: "same-origin" });
  accessToken = null;
}

// ---------------------------------------------------------------- 型（backend の schemas と対応）
export type User = {
  id: number; email: string; display_name: string; role: "customer" | "support" | "admin";
  status: string; email_verified_at: string | null; mfa_enabled: boolean; created_at: string;
};
export type CursorPage<T> = { items: T[]; next_cursor: string | null };
export type OffsetPage<T> = { items: T[]; total: number; limit: number; offset: number };
export type Category = { id: number; name: string; slug: string; children: Category[] };
export type Variant = {
  id: number; sku: string; name: string; price: number; compare_at_price: number | null;
  attributes: Record<string, string>; is_active: boolean; available: number; on_hand: number | null; reserved: number | null;
};
export type ProductSummary = {
  id: number; shop_id: number; shop_name: string; name: string; min_price: number; rating_avg: string;
  rating_count: number; in_stock: boolean; thumbnail_url: string | null; created_at: string; status?: string;
};
export type ProductDetail = {
  id: number; shop_id: number; shop_name: string; shop_slug: string; category_id: number | null; name: string;
  description: string; status: "draft" | "published" | "archived"; min_price: number; rating_avg: string; rating_count: number;
  version: number; variants: Variant[]; images: { id: number; url: string; content_type: string; sort_order: number }[];
  created_at: string; updated_at: string;
};
export type SearchResult = CursorPage<ProductSummary> & {
  facets: { categories: { id: number; name: string; count: number }[]; price_min: number | null; price_max: number | null; total: number } | null;
};
export type CartLine = {
  variant_id: number; quantity: number; sku: string; variant_name: string; product_id: number; product_name: string;
  price: number; line_total: number; available: number; purchasable: boolean; warning: string | null;
};
export type Cart = { groups: { shop_id: number; shop_name: string; lines: CartLine[]; subtotal: number }[]; item_count: number; subtotal: number; has_problems: boolean };
export type Address = {
  id: number; name: string; postal_code: string; prefecture: string; city: string; line1: string; line2: string; phone: string; is_default: boolean;
};
export type OrderStatus = "pending_payment" | "paid" | "processing" | "shipped" | "delivered" | "cancelled" | "refunded";
export type OrderSummary = { id: number; order_number: string; shop_id: number; shop_name: string; status: OrderStatus; total: number; item_count: number; created_at: string };
export type Order = OrderSummary & {
  checkout_id: string; user_id: number; subtotal: number; discount: number; shipping_fee: number; tax: number;
  shipping_address: Record<string, string>; paid_at: string | null; shipped_at: string | null; delivered_at: string | null; cancelled_at: string | null;
  items: { id: number; product_id: number; product_name: string; variant_name: string; sku: string; unit_price: number; quantity: number; line_total: number }[];
  history: { from_status: string | null; to_status: string; note: string; created_at: string }[];
  shipment: { carrier: string; tracking_number: string; shipped_at: string; delivered_at: string | null } | null;
};
export type Checkout = { id: string; status: string; total_amount: number; expires_at: string; created_at: string; orders: Order[] };
export type Shop = {
  id: number; slug: string; name: string; description: string; status: "pending" | "active" | "suspended";
  owner_id: number; created_at: string; my_role: "owner" | "manager" | "staff" | null; my_permissions: string[] | null;
};
export type Notification = { id: number; type: string; title: string; body: string; data: Record<string, unknown>; read_at: string | null; created_at: string };
