import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Defect, errorMessage, formatDateTime } from "../api";
import { LIVE } from "../live";
import Modal, { ConfirmModal } from "../components/Modal";
import { ErrorBox, Field, TextArea } from "../components/Form";
import { PdfButton } from "../components/PdfButton";
import { MailButton } from "../components/MailButton";

interface DefectList {
  items: Defect[];
  permissions: string[];
  inspections: { id: string; number: string }[];
  distribution: { id: string; name: string; project_id: string; project_name: string };
}

const KIND_LABELS: Record<string, string> = {
  grenzwert: "Messwert",
  besichtigung: "Besichtigen/Erproben",
  freitext: "Prüfergebnis",
  manuell: "Manuell",
};

export default function DefectsPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const key = ["defects", id];
  const [filter, setFilter] = useState<"offen" | "alle">("offen");
  const [editing, setEditing] = useState<Defect | "new" | null>(null);
  const { data, isLoading, error } = useQuery({
    queryKey: key,
    queryFn: () => api<DefectList>(`/api/distributions/${id}/defects`),
    ...LIVE,
  });
  if (isLoading) return <p>Lade …</p>;
  if (error || !data) return <div className="alert alert-error">{(error as Error)?.message ?? "Nicht gefunden"}</div>;

  const d = data.distribution;
  const canEdit = data.permissions.includes("measurement.edit");
  const open = data.items.filter((x) => x.status === "offen");
  const items = filter === "offen" ? open : data.items;
  const refresh = async () => {
    await qc.invalidateQueries({ queryKey: key });
    await qc.invalidateQueries({ queryKey: ["distribution", id] });
    await qc.invalidateQueries({ queryKey: ["dashboard"] });
  };

  return (
    <div>
      <nav className="breadcrumb">
        <Link to="/">Projekte</Link> <span>›</span> <Link to={`/projekte/${d.project_id}`}>{d.project_name}</Link>{" "}
        <span>›</span> <Link to={`/verteilungen/${d.id}`}>{d.name}</Link> <span>›</span> <span>Mängel</span>
      </nav>
      <div className="page-head">
        <h1>Mängelliste</h1>
        <div className="btn-row">
          {canEdit && (
            <button className="btn btn-primary" onClick={() => setEditing("new")}>
              + <span className="hide-mobile">Mangel</span>
            </button>
          )}
          <PdfButton href={`/api/distributions/${d.id}/defects.pdf${filter === "offen" ? "?open_only=true" : ""}`}
            label="PDF" />
          <MailButton endpoint={`/api/distributions/${d.id}/defects/mail`} />
        </div>
      </div>
      <p className="muted small">
        Mängel aus abgeschlossenen Prüfprotokollen (Grenzwertverletzungen, „nicht in Ordnung“ beim Besichtigen/Erproben,
        Freitext „Festgestellte Mängel“) werden automatisch übernommen. Weitere Mängel können manuell ergänzt werden.
      </p>
      <div className="seg" role="tablist">
        <button className={filter === "offen" ? "seg-btn on" : "seg-btn"} onClick={() => setFilter("offen")}>
          Offen ({open.length})
        </button>
        <button className={filter === "alle" ? "seg-btn on" : "seg-btn"} onClick={() => setFilter("alle")}>
          Alle ({data.items.length})
        </button>
      </div>
      {items.length === 0 ? (
        <section className="panel">
          <p className="muted">{filter === "offen" ? "Keine offenen Mängel. 👍" : "Keine Mängel erfasst."}</p>
        </section>
      ) : (
        <ul className="defect-list">
          {items.map((x) => (
            <DefectItem key={x.id} defect={x} canEdit={canEdit} onEdit={() => setEditing(x)} onChanged={refresh} />
          ))}
        </ul>
      )}
      {editing && (
        <DefectModal distributionId={d.id} defect={editing === "new" ? null : editing}
          onClose={() => setEditing(null)} onSaved={refresh} />
      )}
    </div>
  );
}

