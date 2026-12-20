"use client";
/**
 * ログイン状態をアプリ全体で共有する React Context。
 *
 * ページを再読み込みするとメモリ上のアクセストークンは消える。
 * そこで起動時に /api/auth/refresh を呼び、Cookie のリフレッシュトークンから
 * セッションを復元する（= ログイン状態が保たれているように見える）。
 */
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, loginRequest, logoutRequest, refreshAccessToken, setAccessToken, setOnSessionExpired, type User } from "./api";

type AuthState = {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const router = useRouter();

  useEffect(() => {
    setOnSessionExpired(() => {
      setAccessToken(null);
      setUser(null);
      router.push("/login?expired=1");
    });
    (async () => {
      if (await refreshAccessToken()) {
        try {
          setUser(await api<User>("/api/auth/me"));
        } catch {
          setUser(null);
        }
      }
      setLoading(false);
    })();
  }, [router]);

  const login = useCallback(async (email: string, password: string) => {
    await loginRequest(email, password);
    setUser(await api<User>("/api/auth/me"));
  }, []);

  const logout = useCallback(async () => {
    await logoutRequest();
    setUser(null);
    router.push("/login");
  }, [router]);

  return <AuthContext.Provider value={{ user, loading, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

/** ログイン必須ページで使う。未ログインならログイン画面へ。 */
export function useRequireAuth(): User | null {
  const { user, loading } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);
  return user;
}
