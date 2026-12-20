"use client";
/**
 * API エラーの表示。
 * - message はサーバーが返した「ユーザーに見せて安全な」文言をそのまま使う
 * - details があれば項目ごとの理由も表示（パスワード要件など）
 * - request_id を表示しておくと、問い合わせ時にサーバーログと突き合わせられる
 */
import { ApiError } from "@/lib/api";

export function ErrorMessage({ error }: { error: unknown }) {
  if (!error) return null;
  if (!(error instanceof ApiError)) return <div className="error">予期しないエラーが発生しました。</div>;
  return (
    <div className="error" role="alert">
      <strong>{error.message}</strong>
      {error.details && (
        <ul>
          {error.details.map((d, i) => (
            <li key={i}>
              {d.field ? <code>{String(d.field)}</code> : null} {String(d.message ?? "")}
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
