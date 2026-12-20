"use client";
/**
 * リアルタイム通知（WebSocket）。
 *
 *  ① POST /notifications/ws-ticket で 30 秒有効の使い捨てチケットを取得（JWT を URL に載せないため）
 *  ② ws://.../notifications/ws?ticket=xxx に接続
 *  ③ 切断されたら指数バックオフ（1, 2, 4 ... 最大 30 秒）で再接続
 */
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, type Notification } from "./api";
import { useAuth } from "./auth-context";

type State = { unread: number; latest: Notification | null; refresh: () => Promise<void>; connected: boolean };
const Ctx = createContext<State>({ unread: 0, latest: null, refresh: async () => {}, connected: false });

function wsUrl(ticket: string) {
  // 開発時（Nginx なし）は NEXT_PUBLIC_WS_URL=ws://localhost:8000 を指定。Nginx 経由なら同じホストに繋ぐ
  const base = process.env.NEXT_PUBLIC_WS_URL ?? `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`;
  return `${base}/api/v1/notifications/ws?ticket=${encodeURIComponent(ticket)}`;
}

export function NotificationProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const [unread, setUnread] = useState(0);
  const [latest, setLatest] = useState<Notification | null>(null);
  const [connected, setConnected] = useState(false);
  const retry = useRef(0);

  const refresh = useCallback(async () => {
    try {
      setUnread((await api<{ unread_count: number }>("/notifications", { query: { limit: 1 } })).unread_count);
    } catch {
      /* 未ログインなど */
    }
  }, []);

  useEffect(() => {
    if (!user) return;
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout>;
    let closed = false;

    const connect = async () => {
      try {
        const { ticket } = await api<{ ticket: string }>("/notifications/ws-ticket", { method: "POST" });
        ws = new WebSocket(wsUrl(ticket));
        ws.onopen = () => {
          retry.current = 0;
          setConnected(true);
        };
        ws.onmessage = (e) => {
          const msg = JSON.parse(e.data);
          if (msg.kind === "notification") {
            setLatest(msg);
            setUnread((n) => n + 1);
          }
        };
        ws.onclose = () => {
          setConnected(false);
          if (!closed) schedule();
        };
      } catch {
        schedule();
      }
    };
    const schedule = () => {
      const delay = Math.min(30000, 1000 * 2 ** retry.current++);
      timer = setTimeout(connect, delay);
    };
    refresh();
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, [user, refresh]);

  return <Ctx.Provider value={{ unread, latest, refresh, connected }}>{children}</Ctx.Provider>;
}

export const useNotifications = () => useContext(Ctx);
