import { Suspense, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { ErrorBoundary } from "./ErrorBoundary";
import { UpdateBanner } from "./UpdateBanner";
import { OfflineSync } from "../offline/OfflineSync";
import { useAuth } from "../auth";
import { ROLE_LABELS } from "../api";
import { ThemeToggle } from "./ThemeToggle";

export default function Layout() {
  const { user, logout, can } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const roleLabel = user?.is_superadmin ? "Superadmin" : ROLE_LABELS[user?.role ?? ""];

  return (
    <div className="app">
      <header className="topbar">
        <button className="icon-btn menu-btn" aria-label="Menü" onClick={() => setOpen(!open)}>
          ☰
        </button>
        <NavLink to="/" className="brand" onClick={() => setOpen(false)}>
          <img src="/favicon.svg" alt="" width={28} height={28} />
          <span>LegendenHelper</span>
        </NavLink>
        <div className="topbar-user">
          <span className="user-name">{user?.name || user?.email}</span>
          <span className="user-meta">
            {roleLabel}
            {user?.company_name ? ` · ${user.company_name}` : ""}
          </span>
        </div>
        <ThemeToggle />
      </header>
      <div className="body">
        <nav className={`sidebar ${open ? "open" : ""}`} onClick={() => setOpen(false)}>
          <div className="sidebar-user">
            <span className="user-name">{user?.name || user?.email}</span>
            <span className="user-meta">
              {roleLabel}
              {user?.company_name ? ` · ${user.company_name}` : ""}
            </span>
          </div>
          <NavLink to="/" end>
            Projekte
          </NavLink>
          {(can("company.users") || can("devices.edit") || can("customers.edit") || can("instance.admin")) && <div className="nav-section">Verwaltung</div>}
          {can("instance.admin") && <NavLink to="/verwaltung/firmen">Firmen</NavLink>}
          {can("company.users") && !user?.is_superadmin && <NavLink to="/verwaltung/nutzer">Nutzer</NavLink>}
          {can("company.settings") && !user?.is_superadmin && <NavLink to="/verwaltung/firma">Firmendaten</NavLink>}
          {can("customers.edit") && !user?.is_superadmin && <NavLink to="/verwaltung/kunden">Kunden</NavLink>}
          {can("devices.edit") && !user?.is_superadmin && <NavLink to="/verwaltung/messgeraete">Messgeräte</NavLink>}
          {can("company.audit") && <NavLink to="/verwaltung/audit">Audit-Log</NavLink>}
          <div className="nav-section">Persönlich</div>
          <NavLink to="/konto">Mein Konto</NavLink>
          <button
            className="link-btn"
            onClick={async () => {
              if (await logout()) navigate("/login", { replace: true });
            }}
          >
            Abmelden
          </button>
          <AppVersion />
        </nav>
        {open && <div className="sidebar-backdrop" onClick={() => setOpen(false)} aria-hidden="true" />}
        <main className="content">
          <OfflineSync />
          <ErrorBoundary resetKey={location.pathname}>
            <Suspense fallback={<p className="muted">Lade …</p>}>
              <Outlet />
            </Suspense>
          </ErrorBoundary>
        </main>
        <UpdateBanner />
      </div>
    </div>
  );
}

/** Versionsnummer des laufenden Servers (aus /api/health). */
function AppVersion() {
  const { data } = useQuery({
    queryKey: ["version"],
    queryFn: async () => ((await (await fetch("/api/health")).json()) as { version?: string }).version ?? "",
    staleTime: 10 * 60 * 1000,
  });
  if (!data) return null;
  return <div className="app-version">Version {data}</div>;
}
