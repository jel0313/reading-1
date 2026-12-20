/**
 * API クライアント（フロントエンドで一番大事なファイル）。画面からの「リクエスト → レスポンス」はすべてここを通る。
 *
 * - アクセストークン: メモリ（変数）に保持。localStorage には置かない（XSS で盗まれると悪用され続けるため）
 * - リフレッシュトークン: httpOnly Cookie（JS から読めない）。401 になったら自動で /auth/refresh を呼んで再試行
 * - エラー: サーバーの {"error": {code, message, details, request_id}} を ApiError に変換。画面は err.code で分岐する
 * - ETag: apiWithEtag() は応答の ETag ヘッダーも返す。更新時に If-Match に入れて送る（楽観ロック）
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
export const setOnSessionExpired = (fn: () => void) => (onSessionExpired = fn);

// Cookie を使う API（/auth/refresh など）に付ける。他サイトのフォームからは付けられないヘッダー＝CSRF 対策
const CSRF = { "X-Requested-With": "XMLHttpRequest" };

async function toError(res: Response): Promise<ApiError> {
  try {
    const b = (await res.json()) as { error: ApiErrorBody };
    return new ApiError(res.status, b.error.code, b.error.message, b.error.details, b.error.request_id);
  } catch {
    return new ApiError(res.status, "NETWORK_ERROR", "サーバーと通信できませんでした。");
  }
}

/** 同時に複数の API が 401 になっても、refresh は 1 回だけ実行する（Promise を共有） */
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

export type Query = Record<string, string | number | boolean | undefined | null>;
type Opts = { method?: string; body?: unknown; query?: Query; headers?: Record<string, string> };
type Raw<T> = { data: T; status: number; headers: Headers };

async function request<T>(path: string, opts: Opts = {}, retried = false): Promise<Raw<T>> {
  const url = new URL(BASE + path, window.location.origin);
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    // 未指定（undefined / null / 空文字）は送らない。false は送る（既定値が true の項目を false にできるように）
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  }
  // 再読み込み直後はトークン（メモリ上）が空。React は子の useEffect を親より先に実行するので、
  // 各画面のデータ取得が AuthProvider のセッション復元より先に走る。そのまま送ると必ず 401 → 復元 → 再送の
  // 無駄な往復になるため、先に Cookie からセッションを復元する（同時に呼ばれても refresh は 1 回だけ）
  if (!accessToken && !path.startsWith("/auth/")) await refreshAccessToken();
  const headers: Record<string, string> = { ...CSRF, ...opts.headers };
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";

  let res: Response;
  try {
    res = await fetch(url, {
      method: opts.method ?? "GET",
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "サーバーと通信できませんでした。");
  }
  if (res.ok) {
    const data = (res.status === 204 ? undefined : await res.json()) as T;
    return { data, status: res.status, headers: res.headers };
  }
  const err = await toError(res);
  if (res.status === 401 && !retried && ["AUTH_TOKEN_EXPIRED", "AUTH_NOT_AUTHENTICATED"].includes(err.code)) {
    if (await refreshAccessToken()) return request<T>(path, opts, true);
    onSessionExpired?.();
  }
  throw err;
}

export async function api<T>(path: string, opts: Opts = {}): Promise<T> {
  return (await request<T>(path, opts)).data;
}

/** 一覧 API 用: 本文と X-Total-Count（全件数ヘッダー）を返す */
export async function apiWithTotal<T>(path: string, opts: Opts = {}): Promise<{ data: T; total: number | null }> {
  const r = await request<T>(path, opts);
  const t = r.headers.get("X-Total-Count");
  return { data: r.data, total: t === null ? null : Number(t) };
}

/** 詳細 API 用: 本文と ETag を返す。更新時は { "If-Match": etag } を付けて送る */
export async function apiWithEtag<T>(path: string, opts: Opts = {}): Promise<{ data: T; etag: string | null; status: number }> {
  const r = await request<T>(path, opts);
  return { data: r.data, etag: r.headers.get("ETag"), status: r.status };
}

/** CSV ダウンロード（Authorization ヘッダーが必要なので <a href> ではなく fetch で取る） */
export async function download(path: string, query: Query, filename: string) {
  const url = new URL(BASE + path, window.location.origin);
  Object.entries(query).forEach(([k, v]) => v !== undefined && v !== null && v !== "" && url.searchParams.set(k, String(v)));
  const res = await fetch(url, { headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {} });
  if (!res.ok) throw await toError(res);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await res.blob());
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

