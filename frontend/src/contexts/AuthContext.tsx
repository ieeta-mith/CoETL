"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { useRouter } from "next/navigation";
import { apiClient } from "@/services/api";

export interface User {
  id: string;
  email: string;
  full_name?: string | null;
}

interface AuthContextType {
  user: User | null;
  token: string | null;
  loading: boolean;
  login: (token: string, user: User) => void;
  logout: () => Promise<void>;
  isAuthenticated: boolean;
}

const TOKEN_KEY = "coetl_access_token";
const USER_KEY = "coetl_user";

// The session lives in the tab: it is gone when the tab closes, and a second tab signs in as
// whoever it likes. Nothing is left behind in storage that outlives the tab.
function readStored(): { token: string; user: User } | null {
  try {
    const token = sessionStorage.getItem(TOKEN_KEY);
    const user = sessionStorage.getItem(USER_KEY);
    return token && user ? { token, user: JSON.parse(user) as User } : null;
  } catch {
    return null;
  }
}

function writeStored(token: string | null, user: User | null) {
  try {
    if (token && user) {
      sessionStorage.setItem(TOKEN_KEY, token);
      sessionStorage.setItem(USER_KEY, JSON.stringify(user));
    } else {
      sessionStorage.removeItem(TOKEN_KEY);
      sessionStorage.removeItem(USER_KEY);
    }
  } catch {
    // Storage can be unavailable; the session then lasts until the page is reloaded.
  }
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const router = useRouter();

  const clearSession = useCallback(() => {
    writeStored(null, null);
    apiClient.setAuth(null);
    setToken(null);
    setUser(null);
  }, []);

  // A 401 on any request ends the session and sends the user back to sign in.
  const endSession = useCallback(() => {
    clearSession();
    router.push("/auth/login");
  }, [clearSession, router]);

  const login = useCallback(
    (newToken: string, newUser: User) => {
      writeStored(newToken, newUser);
      apiClient.setAuth(newToken, endSession);
      setToken(newToken);
      setUser(newUser);
    },
    [endSession]
  );

  const logout = useCallback(async () => {
    try {
      if (token) await apiClient.post("/api/auth/signout");
    } catch {
      // The session is ended here whether or not the server could be told.
    }
    endSession();
  }, [token, endSession]);

  // Pick the session back up after a reload, then confirm with the server that it is still good.
  useEffect(() => {
    const stored = readStored();
    if (stored) {
      apiClient.setAuth(stored.token, endSession);
      // eslint-disable-next-line react-hooks/set-state-in-effect -- reading browser storage after mount
      setToken(stored.token);
      setUser(stored.user);
      apiClient.get("/api/auth/me").catch(() => {});
    }
    setLoading(false);
  }, [endSession]);

  const value = useMemo(
    () => ({ user, token, loading, login, logout, isAuthenticated: !!token && !!user }),
    [user, token, loading, login, logout]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}

// Wraps a page that needs a signed-in user: it waits for the session to be read, then either
// renders the page or sends the visitor to sign in.
export function withAuth<P extends object>(WrappedComponent: React.ComponentType<P>) {
  return function AuthenticatedComponent(props: P) {
    const { isAuthenticated, loading } = useAuth();
    const router = useRouter();

    useEffect(() => {
      if (!loading && !isAuthenticated) router.push("/auth/login");
    }, [isAuthenticated, loading, router]);

    if (loading) {
      return (
        <div className="flex h-[calc(100vh-4rem)] items-center justify-center">
          <div className="loading loading-spinner loading-lg"></div>
        </div>
      );
    }

    return isAuthenticated ? <WrappedComponent {...props} /> : null;
  };
}
