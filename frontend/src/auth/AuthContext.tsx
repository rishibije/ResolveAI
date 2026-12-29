import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ApiError, api, setAccessToken, setUnauthorizedHandler } from "../lib/api";
import type { AuthenticatedUser } from "../types";

interface AuthContextValue {
  user: AuthenticatedUser | null;
  isInitializing: boolean;
  isBusy: boolean;
  notice: string;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthenticatedUser | null>(null);
  const [isInitializing, setIsInitializing] = useState(true);
  const [isBusy, setIsBusy] = useState(false);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    setAccessToken(null);
    setUnauthorizedHandler(() => {
      setAccessToken(null);
      setUser(null);
      setNotice("Your session expired or is no longer valid. Please sign in again.");
    });
    setIsInitializing(false);
    return () => setUnauthorizedHandler(null);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    setIsBusy(true);
    setNotice("");
    try {
      const tokenResponse = await api.login(email, password);
      setAccessToken(tokenResponse.access_token);
      const currentUser = await api.currentUser();
      setUser(currentUser);
    } catch (error) {
      setAccessToken(null);
      setUser(null);
      throw error;
    } finally {
      setIsBusy(false);
    }
  }, []);

  const logout = useCallback(async () => {
    setIsBusy(true);
    setNotice("");
    try {
      await api.logout();
    } catch (error) {
      const detail =
        error instanceof ApiError
          ? error.message
          : "The logout endpoint could not be reached.";
      setNotice(`Signed out in this browser. ${detail}`);
    } finally {
      setAccessToken(null);
      setUser(null);
      setIsBusy(false);
    }
  }, []);

  const value = useMemo(
    () => ({ user, isInitializing, isBusy, notice, login, logout }),
    [user, isInitializing, isBusy, notice, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within AuthProvider.");
  }
  return context;
}
