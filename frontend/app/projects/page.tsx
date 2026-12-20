"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api, type Page, type Project } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { ErrorMessage } from "@/components/ErrorMessage";

export default function ProjectsPage() {
  const user = useRequireAuth();
  const [page, setPage] = useState<Page<Project> | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    try {
      setPage(await api<Page<Project>>("/api/projects", { query: { limit: 50 } }));
    } catch (e) {
      setError(e);
    }
  }, []);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api<Project>("/api/projects", { method: "POST", body: { name, description } });
      setName("");
      setDescription("");
      load();
    } catch (err) {
      setError(err);
    }
  }

  if (!user) return null;
  return (
    <>
      <h1>プロジェクト</h1>
      <ErrorMessage error={error} />
      <form className="card row" onSubmit={create}>
        <input placeholder="プロジェクト名" value={name} onChange={(e) => setName(e.target.value)} required />
        <input placeholder="説明（任意）" value={description} onChange={(e) => setDescription(e.target.value)} />
        <button>作成</button>
      </form>
      <div className="grid">
        {page?.items.map((p) => (
          <Link key={p.id} href={`/projects/${p.id}`} className="card project">
            <h2>{p.name}</h2>
            <p className="muted">{p.description || "（説明なし）"}</p>
            <small>
              タスク {p.task_count} 件 / あなたは <b>{p.my_role}</b>
            </small>
          </Link>
        ))}
      </div>
      {page && page.total === 0 && <p className="muted">まだプロジェクトがありません。</p>}
    </>
  );
}
