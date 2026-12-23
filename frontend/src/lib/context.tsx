// App-wide state: the signed-in session, the workspace (reference data and as-of date), and the page title.
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, SESSION_EXPIRED, setCSRF, type References, type Schema } from "./api";
import { today } from "./format";

type User = Schema["User"];

function required<T>(value: T | null, name: string): T {
  if (!value) throw Error(name + " is only available inside its provider.");
  return value;
}

// --- Session -----------------------------------------------------------------------------------

type Session = {
  user: User | null;
  loading: boolean;
  error: Error | null;
  authenticate: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  retry: () => void;
};
const SessionContext = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const queries = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);
  const [attempt, setAttempt] = useState(0);

  const signIn = useCallback(
    (signedIn: User | null) => {
      setCSRF(signedIn?.csrf_token ?? "");
      setUser(signedIn);
      queries.clear();
    },
    [queries],
  );

  // Resume an existing session on load (and on retry after a connection error).
  useEffect(() => {
    let live = true;
    async function resume() {
      try {
        const current = await api<User>("/auth/session");
        if (live) {
          signIn(current);
          setError(null);
        }
      } catch (failure) {
        if (!live) return;
        signIn(null);
        // 401 just means "not signed in"; anything else is worth showing.
        setError(failure instanceof ApiError && failure.status === 401 ? null : (failure as Error));
      } finally {
        if (live) setLoading(false);
      }
    }
    resume();
    return () => {
      live = false;
    };
  }, [attempt, signIn]);

  useEffect(() => {
    const expired = () => signIn(null);
    window.addEventListener(SESSION_EXPIRED, expired);
    return () => window.removeEventListener(SESSION_EXPIRED, expired);
  }, [signIn]);

  const session: Session = {
    user,
    loading,
    error,
    async authenticate(email, password) {
      signIn(await api<User>("/auth/login", { method: "POST", body: { email, password } }));
      setError(null);
    },
    async logout() {
      await api("/auth/logout", { method: "POST" });
      signIn(null);
    },
    retry() {
      setLoading(true);
      setAttempt((n) => n + 1);
    },
  };
  return <SessionContext.Provider value={session}>{children}</SessionContext.Provider>;
}

export const useSession = () => required(useContext(SessionContext), "Session");

// --- Workspace ---------------------------------------------------------------------------------

type Workspace = {
  refs: References | undefined;
  asOf: string;
  setAsOf: (date: string) => void;
  loading: boolean;
  error: Error | null;
};
const WorkspaceContext = createContext<Workspace | null>(null);

/** Reference data (countries, departments, titles, grades) and the date every page reports on. */
export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [asOf, setAsOf] = useState(today);
  const references = useQuery({
    queryKey: ["references"],
    queryFn: ({ signal }) => api<References>("/reference-data", { signal }),
  });
  const workspace = {
    refs: references.data,
    asOf,
    setAsOf,
    loading: references.isPending,
    error: references.error,
  };
  return <WorkspaceContext.Provider value={workspace}>{children}</WorkspaceContext.Provider>;
}

export const useWorkspace = () => required(useContext(WorkspaceContext), "Workspace");

/** Refetch every query after a write. */
export function useInvalidate() {
  const queries = useQueryClient();
  return () => queries.invalidateQueries();
}

// --- Page title --------------------------------------------------------------------------------

export const PageTitle = createContext<(title?: string) => void>(() => {});

/** Override the top bar title while the calling page is shown. */
export function usePageTitle(title?: string) {
  const setTitle = useContext(PageTitle);
  useLayoutEffect(() => {
    setTitle(title);
    return () => setTitle();
  }, [setTitle, title]);
}
