export const yen = (n: number) => `¥${n.toLocaleString("ja-JP")}`;
export const dt = (s: string | null) => (s ? new Date(s).toLocaleString("ja-JP", { dateStyle: "short", timeStyle: "short" }) : "-");

export const ORDER_STATUS: Record<string, string> = {
  pending_payment: "支払い待ち", paid: "支払い済み", processing: "発送準備中", shipped: "発送済み",
  delivered: "配達完了", cancelled: "キャンセル", refunded: "返金済み",
};
export const SHOP_STATUS: Record<string, string> = { pending: "審査中", active: "公開中", suspended: "停止中" };
