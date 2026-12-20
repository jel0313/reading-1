"use client";
/**
 * タスク詳細: 編集（楽観的ロック付き）とコメント。
 * 別タブで同じタスクを開いて両方から保存すると、後から保存した方に 409 が出るのを確認できる。
 */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { api, ApiError, type Comment, type Task } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { ErrorMessage } from "@/components/ErrorMessage";

export default function TaskDetailPage() {
  const user = useRequireAuth();
  const router = useRouter();
  const taskId = Number(useParams<{ id: string }>().id);
  const [task, setTask] = useState<Task | null>(null);
  const [draft, setDraft] = useState({ title: "", description: "", due_date: "" });
  const [comments, setComments] = useState<Comment[]>([]);
  const [body, setBody] = useState("");
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    try {
      const [t, c] = await Promise.all([api<Task>(`/api/tasks/${taskId}`), api<Comment[]>(`/api/tasks/${taskId}/comments`)]);
      setTask(t);
      setDraft({ title: t.title, description: t.description, due_date: t.due_date ?? "" });
      setComments(c);
    } catch (e) {
      setError(e);
    }
  }, [taskId]);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!task) return;
    setError(null);
    try {
      const updated = await api<Task>(`/api/tasks/${taskId}`, {
        method: "PATCH",
        body: { version: task.version, title: draft.title, description: draft.description, due_date: draft.due_date || null },
      });
      setTask(updated);
    } catch (err) {
      setError(err);
    }
  }

  if (!user) return null;
  if (!task) return <ErrorMessage error={error} />;

  return (
    <>
      <p><Link href={`/projects/${task.project_id}`}>← プロジェクトへ戻る</Link></p>
      <ErrorMessage error={error} />
      {error instanceof ApiError && error.code === "TASK_VERSION_CONFLICT" && (
        <button onClick={() => { setError(null); load(); }}>最新の内容を読み込む</button>
      )}

      <form className="card" onSubmit={save}>
        <h1>タスク #{task.id} <small className="muted">version {task.version}</small></h1>
        <label>タイトル<input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} required /></label>
        <label>説明<textarea rows={5} value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></label>
        <label>期限<input type="date" value={draft.due_date} onChange={(e) => setDraft({ ...draft, due_date: e.target.value })} /></label>
        <div className="row">
          <button>保存</button>
          <button type="button" className="danger" onClick={async () => {
            if (!confirm("このタスクを削除しますか？")) return;
            try {
              await api(`/api/tasks/${taskId}`, { method: "DELETE" });
              router.push(`/projects/${task.project_id}`);
            } catch (err) {
              setError(err);
            }
          }}>削除</button>
        </div>
      </form>

      <section className="card">
        <h2>コメント</h2>
        {comments.map((c) => (
          <div key={c.id} className="comment">
            {/* React は {} の中身を自動でエスケープするので、<script> を投稿しても実行されない（XSS 対策） */}
            <b>{c.author_name}</b> <small className="muted">{new Date(c.created_at).toLocaleString("ja-JP")}</small>
            <p>{c.body}</p>
            {c.author_id === user.id && (
              <button className="link" onClick={async () => {
                try {
                  await api(`/api/comments/${c.id}`, { method: "DELETE" });
                  load();
                } catch (err) {
                  setError(err);
                }
              }}>削除</button>
            )}
          </div>
        ))}
        <form className="row" onSubmit={async (e) => {
          e.preventDefault();
          try {
            await api(`/api/tasks/${taskId}/comments`, { method: "POST", body: { body } });
            setBody("");
            load();
          } catch (err) {
            setError(err);
          }
        }}>
          <input placeholder="コメントを書く" value={body} onChange={(e) => setBody(e.target.value)} required />
          <button>投稿</button>
        </form>
      </section>
    </>
  );
}
