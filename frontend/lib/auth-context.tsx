"use client";
/**
 * ログイン状態の共有。
 * - 起動時に /auth/refresh を呼んで Cookie からセッションを復元（再読み込みしてもログインが続く）
 * - login() は 2FA が必要なら { mfaToken } を返す → 画面が認証コード入力に切り替わる
 */
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, loginRequest, logoutRequest, refreshAccessToken, setAccessToken, setOnSessionExpired, type User } from "./api";

type AuthState = {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<{ mfaToken?: string }>;
  completeLogin: (accessToken: string) => Promise<void>;
  logout: () => Promise<void>;
  reload: () => Promise<void>;
};

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const router = useRouter();

  const reload = useCallback(async () => {
    try {
      setUser(await api<User>("/auth/me"));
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
    const t = await loginRequest(email, password);
    if (t.mfa_required && t.mfa_token) return { mfaToken: t.mfa_token };
    await reload();
    return {};
  }, [reload]);

  const completeLogin = useCallback(async (token: string) => {
    setAccessToken(token);
    await reload();
  }, [reload]);

  const logout = useCallback(async () => {
    await logoutRequest();
    setUser(null);
    router.push("/");
  }, [router]);

  return <Ctx.Provider value={{ user, loading, login, completeLogin, logout, reload }}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth must be inside AuthProvider");
  return c;
}

/** ログイン必須ページ用。roles を渡すと管理者専用などにできる */
export function useRequireAuth(roles?: User["role"][]): User | null {
  const { user, loading } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (loading) return;
    if (!user) router.replace("/login");
    else if (roles && !roles.includes(user.role)) router.replace("/");
  }, [loading, user, router, roles]);
  return user && (!roles || roles.includes(user.role)) ? user : null;
}
