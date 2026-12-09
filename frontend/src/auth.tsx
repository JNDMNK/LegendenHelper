import { createContext, ReactNode, useContext, useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, Me } from "./api";
import { getOutbox, setOutboxUser } from "./offline/outbox";

const CACHE_OWNER = "lh-cache-owner";

interface AuthState {
  user: Me | null;
  loading: boolean;
  refresh: () => Promise<void>;
  logout: () => Promise<boolean>;
  can: (perm: string) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api<Me>("/api/auth/me");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: 60_000,
  });

  // Offline-Cache gehört genau einer Person: bei Nutzerwechsel oder abgelaufener Anmeldung verwerfen
  useEffect(() => {
    if (data === undefined) return; // noch unbekannt (z. B. offline beim Start)
    const owner = localStorage.getItem(CACHE_OWNER);
    const id = data?.id ?? "";
    if (owner !== id) {
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
      if (id) localStorage.setItem(CACHE_OWNER, id);
      else localStorage.removeItem(CACHE_OWNER);
    }
    setOutboxUser(id || null);
  }, [data, qc]);

  const value: AuthState = {
    user: data ?? null,
    loading: isLoading,
    refresh: async () => {
      await qc.invalidateQueries({ queryKey: ["me"] });
    },
    logout: async () => {
      const waiting = getOutbox().entries.length;
      if (waiting && !window.confirm(`${waiting} offline erfasste Änderung(en) wurden noch nicht übertragen und gehen beim `
        + "Abmelden auf diesem Gerät nicht verloren, werden aber erst nach erneuter Anmeldung gesendet. Trotzdem abmelden?")) {
        return false;
      }
      try {
        await api("/api/auth/logout", { method: "POST" });
      } catch {
        /* Sitzung schon abgelaufen oder offline: lokal trotzdem abmelden */
      }
      // „me“ nicht entfernen, sondern auf null setzen: die Anzeige beobachtet genau diesen Eintrag. (Vorher
      // entfernte clear() ihn, ein neu angelegter wurde nicht beobachtet → man blieb scheinbar angemeldet.)
      qc.setQueryData(["me"], null);
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
      try {
        localStorage.removeItem("lh-cache-v1"); // Offline-Lesecache des Nutzers vom Gerät entfernen
      } catch {
        /* egal */
      }
      return true;
    },
    can: (perm) => !!data?.permissions.includes(perm),
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth außerhalb von AuthProvider");
  return ctx;
}
