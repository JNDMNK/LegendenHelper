import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient } from "@tanstack/react-query";
import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import { createSyncStoragePersister } from "@tanstack/query-sync-storage-persister";
import { AuthProvider } from "./auth";
import App from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import "./styles.css";
import { initTheme } from "./theme";

initTheme();

const queryClient = new QueryClient({
  // gcTime lang genug, damit offline gespeicherte Daten nicht vorzeitig verworfen werden
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, gcTime: 1000 * 60 * 60 * 24 * 14 } },
});

// Offline-Lesecache: nur die Daten, die man auf der Baustelle braucht (Projekte, UVs, Legende, Protokolle)
const OFFLINE_KEYS = new Set(["me", "dashboard", "defects", "photos", "projects", "project", "distribution", "legend",
  "inspections", "inspection", "protocol-definition", "devices"]);
const persister = createSyncStoragePersister({ storage: window.localStorage, key: "lh-cache-v1", throttleTime: 1500 });
const persistOptions = {
  persister,
  maxAge: 1000 * 60 * 60 * 24 * 14,
  buster: "1",
  dehydrateOptions: {
    shouldDehydrateQuery: (q: { queryKey: readonly unknown[]; state: { status: string } }) =>
      q.state.status === "success" && OFFLINE_KEYS.has(String(q.queryKey[0])),
  },
};

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <PersistQueryClientProvider client={queryClient} persistOptions={persistOptions}>
      <BrowserRouter>
        <AuthProvider>
          <ErrorBoundary>
            <App />
          </ErrorBoundary>
        </AuthProvider>
      </BrowserRouter>
    </PersistQueryClientProvider>
  </React.StrictMode>,
);