function DefectItem({ defect: x, canEdit, onEdit, onChanged }: {
  defect: Defect;
  canEdit: boolean;
  onEdit: () => void;
  onChanged: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toggle = async () => {
    setBusy(true);
    setError(null);
    try {
      await api(`/api/defects/${x.id}`, { method: "PATCH", body: { status: x.status === "offen" ? "behoben" : "offen" } });
      await onChanged();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const fixed = x.status === "behoben";
  return (
    <li className={fixed ? "defect defect-fixed" : "defect"}>
      <div className="defect-main">
        <div className="defect-meta small">
          <span className={fixed ? "tag tag-ok" : "tag tag-warn"}>{fixed ? "Behoben" : "Offen"}</span>{" "}
          <span className="muted">
            {KIND_LABELS[x.kind] ?? x.kind}
            {x.inspection_number && ` · Protokoll ${x.inspection_number}`}
            {x.location && ` · ${x.location}`}
          </span>
        </div>
        <div className="defect-text">{x.text}</div>
        {x.note && <div className="small muted pre">Bemerkung: {x.note}</div>}
        {fixed && x.fixed_at && (
          <div className="small muted">
            Behoben {formatDateTime(x.fixed_at)}
            {x.fixed_by && ` · ${x.fixed_by}`}
          </div>
        )}
        <ErrorBox error={error} />
      </div>
      {canEdit && (
        <div className="defect-actions">
          <button className={fixed ? "btn btn-ghost" : "btn"} disabled={busy} onClick={() => void toggle()}>
            {fixed ? "Wieder öffnen" : "✓ Behoben"}
          </button>
          <button className="btn btn-ghost" onClick={onEdit} aria-label="Bearbeiten">✎</button>
        </div>
      )}
    </li>
  );
}

function DefectModal({ distributionId, defect, onClose, onSaved }: {
  distributionId: string;
  defect: Defect | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const manual = !defect || defect.manual;
  const [text, setText] = useState(defect?.text ?? "");
  const [location, setLocation] = useState(defect?.location ?? "");
  const [note, setNote] = useState(defect?.note ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      if (!defect) {
        const created = await api<Defect>(`/api/distributions/${distributionId}/defects`, {
          method: "POST", body: { text, location },
        });
        if (note.trim()) await api(`/api/defects/${created.id}`, { method: "PATCH", body: { note } });
      } else {
        await api(`/api/defects/${defect.id}`, {
          method: "PATCH", body: manual ? { text, location, note } : { note },
        });
      }
      await onSaved();
      onClose();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  if (deleting && defect) {
    return (
      <ConfirmModal title="Mangel löschen?" text="Der manuell erfasste Mangel wird gelöscht." error={error}
        onClose={() => setDeleting(false)}
        onConfirm={async () => {
          try {
            await api(`/api/defects/${defect.id}`, { method: "DELETE" });
            await onSaved();
            onClose();
          } catch (e) {
            setError(errorMessage(e));
          }
        }} />
    );
  }

  return (
    <Modal title={defect ? "Mangel bearbeiten" : "Mangel erfassen"} onClose={onClose}
      footer={
        <>
          {defect?.manual && (
            <button className="btn btn-danger-outline" onClick={() => setDeleting(true)}>Löschen</button>
          )}
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose}>Abbrechen</button>
          <button className="btn btn-primary" disabled={saving || !text.trim()} onClick={() => void save()}>
            Speichern
          </button>
        </>
      }>
      <ErrorBox error={error} />
      {manual ? (
        <>
          <TextArea label="Mangel" required rows={3} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
          <Field label="Ort / Stromkreis" maxLength={300} value={location} onChange={(e) => setLocation(e.target.value)}
            placeholder="z. B. -1F3 Steckdosen Küche" />
        </>
      ) : (
        <p className="muted">
          {defect.location && <strong>{defect.location}: </strong>}
          {defect.text}
          <br />
          <span className="small">Aus Protokoll {defect.inspection_number} übernommen – Text nicht änderbar.</span>
        </p>
      )}
      <TextArea label="Bemerkung (z. B. Maßnahme)" rows={2} maxLength={1000} value={note}
        onChange={(e) => setNote(e.target.value)} />
    </Modal>
  );
}
