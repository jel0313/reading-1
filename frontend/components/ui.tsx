"use client";
/** 小さな共通 UI 部品。 */
import { useState } from "react";
import { ApiError } from "@/lib/api";
import { ORDER_STATUS } from "@/lib/format";

/** API エラーの表示: message（安全な文言）＋ details（項目ごとの理由）＋ code / request_id（問い合わせ用） */
export function ErrorMessage({ error }: { error: unknown }) {
  if (!error) return null;
  if (!(error instanceof ApiError)) return <div className="alert error">予期しないエラーが発生しました。</div>;
  return (
    <div className="alert error" role="alert">
      <strong>{error.message}</strong>
      {error.details && error.details.length > 0 && (
        <ul>
          {error.details.map((d, i) => (
            <li key={i}>
              {d.field ? <code>{String(d.field)}</code> : null} {String(d.message ?? d.reason ?? JSON.stringify(d))}
            </li>
          ))}
        </ul>
      )}
      <small>
        code: {error.code}
        {error.requestId ? ` / request_id: ${error.requestId}` : ""}
      </small>
    </div>
  );
}

export function StatusBadge({ status }: { status: string }) {
  return <span className={`badge st-${status}`}>{ORDER_STATUS[status] ?? status}</span>;
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="muted empty">{children}</p>;
}

/** 非同期処理のエラー・実行中状態をまとめて扱うフック */
export function useAction() {
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setError(null);
    setBusy(true);
    try {
      return await fn();
    } catch (e) {
      setError(e);
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  return { error, setError, busy, run };
}
