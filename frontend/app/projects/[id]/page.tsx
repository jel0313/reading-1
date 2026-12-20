"use client";
/**
 * プロジェクト詳細: タスク一覧（絞り込み・並び替え・ページング）、タスク作成、メンバー管理、集計。
 * ステータス変更時は version を送る（楽観的ロック）。409 が返ったら再読み込みを促す。
 */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { api, ApiError, type Member, type Page, type Project, type Stats, type Task, type TaskStatus } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth-context";
import { ErrorMessage } from "@/components/ErrorMessage";

const STATUS_LABEL: Record<TaskStatus, string> = { todo: "未着手", doing: "進行中", done: "完了" };
const PRIORITY_LABEL: Record<number, string> = { 1: "高", 2: "中", 3: "低" };
const LIMIT = 10;

export default function ProjectDetailPage() {
  const user = useRequireAuth();
  const router = useRouter();
  const projectId = Number(useParams<{ id: string }>().id);

  const [project, setProject] = useState<Project | null>(null);
  const [tasks, setTasks] = useState<Page<Task> | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [filters, setFilters] = useState({ status: "", q: "", sort: "-created_at", offset: 0 });
  const [newTask, setNewTask] = useState({ title: "", priority: 2, assignee_id: "", due_date: "" });
  const [memberEmail, setMemberEmail] = useState("");
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    try {
      const [p, t, m, s] = await Promise.all([
        api<Project>(`/api/projects/${projectId}`),
        api<Page<Task>>(`/api/projects/${projectId}/tasks`, { query: { ...filters, limit: LIMIT } }),
        api<Member[]>(`/api/projects/${projectId}/members`),
        api<Stats>(`/api/projects/${projectId}/stats`),
      ]);
      setProject(p);
      setTasks(t);
      setMembers(m);
      setStats(s);
    } catch (e) {
      setError(e);
    }
  }, [projectId, filters]);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  // 共通: API を呼んで、成功したら再読み込み、失敗したらエラー表示
  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e);
      if (e instanceof ApiError && e.code === "TASK_VERSION_CONFLICT") await load();
    }
  }

  if (!user) return null;
  if (error instanceof ApiError && error.code === "PROJECT_NOT_FOUND")
    return <ErrorMessage error={error} />;
  if (!project) return <ErrorMessage error={error} />;

  const isOwner = project.my_role === "owner";

  return (
    <>
      <p><Link href="/projects">← プロジェクト一覧</Link></p>
      <h1>{project.name}</h1>
      <p className="muted">{project.description}</p>
      <ErrorMessage error={error} />

      {stats && (
        <div className="stats">
          <span>未着手 {stats.todo}</span><span>進行中 {stats.doing}</span><span>完了 {stats.done}</span>
          <span className={stats.overdue ? "warn" : ""}>期限切れ {stats.overdue}</span>
        </div>
      )}

      <section className="card">
        <h2>タスクを追加</h2>
        <form className="row" onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            await api(`/api/projects/${projectId}/tasks`, {
              method: "POST",
              body: {
                title: newTask.title,
                priority: Number(newTask.priority),
                assignee_id: newTask.assignee_id ? Number(newTask.assignee_id) : null,
                due_date: newTask.due_date || null,
              },
            });
            setNewTask({ title: "", priority: 2, assignee_id: "", due_date: "" });
          });
        }}>
          <input placeholder="タイトル" value={newTask.title} onChange={(e) => setNewTask({ ...newTask, title: e.target.value })} required />
          <select value={newTask.priority} onChange={(e) => setNewTask({ ...newTask, priority: Number(e.target.value) })}>
            <option value={1}>優先度: 高</option><option value={2}>優先度: 中</option><option value={3}>優先度: 低</option>
          </select>
          <select value={newTask.assignee_id} onChange={(e) => setNewTask({ ...newTask, assignee_id: e.target.value })}>
            <option value="">担当者なし</option>
            {members.map((m) => <option key={m.user_id} value={m.user_id}>{m.display_name}</option>)}
          </select>
          <input type="date" value={newTask.due_date} onChange={(e) => setNewTask({ ...newTask, due_date: e.target.value })} />
          <button>追加</button>
        </form>
      </section>

      <section className="card">
        <div className="row">
          <select value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value, offset: 0 })}>
            <option value="">すべての状態</option>
            {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <input placeholder="タイトル検索" value={filters.q} onChange={(e) => setFilters({ ...filters, q: e.target.value, offset: 0 })} />
          <select value={filters.sort} onChange={(e) => setFilters({ ...filters, sort: e.target.value })}>
            <option value="-created_at">新しい順</option><option value="created_at">古い順</option>
            <option value="due_date">期限が近い順</option><option value="priority">優先度が高い順</option>
          </select>
        </div>
        <table>
          <thead><tr><th>タイトル</th><th>状態</th><th>優先度</th><th>担当</th><th>期限</th></tr></thead>
          <tbody>
            {tasks?.items.map((t) => (
              <tr key={t.id}>
                <td><Link href={`/tasks/${t.id}`}>{t.title}</Link></td>
                <td>
                  <select value={t.status} onChange={(e) =>
                    run(() => api(`/api/tasks/${t.id}`, { method: "PATCH", body: { version: t.version, status: e.target.value } }))}>
                    {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </td>
                <td>{PRIORITY_LABEL[t.priority]}</td>
                <td>{t.assignee_name ?? "-"}</td>
                <td>{t.due_date ?? "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {tasks && (
          <div className="row pager">
            <button disabled={filters.offset === 0} onClick={() => setFilters({ ...filters, offset: Math.max(0, filters.offset - LIMIT) })}>前へ</button>
            <span>{tasks.total === 0 ? 0 : filters.offset + 1}–{Math.min(filters.offset + LIMIT, tasks.total)} / {tasks.total} 件</span>
            <button disabled={filters.offset + LIMIT >= tasks.total} onClick={() => setFilters({ ...filters, offset: filters.offset + LIMIT })}>次へ</button>
          </div>
        )}
      </section>

      <section className="card">
        <h2>メンバー</h2>
        <ul>
          {members.map((m) => (
            <li key={m.user_id}>
              {m.display_name} <span className="muted">({m.email})</span> <span className="badge">{m.role}</span>
              {isOwner && m.role !== "owner" && (
                <button className="link" onClick={() => run(() => api(`/api/projects/${projectId}/members/${m.user_id}`, { method: "DELETE" }))}>外す</button>
              )}
            </li>
          ))}
        </ul>
        {isOwner && (
          <form className="row" onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await api(`/api/projects/${projectId}/members`, { method: "POST", body: { email: memberEmail } });
              setMemberEmail("");
            });
          }}>
            <input type="email" placeholder="追加するメンバーのメール" value={memberEmail} onChange={(e) => setMemberEmail(e.target.value)} required />
            <button>メンバー追加</button>
          </form>
        )}
      </section>

      {isOwner && (
        <button className="danger" onClick={async () => {
          if (!confirm("プロジェクトを削除します。タスクもすべて消えます。よろしいですか？")) return;
          try {
            await api(`/api/projects/${projectId}`, { method: "DELETE" });
            router.push("/projects");
          } catch (e) {
            setError(e);
          }
        }}>プロジェクトを削除</button>
      )}
    </>
  );
}
