import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, errorMessage, formatDateTime } from "../api";
import { ErrorBox } from "../components/Form";
import type { Inspection, InspectionBrief } from "../protocol/types";
import { LIVE } from "../live";

interface ListResponse {
  items: InspectionBrief[];
  permissions: string[];
  distribution: { id: string; name: string; project_id: string; project_name: string };
}

export const REASON_LABELS: Record<string, string> = {
  neuanlage: "Neuanlage", erweiterung: "Erweiterung", aenderung: "Änderung", instandsetzung: "Instandsetzung",
  wiederholung: "Wiederholungsprüfung",
};

export default function InspectionsPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { data, isLoading, error: loadError } = useQuery({
    queryKey: ["inspections", id],
    queryFn: () => api<ListResponse>(`/api/distributions/${id}/inspections`),
    ...LIVE,
  });
  if (isLoading) return <p>Lade …</p>;
  if (loadError || !data) return <ErrorBox error={errorMessage(loadError)} />;
  const canEdit = data.permissions.includes("measurement.edit");
  const d = data.distribution;

  async function create(copyFrom?: string) {
    setBusy(true);
    setError(null);
    try {
      const res = await api<Inspection>(`/api/distributions/${id}/inspections`, {
        method: "POST", body: copyFrom ? { copy_from: copyFrom } : {},
      });
      navigate(`/protokolle/${res.id}`);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  return (
    <div>
      <nav className="breadcrumb">
        <Link to="/">Projekte</Link> <span>›</span> <Link to={`/projekte/${d.project_id}`}>{d.project_name}</Link>{" "}
        <span>›</span> <Link to={`/verteilungen/${d.id}`}>{d.name}</Link> <span>›</span> <span>Messprotokolle</span>
      </nav>
      <div className="page-head">
        <h1>Messprotokolle · {d.name}</h1>
        {canEdit && (
          <div className="btn-row">
            {data.items[0] && (
              <button className="btn" disabled={busy} onClick={() => create(data.items[0].id)}>
                Wiederholungsprüfung (Kopf übernehmen)
              </button>
            )}
            <button className="btn btn-primary" disabled={busy} onClick={() => create()}>
              Neues Protokoll
            </button>
          </div>
        )}
      </div>
      <ErrorBox error={error} />
      {!data.items.length ? (
        <div className="empty">
          Noch kein Prüfprotokoll. {canEdit ? "Mit „Neues Protokoll“ anlegen – die Stromkreise kommen aus der Legende." : ""}
        </div>
      ) : (
        <div className="card-list">
          {data.items.map((i) => (
            <div key={i.id} className="card-wrap">
              <Link to={`/protokolle/${i.id}`} className="card card-link">
              <div className="card-title">
                Nr. {i.number}
                <span className={`status status-${i.status}`}>{i.status === "abgeschlossen" ? "abgeschlossen" : "Entwurf"}</span>
              </div>
              <div className="card-meta">
                {REASON_LABELS[i.anlass] ?? "—"} · {i.pruefer || "Prüfer offen"} · Beginn {i.beginn || "—"}
              </div>
              <div className="card-foot">
                {i.ergebnis && (
                  <span className={i.ergebnis === "maengel" ? "err-text" : "ok-text"}>
                    {i.ergebnis === "maengel" ? "Mängel festgestellt" : "keine Mängel"}
                  </span>
                )}
                <span className="muted">
                  {i.closed_at ? `abgeschlossen ${formatDateTime(i.closed_at)}` : `geändert ${formatDateTime(i.updated_at)}`}
                </span>
              </div>
              </Link>
              <a className="btn btn-sm card-corner" href={`/api/inspections/${i.id}/protocol.pdf`} target="_blank"
                rel="noopener" title={`Protokoll ${i.number} als PDF`}>
                PDF
              </a>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
