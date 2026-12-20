/**
 * API クライアント。フロントエンドで一番大事なファイル。
 *
 * 【トークンの置き場所】
 * - アクセストークン: JavaScript の変数（メモリ）に置く。localStorage には置かない。
 *     → localStorage は XSS で盗まれると永続的に悪用される。メモリならタブを閉じれば消える。
 * - リフレッシュトークン: httpOnly Cookie（サーバーが Set-Cookie する）。JS からは触れない。
 *
 * 【自動リフレッシュの流れ】
 *   API 呼び出し → 401 AUTH_TOKEN_EXPIRED
 *     → POST /api/auth/refresh（Cookie が自動送信される）→ 新しいアクセストークン
 *     → 元のリクエストをもう一度送る
 *   同時に複数の API が 401 になっても、refresh は 1 回だけ実行する（refreshPromise で共有）。
 */

export type ApiErrorBody = {
  code: string;
  message: string;
  details?: Array<Record<string, unknown>>;
  request_id: string;
};

/** サーバーのエラーコードを保持する例外。画面側は err.code で分岐できる。 */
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

let accessToken: string | null = null;
let refreshPromise: Promise<boolean> | null = null;
let onSessionExpired: (() => void) | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export function setOnSessionExpired(fn: () => void) {
  onSessionExpired = fn;
}

// CSRF 対策用の独自ヘッダー（バックエンドの require_csrf_header と対応）
const CSRF_HEADER = { "X-Requested-With": "XMLHttpRequest" };

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { error: ApiErrorBody };
    return new ApiError(res.status, body.error.code, body.error.message, body.error.details, body.error.request_id);
  } catch {
    return new ApiError(res.status, "NETWORK_ERROR", "サーバーと通信できませんでした。");
  }
}

/** リフレッシュトークンで新しいアクセストークンを取る。成功したら true。 */
export async function refreshAccessToken(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const res = await fetch("/api/auth/refresh", { method: "POST", headers: CSRF_HEADER, credentials: "same-origin" });
        if (!res.ok) return false;
        const data = (await res.json()) as { access_token: string };
        accessToken = data.access_token;
        return true;
      } catch {
        return false;
      } finally {
        // 次回のために解放（同時呼び出し中はこの Promise を共有している）
        setTimeout(() => (refreshPromise = null), 0);
      }
    })();
  }
  return refreshPromise;
}

type RequestOptions = {
  method?: string;
  body?: unknown;
  query?: Record<string, string | number | undefined | null>;
};

export async function api<T>(path: string, opts: RequestOptions = {}, retried = false): Promise<T> {
  const url = new URL(path, window.location.origin);
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  }

  const headers: Record<string, string> = { ...CSRF_HEADER };
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";

  let res: Response;
  try {
    res = await fetch(url, {
      method: opts.method ?? "GET",
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "サーバーと通信できませんでした。");
  }

  if (res.ok) {
    return (res.status === 204 ? undefined : await res.json()) as T;
  }

  const err = await parseError(res);
  // アクセストークン期限切れ → 1 回だけリフレッシュして再試行
  if (res.status === 401 && !retried && (err.code === "AUTH_TOKEN_EXPIRED" || err.code === "AUTH_NOT_AUTHENTICATED")) {
    if (await refreshAccessToken()) return api<T>(path, opts, true);
    onSessionExpired?.();
  }
  throw err;
}

/** ログインだけは OAuth2 仕様に合わせてフォーム形式で送る */
export async function loginRequest(email: string, password: string): Promise<void> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ username: email, password }),
    credentials: "same-origin",
  });
  if (!res.ok) throw await parseError(res);
  const data = (await res.json()) as { access_token: string };
  accessToken = data.access_token;
}

export async function logoutRequest(): Promise<void> {
  await fetch("/api/auth/logout", { method: "POST", headers: CSRF_HEADER, credentials: "same-origin" });
  accessToken = null;
}

// ---- API の型（バックエンドの schemas/*.py と対応） ----
export type User = { id: number; email: string; display_name: string; role: "user" | "admin"; is_active: boolean; created_at: string };
export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
export type Project = {
  id: number; name: string; description: string; owner_id: number;
  my_role: "owner" | "member"; task_count: number; created_at: string; updated_at: string;
};
export type Member = { user_id: number; email: string; display_name: string; role: "owner" | "member"; joined_at: string };
export type TaskStatus = "todo" | "doing" | "done";
export type Task = {
  id: number; project_id: number; title: string; description: string; status: TaskStatus; priority: number;
  assignee_id: number | null; assignee_name: string | null; due_date: string | null; version: number;
  created_by: number; created_at: string; updated_at: string;
};
export type Comment = { id: number; task_id: number; author_id: number; author_name: string; body: string; created_at: string };
export type Stats = { todo: number; doing: number; done: number; overdue: number };
