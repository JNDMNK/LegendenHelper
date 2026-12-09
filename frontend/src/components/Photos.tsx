import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, formatDateTime, Photo } from "../api";
import Modal, { ConfirmModal } from "./Modal";
import { ErrorBox, Field, SelectField } from "./Form";
import { LIVE } from "../live";

export interface CircuitOption {
  id: string;
  label: string;
}

/** Fotodokumentation einer Verteilung: Aufnahme/Upload, Vorschau, Beschriftung, Zuordnung zum Stromkreis. */
export default function Photos({ distributionId, canEdit, circuits, circuitId, compact }: {
  distributionId: string;
  canEdit: boolean;
  /** Auswahl für die Zuordnung zu einem Stromkreis (optional) */
  circuits?: CircuitOption[];
  /** nur Fotos dieses Stromkreises zeigen; neue Fotos werden ihm zugeordnet */
  circuitId?: string;
  compact?: boolean;
}) {
  const qc = useQueryClient();
  const key = ["photos", distributionId];
  const { data } = useQuery({
    queryKey: key,
    queryFn: () => api<{ items: Photo[] }>(`/api/distributions/${distributionId}/photos`),
    ...LIVE,
  });
  const camera = useRef<HTMLInputElement>(null);
  const gallery = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Photo | null>(null);

  const items = (data?.items ?? []).filter((p) => !circuitId || p.circuit_id === circuitId);

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    setError(null);
    const list = Array.from(files);
    setBusy(list.length);
    try {
      for (const f of list) {
        const fd = new FormData();
        fd.append("file", f);
        if (circuitId) fd.append("circuit_id", circuitId);
        await api(`/api/distributions/${distributionId}/photos`, { method: "POST", body: fd });
        setBusy((n) => n - 1);
      }
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(0);
      if (camera.current) camera.current.value = "";
      if (gallery.current) gallery.current.value = "";
      await qc.invalidateQueries({ queryKey: key });
      await qc.invalidateQueries({ queryKey: ["distribution", distributionId] });
    }
  };

  return (
    <div className={compact ? "photos photos-compact" : "photos"}>
      {canEdit && (
        <div className="btn-row">
          <button className="btn" disabled={busy > 0} onClick={() => camera.current?.click()}>
            📷 Foto aufnehmen
          </button>
          <button className="btn btn-ghost" disabled={busy > 0} onClick={() => gallery.current?.click()}>
            Aus Galerie
          </button>
          {busy > 0 && <span className="muted small">Lade hoch … ({busy})</span>}
          <input ref={camera} type="file" accept="image/*" capture="environment" hidden
            onChange={(e) => void upload(e.target.files)} />
          <input ref={gallery} type="file" accept="image/jpeg,image/png,image/webp,image/heic" multiple hidden
            onChange={(e) => void upload(e.target.files)} />
        </div>
      )}
      <ErrorBox error={error} />
      {items.length ? (
        <ul className="photo-grid">
          {items.map((p) => (
            <li key={p.id}>
              <button className="photo-thumb" onClick={() => setOpen(p)} title={p.caption || "Foto öffnen"}>
                <img src={p.thumb_url} alt={p.caption || "Foto"} loading="lazy" />
                {p.in_report && <span className="photo-flag" title="Im Prüfprotokoll">PDF</span>}
              </button>
              {(p.caption || p.circuit_label) && (
                <span className="photo-cap small">
                  {p.circuit_label && !circuitId && <strong>{p.circuit_label} </strong>}
                  {p.caption}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">Noch keine Fotos.</p>
      )}
      {open && (
        <PhotoModal photo={open} canEdit={canEdit} circuits={circuits} onClose={() => setOpen(null)}
          onChanged={async () => {
            await qc.invalidateQueries({ queryKey: key });
            await qc.invalidateQueries({ queryKey: ["distribution", distributionId] });
          }} />
      )}
    </div>
  );
}

function PhotoModal({ photo, canEdit, circuits, onClose, onChanged }: {
  photo: Photo;
  canEdit: boolean;
  circuits?: CircuitOption[];
  onClose: () => void;
  onChanged: () => Promise<void>;
}) {
  const [caption, setCaption] = useState(photo.caption);
  const [inReport, setInReport] = useState(photo.in_report);
  const [circuit, setCircuit] = useState(photo.circuit_id ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await api(`/api/photos/${photo.id}`, {
        method: "PATCH",
        body: { caption, in_report: inReport, ...(circuit ? { circuit_id: circuit } : { clear_circuit: true }) },
      });
      await onChanged();
      onClose();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  if (deleting) {
    return (
      <ConfirmModal title="Foto löschen?" text="Das Foto wird endgültig gelöscht." error={error}
        onClose={() => setDeleting(false)}
        onConfirm={async () => {
          try {
            await api(`/api/photos/${photo.id}`, { method: "DELETE" });
            await onChanged();
            onClose();
          } catch (e) {
            setError(errorMessage(e));
          }
        }} />
    );
  }

  return (
    <Modal title={photo.caption || "Foto"} onClose={onClose} wide
      footer={canEdit ? (
        <>
          <button className="btn btn-danger-outline" onClick={() => setDeleting(true)}>Löschen</button>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose}>Abbrechen</button>
          <button className="btn btn-primary" disabled={saving} onClick={() => void save()}>Speichern</button>
        </>
      ) : undefined}>
      <a href={photo.url} target="_blank" rel="noopener" className="photo-full">
        <img src={photo.url} alt={photo.caption || "Foto"} />
      </a>
      <p className="muted small">
        {photo.width}×{photo.height} · {formatDateTime(photo.created_at)} · {photo.created_by}
      </p>
      {canEdit ? (
        <>
          <ErrorBox error={error} />
          <Field label="Beschriftung" maxLength={300} value={caption} onChange={(e) => setCaption(e.target.value)} />
          {circuits && circuits.length > 0 && (
            <SelectField label="Stromkreis" value={circuit} onChange={(e) => setCircuit(e.target.value)}
              options={[{ value: "", label: "— ganze Verteilung —" }, ...circuits.map((c) => ({ value: c.id, label: c.label }))]} />
          )}
          <label className="checkbox">
            <input type="checkbox" checked={inReport} onChange={(e) => setInReport(e.target.checked)} />
            Im Prüfprotokoll (PDF) als Fotodokumentation anhängen
          </label>
        </>
      ) : (
        photo.circuit_label && <p>Stromkreis: {photo.circuit_label}</p>
      )}
    </Modal>
  );
}
