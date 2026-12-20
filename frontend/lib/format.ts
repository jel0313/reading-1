/** 表示用の変換。数値や日時の「見せ方」は画面ごとにばらつかないよう 1 か所にまとめる。 */
import type { LinkState, OperState, Severity } from "./api";

export const SEVERITIES: Severity[] = ["critical", "major", "minor", "warning"];

// 色だけで意味を伝えない: 必ず記号とラベルを添える（色覚の違い・白黒印刷でも読める）
export const SEVERITY: Record<Severity, { label: string; icon: string }> = {
  critical: { label: "重大", icon: "⬣" },
  major: { label: "重要", icon: "▲" },
  minor: { label: "軽微", icon: "◆" },
  warning: { label: "注意", icon: "●" },
};

export const OPER: Record<OperState | LinkState, { label: string; icon: string }> = {
  up: { label: "正常", icon: "✓" },
  degraded: { label: "劣化", icon: "!" },
  impacted: { label: "影響", icon: "↯" },
  down: { label: "停止", icon: "✕" },
  unreachable: { label: "圏外", icon: "?" },
};

export const LAYER: Record<string, string> = { core: "コア", transport: "伝送", ran: "無線" };

export const NODE_TYPE: Record<string, string> = {
  amf: "AMF", smf: "SMF", upf: "UPF", udm: "UDM", mme: "MME", sgw: "S-GW", pgw: "P-GW", hss: "HSS",
  core_router: "コアルーター", agg_router: "収容ルーター", access_router: "アクセスルーター",
  cu: "CU", du: "DU", ru: "RU", gnb: "gNB", enb: "eNB",
};

export const LINK_TYPE: Record<string, string> = {
  fronthaul: "フロントホール", midhaul: "ミッドホール", backhaul: "バックホール", aggregation: "アグリゲーション",
  core: "コア", n2: "N2", n3: "N3", n4: "N4", s1_mme: "S1-MME", s1_u: "S1-U", x2: "X2", xn: "Xn", bus: "バス",
};

export const ADMIN_STATE: Record<string, string> = { in_service: "運用中", maintenance: "保守中", out_of_service: "停止中" };

export const EVENT: Record<string, string> = {
  raised: "発報", repeated: "再発", severity_changed: "重要度変更", acknowledged: "確認", unacknowledged: "確認取消",
  cleared: "復旧", suppressed: "抑止", unsuppressed: "抑止解除", comment: "コメント", masked: "マスク",
};

export const MASK_STATUS: Record<string, string> = { scheduled: "予定", active: "有効", ended: "終了", cancelled: "取消" };

/** bps を読みやすい単位に（1,234,000,000 → "1.23 Gbps"） */
export function bps(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  const units = ["bps", "Kbps", "Mbps", "Gbps", "Tbps"];
  let i = 0;
  let x = v;
  while (x >= 1000 && i < units.length - 1) {
    x /= 1000;
    i++;
  }
  return `${x >= 100 ? x.toFixed(0) : x >= 10 ? x.toFixed(1) : x.toFixed(2)} ${units[i]}`;
}

export const mbps = (v: number) => bps(v * 1_000_000);
export const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v.toFixed(1)}%`);

const dtf = new Intl.DateTimeFormat("ja-JP", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
const tf = new Intl.DateTimeFormat("ja-JP", { hour: "2-digit", minute: "2-digit" });
export const dt = (s: string | null | undefined) => (s ? dtf.format(new Date(s)) : "—");
export const hm = (s: string | Date) => tf.format(typeof s === "string" ? new Date(s) : s);

/** 「3分前」のような相対時刻。障害の経過時間をひと目で分かるようにする */
export function ago(s: string | null | undefined, now = Date.now()): string {
  if (!s) return "—";
  const sec = Math.max(0, Math.round((now - new Date(s).getTime()) / 1000));
  if (sec < 60) return `${sec}秒前`;
  if (sec < 3600) return `${Math.floor(sec / 60)}分前`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}時間${Math.floor((sec % 3600) / 60)}分前`;
  return `${Math.floor(sec / 86400)}日前`;
}

/** <input type="datetime-local"> の値（ローカル時刻）⇔ ISO 8601（タイムゾーン付き） */
export function toLocalInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}
export const fromLocalInput = (v: string) => new Date(v).toISOString();
