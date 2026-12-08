import { useQuery } from "@tanstack/react-query";
import { api, ProjectSummary, ROLE_LABELS, STATUS_LABELS } from "../api";
import { useAuth } from "../auth";

export default function ProjectsPage() {
  const { user } = useAuth();
  const { data, isLoading, error } = useQuery({
    queryKey: ["projects"],
    queryFn: () => api<ProjectSummary[]>("/api/projects"),
  });

  return (
    <div>
      <div className="page-head">
        <h1>Projekte</h1>
      </div>
      {isLoading && <p>Lade …</p>}
      {error && <div className="alert alert-error">{(error as Error).message}</div>}
      {data && data.length === 0 && (
        <div className="empty">
          {user?.permissions.includes("project.create")
            ? "Noch keine Projekte vorhanden."
            : "Dir sind noch keine Projekte zugewiesen."}
        </div>
      )}
      <div className="card-list">
        {data?.map((p) => (
          <div key={p.id} className="card">
            <div className="card-title">
              {p.number && <span className="tag">{p.number}</span>}
              {p.name}
            </div>
            <div className="card-meta">
              {[p.customer, p.city].filter(Boolean).join(" · ") || "—"}
            </div>
            <div className="card-foot">
              <span className={`status status-${p.status}`}>{STATUS_LABELS[p.status] ?? p.status}</span>
              <span>{p.distribution_count} Verteilung(en)</span>
              <span className="muted">{ROLE_LABELS[p.my_role] ?? p.my_role}</span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