export async function loginRequest(email: string, password: string): Promise<void> {
  // OAuth2 のパスワードフローの形式（フォーム形式で username / password を送る）
  const res = await fetch(`${BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ username: email, password }),
    credentials: "same-origin",
  });
  if (!res.ok) throw await toError(res);
  accessToken = ((await res.json()) as { access_token: string }).access_token;
}

export async function logoutRequest() {
  await fetch(`${BASE}/auth/logout`, { method: "POST", headers: CSRF, credentials: "same-origin" });
  accessToken = null;
}

// ---------------------------------------------------------------- 型（backend のスキーマと対応）
export type Role = "viewer" | "operator" | "engineer" | "admin";
export type Me = { id: number; email: string; display_name: string; role: Role; permissions: string[] };
export type CursorPage<T> = { items: T[]; next_cursor: string | null };
export type OffsetPage<T> = { items: T[]; total: number; limit: number; offset: number };

export type Severity = "critical" | "major" | "minor" | "warning";
export type OperState = "up" | "degraded" | "down" | "unreachable";
export type LinkState = "up" | "degraded" | "impacted" | "down";
export type Layer = "core" | "transport" | "ran";

export type Area = { id: number; code: string; name: string; site_count: number; node_count: number; created_at: string };
export type Site = {
  id: number; area_id: number; area_code: string; code: string; name: string; site_type: string; prefecture: string;
  address: string; latitude: number | null; longitude: number | null; node_count: number;
};
export type Interface = {
  id: number; node_id: number; name: string; speed_mbps: number; description: string;
  link_id: number | null; link_name: string | null; peer_hostname: string | null;
};
export type Node = {
  id: number; site_id: number; site_code: string; area_id: number; area_code: string; hostname: string; node_type: string;
  layer: Layer; technology: string; vendor: string; model: string; software_version: string; mgmt_ip: string;
  admin_state: "in_service" | "maintenance" | "out_of_service"; oper_state: OperState; serial_number: string | null;
  attributes: Record<string, unknown>; active_alarm_count: number; interface_count: number; link_count: number;
  version: number; created_at: string; updated_at: string;
};
export type NodeDetail = Node & {
  interfaces: Interface[];
  latest_kpi: { ts: string; cpu_pct: string | null; mem_pct: string | null; temperature_c: string | null; active_ues: number | null; prb_util_pct: string | null } | null;
};
export type Link = {
  id: number; name: string; link_type: string; a_node_id: number; a_hostname: string; a_interface: string;
  z_node_id: number; z_hostname: string; z_interface: string; capacity_mbps: number; admin_state: string;
  oper_state: LinkState; redundancy_group: string | null; description: string; in_bps: number | null; out_bps: number | null;
  utilization_pct: number | null; last_sample_at: string | null; active_alarm_count: number; version: number;
};
export type Alarm = {
  id: number; node_id: number | null; link_id: number | null; source_type: "node" | "link"; source_name: string;
  site_code: string; area_code: string; alarm_type: string; type_description: string; is_root_cause: boolean; severity: Severity; state: "active" | "cleared"; origin: string; message: string;
  first_seen_at: string; last_seen_at: string; occurrence_count: number; acknowledged_at: string | null;
  acknowledged_by_name: string | null; cleared_at: string | null; suppressed_by: number | null; masked: boolean;
  active_mask_id: number | null; child_count: number;
};
export type AlarmEvent = { event: string; note: string; actor_name: string | null; created_at: string };
export type AlarmDetail = Alarm & { events: AlarmEvent[]; root_cause: Alarm | null; children: Alarm[] };
export type AlarmType = { code: string; description: string; default_severity: Severity; source_type: "node" | "link"; is_root_cause: boolean };
export type Mask = {
  id: number; name: string; scope_type: "area" | "site" | "node" | "link"; scope_id: number; scope_name: string;
  alarm_types: string[] | null; severities: Severity[] | null; starts_at: string; ends_at: string; reason: string;
  ticket_no: string | null; status: "scheduled" | "active" | "ended" | "cancelled"; created_by_name: string | null;
  masked_alarm_count: number;
};
export type MaskPreview = { affected_nodes: number; affected_links: number; active_alarms_to_mask: number; sample_alarms: Alarm[] };
export type SeriesPoint = {
  t: string; in_bps_avg: number; in_bps_max: number; out_bps_avg: number; out_bps_max: number;
  utilization_max_pct: number; errors: number; samples: number;
};
export type TrafficSeries = {
  link_id: number; capacity_mbps: number; bucket: string; points: SeriesPoint[];
  summary: { samples: number; p95_bps: number | null; max_bps: number | null; avg_bps: number | null; p95_utilization_pct: number | null };
};
export type KpiPoint = { t: string; cpu_pct: number | null; mem_pct: number | null; temperature_c: number | null; active_ues: number | null; prb_util_pct: number | null };
export type Hop = { depth: number; node_id: number; hostname: string; node_type: string; oper_state: OperState; via_link_id: number | null; via_link_name: string | null };
export type Impact = { node_id: number; hostname: string; impacted_nodes: Hop[]; impacted_by_type: Record<string, number>; protected_nodes: number; estimated_ues: number };
export type Topology = {
  nodes: { id: number; hostname: string; node_type: string; layer: Layer; technology: string; site_code: string; area_id: number; admin_state: string; oper_state: OperState; active_alarm_count: number }[];
  links: { id: number; name: string; link_type: string; a_node_id: number; z_node_id: number; capacity_mbps: number; oper_state: LinkState; utilization_pct: number | null }[];
};
type Counts = { actionable: number; unacked: number; masked: number; suppressed: number };
export type Dashboard = {
  alarms: Record<Severity, Counts>;
  nodes: { by_state: Record<OperState, number>; by_layer: Record<string, Record<OperState, number>>; total: number };
  links: Partial<Record<LinkState, number>>;
  alarms_per_hour: { hour: string; raised: number; major_or_above: number }[];
  top_links: { link_id: number; name: string; link_type: string; utilization_pct: number }[];
  active_masks: number;
  last_sample_at: string | null;
};
export type UserRow = { id: number; email: string; display_name: string; role: Role; is_active: boolean; created_at: string };
export type ApiKey = { id: number; name: string; prefix: string; scopes: string[]; last_used_at: string | null; revoked_at: string | null; created_at: string };
export type Threshold = { metric: string; alarm_type: string; warning: number; critical: number; updated_at: string };
export type AuditLog = { id: number; action: string; actor_type: string; actor_name: string | null; target_type: string | null; target_id: string | null; detail: Record<string, unknown>; ip_address: string | null; request_id: string | null; created_at: string };
