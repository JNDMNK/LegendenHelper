import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Distribution, errorMessage, formatDateTime } from "../api";
import DistributionFormModal from "../components/DistributionForm";
import { ConfirmModal } from "../components/Modal";
import { LIVE } from "../live";

export default function DistributionPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const { data: d, isLoading, error } = useQuery({
    queryKey: ["distribution", id],
    queryFn: () => api<Distribution>(`/api/distributions/${id}`),
    ...LIVE,
  });

  if (isLoading) return <p>Lade …</p>;
  if (error || !d) return <div className="alert alert-error">{(error as Error)?.message ?? "Nicht gefunden"}</div>;
  const canEdit = d.permissions?.includes("distribution.edit");

  return (
    <div>
      <nav className="breadcrumb">
        <Link to="/">Projekte</Link> <span>›</span> <Link to={`/projekte/${d.project_id}`}>{d.project_name}</Link>{" "}
        <span>›</span> <span>{d.name}</span>
      </nav>
      <div className="page-head">
        <h1>{d.name}</h1>
        {canEdit && (
          <div className="btn-row">
            <button className="btn" onClick={() => setEditing(true)}>
              Bearbeiten
            </button>
            <button className="btn btn-danger-outline" onClick={() => setDeleting(true)}>
              Löschen
            </button>
          </div>
        )}
      </div>
      <section className="panel">
        <dl className="kv">
          <dt>Standort</dt>
          <dd>{d.location || "—"}</dd>
          <dt>Raum</dt>
          <dd>{d.room || "—"}</dd>
          <dt>Einspeisung</dt>
          <dd>{d.feed || "—"}</dd>
          <dt>Netzform</dt>
          <dd>{d.net_form}</dd>
          <dt>Zähler-Nr. / Stand</dt>
          <dd>{[d.meter_number, d.meter_reading].filter(Boolean).join(" / ") || "—"}</dd>
          {d.notes && (
            <>
              <dt>Zusatzbemerkung</dt>
              <dd className="pre">{d.notes}</dd>
            </>
          )}
        </dl>
      </section>
      <div className="tile-grid">
        <Link className="tile tile-link" to={`/verteilungen/${d.id}/legende`}>
          <h3>Legende</h3>
          <p className="muted">Schutzorgane und Stromkreise je Reihe bearbeiten, sortieren und nachverfolgen.</p>
        </Link>
        {d.permissions?.includes("import.run") ? (
          <Link className="tile tile-link" to={`/projekte/${d.project_id}/import?uv=${d.id}`}>
            <h3>Verteilerplan importieren</h3>
            <p className="muted">StriePlan-Projekt (.e-design) einlesen oder erneut importieren – mit Prüfansicht und Diff.</p>
          </Link>
        ) : (
          <div className="tile tile-disabled">
            <h3>Verteilerplan importieren</h3>
            <p className="muted">Keine Berechtigung zum Import.</p>
          </div>
        )}
        <Link className="tile tile-link" to={`/verteilungen/${d.id}/protokolle`}>
          <h3>Messprotokoll</h3>
          <p className="muted">Prüfprotokoll nach DIN VDE 0100-600: Messwerte mit Grenzwertprüfung, Besichtigen/Erproben, Unterschrift.</p>
        </Link>
      </div>

      <ImportVersions distributionId={d.id} />

      {editing && (
        <DistributionFormModal
          title="Verteilung bearbeiten"
          initial={{
            name: d.name,
            location: d.location,
            room: d.room,
            feed: d.feed,
            net_form: d.net_form,
            meter_number: d.meter_number,
            meter_reading: d.meter_reading,
            notes: d.notes,
          }}
          onClose={() => setEditing(false)}
          onSubmit={async (v) => {
            await api(`/api/distributions/${d.id}`, { method: "PATCH", body: v });
            await qc.invalidateQueries({ queryKey: ["distribution", id] });
            await qc.invalidateQueries({ queryKey: ["project", d.project_id] });
            setEditing(false);
          }}
        />
      )}
      {deleting && (
        <ConfirmModal
          title="Verteilung löschen?"
          text={`„${d.name}“ mit Legende und Messprotokoll wird endgültig gelöscht.`}
          error={deleteError}
          onClose={() => setDeleting(false)}
          onConfirm={async () => {
            try {
              await api(`/api/distributions/${d.id}`, { method: "DELETE" });
              await qc.invalidateQueries({ queryKey: ["project", d.project_id] });
              navigate(`/projekte/${d.project_id}`);
            } catch (e) {
              setDeleteError(errorMessage(e));
            }
          }}
        />
      )}
    </div>
  );
}

interface ImportVersion {
  id: string;
  version: number;
  filename: string;
  applied_by: string;
  created_at: string;
  import_id: string;
  summary: { added?: number; updated?: number; removed?: number };
}

function ImportVersions({ distributionId }: { distributionId: string }) {
  const { data } = useQuery({
    queryKey: ["distribution-imports", distributionId],
    queryFn: () => api<ImportVersion[]>(`/api/distributions/${distributionId}/imports`),
    ...LIVE,
  });
  if (!data?.length) return null;
  return (
    <section className="panel">
      <h2>Importierte Pläne (Versionen)</h2>
      <ul className="plain-list">
        {data.map((v) => (
          <li key={v.id} className="row-between">
            <span>
              <span className="tag">V{v.version}</span> <strong>{v.filename}</strong>{" "}
              <span className="muted small">
                {formatDateTime(v.created_at)} · {v.applied_by} · {v.summary.added ?? 0} neu, {v.summary.updated ?? 0} geändert,{" "}
                {v.summary.removed ?? 0} entfernt
              </span>
            </span>
            <a className="btn btn-ghost" href={`/api/imports/${v.import_id}/download`}>
              Original
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}
