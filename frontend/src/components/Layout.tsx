import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { ROLE_LABELS } from "../api";

export default function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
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
      </header>
      <div className="body">
        <nav className={`sidebar ${open ? "open" : ""}`} onClick={() => setOpen(false)}>
          <NavLink to="/" end>
            Projekte
          </NavLink>
          <NavLink to="/konto">Mein Konto</NavLink>
          <button
            className="link-btn"
            onClick={async () => {
              await logout();
              navigate("/login");
            }}
          >
            Abmelden
          </button>
        </nav>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
