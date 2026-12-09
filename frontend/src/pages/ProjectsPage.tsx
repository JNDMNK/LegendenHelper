import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ImportArchiveButton } from "../components/Backup";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ProjectSummary, ROLE_LABELS, STATUS_LABELS } from "../api";
import { useAuth } from "../auth";
import ProjectFormModal, { EMPTY_PROJECT } from "../components/ProjectForm";
import { LIVE } from "../live";
import TasksPanel from "../components/TasksPanel";

export default function ProjectsPage() {
  const { user, can } = useAuth();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("aktiv");
  const [creating, setCreating] = useState(false);
  const { data, isLoading, error } = useQuery({
    queryKey: ["projects"],
    queryFn: () => api<ProjectSummary[]>("/api/projects"),
    ...LIVE,
  });

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (data ?? []).filter((p) => {
      if (status === "aktiv" && (p.status === "archiviert" || p.status === "abgeschlossen")) return false;
      if (status !== "aktiv" && status !== "alle" && p.status !== status) return false;
      if (!q) return true;
      return [p.name, p.number, p.customer, p.city].some((s) => s?.toLowerCase().includes(q));
    });
  }, [data, search, status]);

  const canCreate = can("project.create") && !user?.is_superadmin;

  return (
    <div>
      <div className="page-head">
        <h1>Projekte</h1>
        {canCreate && (
          <div className="btn-row">
            <ImportArchiveButton url="/api/projects/import" label="Projekt importieren" kind="project"
              onDone={(r) => {
                void qc.invalidateQueries({ queryKey: ["projects"] });
                if (r.project_ids[0]) navigate(`/projekte/${r.project_ids[0]}`);
              }} />
            <button className="btn btn-primary" onClick={() => setCreating(true)}>
              + Neues Projekt
            </button>
          </div>
        )}
      </div>
      {!user?.is_superadmin && <TasksPanel />}
      <div className="toolbar">
        <input
          type="search"
          placeholder="Suchen (Name, Nummer, Kunde, Ort) …"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status-Filter">
          <option value="aktiv">Aktive</option>
          <option value="alle">Alle</option>
          {Object.entries(STATUS_LABELS).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </div>
      {isLoading && <p>Lade …</p>}
      {error && <div className="alert alert-error">{(error as Error).message}</div>}
      {data && filtered.length === 0 && (
        <div className="empty">
          {data.length === 0
            ? canCreate
              ? "Noch keine Projekte vorhanden. Lege dein erstes Projekt an."
              : "Dir sind noch keine Projekte zugewiesen."
            : "Keine Projekte für diesen Filter."}
        </div>
      )}
      <div className="card-list">
        {filtered.map((p) => (
          <Link key={p.id} to={`/projekte/${p.id}`} className="card card-link">
            <div className="card-title">
              {p.number && <span className="tag">{p.number}</span>}
              {p.name}
            </div>
            <div className="card-meta">{[p.customer, p.city].filter(Boolean).join(" · ") || "—"}</div>
            <div className="card-foot">
              <span className={`status status-${p.status}`}>{STATUS_LABELS[p.status] ?? p.status}</span>
              <span>{p.distribution_count} Verteilung(en)</span>
              <span className="muted">{ROLE_LABELS[p.my_role] ?? p.my_role}</span>
            </div>
          </Link>
        ))}
      </div>
      {creating && (
        <ProjectFormModal
          title="Neues Projekt"
          companyId={user?.company_id}
          initial={EMPTY_PROJECT}
          onClose={() => setCreating(false)}
          onSubmit={async (v) => {
            const p = await api<ProjectSummary>("/api/projects", { method: "POST", body: v });
            await qc.invalidateQueries({ queryKey: ["projects"] });
            navigate(`/projekte/${p.id}`);
          }}
        />
      )}
    </div>
  );
}
