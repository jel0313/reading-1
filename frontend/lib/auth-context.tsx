"use client";
/**
 * ログイン状態の共有。
 * - 起動時に /auth/refresh を呼んで Cookie からセッションを復元（再読み込みしてもログインが続く）
 * - can("mask:write") のように「権限」で画面の出し分けをする（ロール名で分岐しない）
 *   ※ 画面で隠すのは使いやすさのため。本当の防御はサーバー側の権限チェック（403）
 */
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, loginRequest, logoutRequest, refreshAccessToken, setAccessToken, setOnSessionExpired, type Me } from "./api";

type AuthState = {
  user: Me | null;
  loading: boolean;
  can: (perm: string) => boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
};

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const router = useRouter();

  const reload = useCallback(async () => {
    try {
      setUser(await api<Me>("/auth/me"));
    } catch {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    setOnSessionExpired(() => {
      setAccessToken(null);
      setUser(null);
      router.push("/login?expired=1");
    });
    (async () => {
      if (await refreshAccessToken()) await reload();
      setLoading(false);
    })();
  }, [router, reload]);

  const login = useCallback(async (email: string, password: string) => {
    await loginRequest(email, password);
    await reload();
  }, [reload]);

  const logout = useCallback(async () => {
    await logoutRequest();
    setUser(null);
    router.push("/login");
  }, [router]);

  const can = useCallback((perm: string) => !!user?.permissions.includes(perm), [user]);

  return <Ctx.Provider value={{ user, loading, can, login, logout }}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth must be inside AuthProvider");
  return c;
}

/** ログイン必須ページ用。perm を渡すとその権限がない人を追い返す */
export function useRequireAuth(perm?: string): Me | null {
  const { user, loading } = useAuth();
  const router = useRouter();
  const ok = !!user && (!perm || user.permissions.includes(perm));
  useEffect(() => {
    if (loading) return;
    if (!user) router.replace("/login");
    else if (!ok) router.replace("/");
  }, [loading, user, ok, router]);
  return ok ? user : null;
}
