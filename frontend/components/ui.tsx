"use client";
/** 小さな共通 UI 部品。 */
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, type LinkState, type OperState, type Severity } from "@/lib/api";
import { OPER, SEVERITY } from "@/lib/format";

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
              {d.field ? <code>{String(d.field)}</code> : null}{" "}
              {d.message ? String(d.message) : Object.entries(d).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(" / ")}
            </li>
          ))}
        </ul>
      )}
      <small>
        HTTP {error.status} / code: {error.code}
        {error.requestId ? ` / request_id: ${error.requestId}` : ""}
      </small>
    </div>
  );
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  const s = SEVERITY[severity];
  return (
    <span className={`badge sev-${severity}`}>
      <span aria-hidden>{s.icon}</span> {s.label}
    </span>
  );
}

export function StateBadge({ state }: { state: OperState | LinkState }) {
  const s = OPER[state];
  return (
    <span className={`badge st-${state}`}>
      <span aria-hidden>{s.icon}</span> {s.label}
    </span>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="muted empty">{children}</p>;
}

export function Kv({ items }: { items: [string, React.ReactNode][] }) {
  return (
    <dl className="kv">
      {items.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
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

/**
 * データ取得フック。intervalMs を渡すと定期的に取り直す（ポーリング）。
 * 監視画面は「最新の状態」が命なので、ダッシュボードやアラーム一覧は 15 秒ごとに取り直す。
 * タブが非表示の間は止める（見ていない画面のためにサーバーへ負荷をかけない）。
 */
export function useFetch<T>(fn: () => Promise<T>, deps: unknown[], intervalMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const load = useCallback(async () => {
    try {
      setData(await fnRef.current());
      setError(null);
      setUpdatedAt(new Date());
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => {
    load();
    if (!intervalMs) return;
    const id = setInterval(() => document.visibilityState === "visible" && load(), intervalMs);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, intervalMs, ...deps]);
  return { data, error, reload: load, updatedAt };
}

export function Updated({ at, onReload }: { at: Date | null; onReload: () => void }) {
  return (
    <span className="muted small">
      {at ? `更新 ${at.toLocaleTimeString("ja-JP")}` : "読み込み中…"}{" "}
      <button className="link" onClick={onReload}>
        今すぐ更新
      </button>
    </span>
  );
}
