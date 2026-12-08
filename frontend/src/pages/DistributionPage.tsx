import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Distribution, errorMessage } from "../api";
import DistributionFormModal from "../components/DistributionForm";
import { ConfirmModal } from "../components/Modal";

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
        <div className="tile tile-disabled">
          <h3>Verteilerplan importieren</h3>
          <p className="muted">StriePlan-, PDF- und Foto-Import folgen in Meilenstein 4/5.</p>
        </div>
        <div className="tile tile-disabled">
          <h3>Messprotokoll</h3>
          <p className="muted">Folgt in Meilenstein 6.</p>
        </div>
      </div>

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
