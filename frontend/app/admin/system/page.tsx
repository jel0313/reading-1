"use client";
/** 機能フラグの切り替えと、失敗し続けたジョブ（デッドレター）の確認・再実行。 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { dt } from "@/lib/format";
import { Empty, ErrorMessage, useAction } from "@/components/ui";

type Flag = { key: string; enabled: boolean; description: string };
type Job = { id: number; type: string; attempts: number; max_attempts: number; last_error: string | null; created_at: string; payload: unknown };

export default function System() {
  const { user } = useAuth();
  const [flags, setFlags] = useState<Flag[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const { error, run } = useAction();
  const load = async () => {
    setFlags(await api<Flag[]>("/admin/feature-flags"));
    setJobs(await api<Job[]>("/admin/jobs", { query: { status: "dead" } }));
  };

  useEffect(() => {
    run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const admin = user?.role === "admin";
  return (
    <>
      <ErrorMessage error={error} />
      <section className="card">
        <h3>機能フラグ</h3>
        <table><tbody>{flags.map((f) => (
          <tr key={f.key}><td><code>{f.key}</code><div className="muted small">{f.description}</div></td>
            <td>{f.enabled ? <span className="badge st-paid">ON</span> : <span className="badge">OFF</span>}</td>
            <td>{admin && <button className="link" onClick={() => run(async () => { await api(`/admin/feature-flags/${f.key}`, { method: "PUT", body: { enabled: !f.enabled } }); await load(); })}>切り替え</button>}</td></tr>
        ))}</tbody></table>
      </section>
      <section className="card">
        <h3>失敗ジョブ（デッドレターキュー）</h3>
        {jobs.length === 0 && <Empty>失敗したジョブはありません。</Empty>}
        <table className="small"><tbody>{jobs.map((j) => (
          <tr key={j.id}><td>#{j.id} <code>{j.type}</code></td><td>{j.attempts}/{j.max_attempts} 回</td><td className="warn">{j.last_error}</td><td>{dt(j.created_at)}</td>
            <td>{admin && <button className="link" onClick={() => run(async () => { await api(`/admin/jobs/${j.id}/retry`, { method: "POST" }); await load(); })}>再実行</button>}</td></tr>
        ))}</tbody></table>
      </section>
    </>
  );
}
