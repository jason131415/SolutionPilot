"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import { usePathname } from "next/navigation";
import { ThemeProvider } from "next-themes";
import { Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  setTokens,
} from "@/lib/auth";
import type { AuthUser, OrgBrief, RegisterPayload } from "@/lib/types";

interface AuthState {
  user: AuthUser | null;
  org: OrgBrief | null;
  /** true until the initial session check (/auth/me) settles */
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: RegisterPayload) => Promise<void>;
  logout: () => Promise<void>;
  /** Sprint 24: change password; on success the session is cleared locally
   * (all server-side tokens die) and the user is sent back to /login. */
  changePassword: (oldPassword: string, newPassword: string) => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within <Providers>");
  return ctx;
}

export function Providers({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const isLogin = pathname.startsWith("/login");
  const [user, setUser] = useState<AuthUser | null>(null);
  const [org, setOrg] = useState<OrgBrief | null>(null);
  const [loading, setLoading] = useState(true);

  // initial session check: no token -> redirect to /login; token -> verify /me.
  // state updates happen only in async callbacks (never synchronously in the
  // effect body), which keeps hydration consistent and satisfies the
  // react-hooks/set-state-in-effect rule.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!getAccessToken()) {
        if (!cancelled && !isLogin) window.location.replace("/login");
        return;
      }
      try {
        const me = await api.me();
        if (cancelled) return;
        setUser(me.user);
        setOrg(me.organization);
      } catch {
        if (cancelled) return;
        clearTokens();
        if (!isLogin) window.location.replace("/login");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [isLogin]);

  async function afterAuth() {
    const me = await api.me();
    setUser(me.user);
    setOrg(me.organization);
    setLoading(false);
  }

  const login = useCallback(async (email: string, password: string) => {
    const pair = await api.login({ email, password });
    setTokens(pair.access_token, pair.refresh_token);
    await afterAuth();
  }, []);

  const register = useCallback(async (payload: RegisterPayload) => {
    const pair = await api.register(payload);
    setTokens(pair.access_token, pair.refresh_token);
    await afterAuth();
  }, []);

  const logout = useCallback(async () => {
    const refresh = getRefreshToken();
    if (refresh) {
      try {
        await api.logout(refresh);
      } catch {
        // revocation is best-effort; local tokens are cleared regardless
      }
    }
    clearTokens();
    setUser(null);
    setOrg(null);
    if (!isLogin) window.location.replace("/login");
  }, [isLogin]);

  const changePassword = useCallback(
    async (oldPassword: string, newPassword: string) => {
      await api.changePassword(oldPassword, newPassword);
      clearTokens();
      setUser(null);
      setOrg(null);
      if (!isLogin) window.location.replace("/login");
    },
    [isLogin],
  );

  return (
    <ThemeProvider attribute="class" defaultTheme="light" enableSystem={false}>
      <AuthContext.Provider
        value={{ user, org, loading, login, register, logout, changePassword }}
      >
        {isLogin || !loading ? (
          children
        ) : (
          <div className="flex min-h-screen w-full items-center justify-center">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        )}
      </AuthContext.Provider>
    </ThemeProvider>
  );
}
