import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Company, errorMessage } from "../../api";
import { useAuth } from "../../auth";
import { useCompanyContext } from "../../companyContext";
import { ErrorBox, Field } from "../../components/Form";
import Modal, { ConfirmModal } from "../../components/Modal";
import { Device, deviceLabel, formatDate, useDevices } from "../../devices";

function DeviceModal({ companyId, device, onClose, onSaved }: {
  companyId: string; device: Device | null; onClose: () => void; onSaved: () => void;
}) {
  const [v, setV] = useState({
    manufacturer: device?.manufacturer ?? "",
    model: device?.model ?? "",
    serial_number: device?.serial_number ?? "",
    calibrated_until: device?.calibrated_until ?? "",
    note: device?.note ?? "",
    active: device?.active ?? true,
  });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = { ...v, calibrated_until: v.calibrated_until || null };
    try {
      if (device) await api(`/api/companies/${companyId}/devices/${device.id}`, { method: "PATCH", body });
      else await api(`/api/companies/${companyId}/devices`, { method: "POST", body });
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal
      title={device ? "Messgerät bearbeiten" : "Messgerät anlegen"}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>Abbrechen</button>
          <button className="btn btn-primary" form="device-form" disabled={busy}>Speichern</button>
        </>
      }
    >
      <form id="device-form" onSubmit={submit}>
        <ErrorBox error={error} />
        <Field label="Fabrikat" required maxLength={100} value={v.manufacturer} onChange={set("manufacturer")} autoFocus />
        <Field label="Typ" required maxLength={100} value={v.model} onChange={set("model")} />
        <Field label="Seriennummer" maxLength={100} value={v.serial_number} onChange={set("serial_number")}
          hint="Unterscheidet gleiche Geräte in der Auswahl." />
        <Field label="Kalibriert bis" type="date" value={v.calibrated_until} onChange={set("calibrated_until")}
          hint="Abgelaufene Geräte werden in der Auswahl markiert." />
        <Field label="Bemerkung" maxLength={500} value={v.note} onChange={set("note")} />
        {device && (
          <label className="checkbox">
            <input type="checkbox" checked={v.active} onChange={(e) => setV({ ...v, active: e.target.checked })} />
            In der Auswahl im Prüfprotokoll anbieten
          </label>
        )}
      </form>
    </Modal>
  );
}

export default function DevicesPage() {
  const { user } = useAuth();
  const { companyId: ctxId } = useCompanyContext();
  const companyId = user?.is_superadmin ? ctxId : user?.company_id ?? null;
  const qc = useQueryClient();
  const devices = useDevices(companyId);
  const company = useQuery({
    queryKey: ["company", companyId],
    queryFn: () => api<Company>(`/api/companies/${companyId}`),
    enabled: !!companyId && !!user?.is_superadmin,
  });
  const [editing, setEditing] = useState<Device | null | "new">(null);
  const [deleting, setDeleting] = useState<Device | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (user?.is_superadmin && !companyId)
    return (
      <div className="empty">
        Bitte zuerst unter <Link to="/verwaltung/firmen">Firmen</Link> eine Firma wählen.
      </div>
    );
  const reload = () => qc.invalidateQueries({ queryKey: ["devices", companyId] });
  const items = devices.data?.items ?? [];

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Messgeräte</h1>
          {user?.is_superadmin && <span className="muted">{company.data?.name}</span>}
        </div>
        <button className="btn btn-primary" onClick={() => setEditing("new")}>+ Messgerät anlegen</button>
      </div>
      <p className="muted small">
        Diese Geräte stehen im Prüfprotokoll unter „Verwendete Messgeräte“ zur Auswahl. Fabrikat und Typ werden ins
        Protokoll übernommen; spätere Änderungen hier ändern bestehende Protokolle nicht.
      </p>
      <ErrorBox error={error ?? (devices.error ? errorMessage(devices.error) : null)} />
      {devices.isLoading && <p>Lade …</p>}
      {devices.data && items.length === 0 && <div className="empty">Noch keine Messgeräte angelegt.</div>}
      {items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Fabrikat</th>
                <th>Typ</th>
                <th>Seriennummer</th>
                <th>Kalibriert bis</th>
                <th>Bemerkung</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((d) => (
                <tr key={d.id} className={d.active ? "" : "row-inactive"}>
                  <td data-label="Fabrikat"><strong>{d.manufacturer}</strong></td>
                  <td data-label="Typ">{d.model}</td>
                  <td data-label="Seriennummer">{d.serial_number || "—"}</td>
                  <td data-label="Kalibriert bis">
                    {d.calibration_due
                      ? <span className="err-text" title="Kalibrierung abgelaufen">{formatDate(d.calibrated_until)} ⚠</span>
                      : formatDate(d.calibrated_until)}
                  </td>
                  <td data-label="Bemerkung">{d.note || "—"}</td>
                  <td data-label="Status">
                    {d.active ? <span className="status status-abgeschlossen">aktiv</span> : <span className="status">ausgemustert</span>}
                  </td>
                  <td className="td-actions">
                    <button className="btn btn-sm" onClick={() => setEditing(d)}>Bearbeiten</button>
                    <button className="btn btn-sm btn-ghost" onClick={() => setDeleting(d)}>Löschen</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && companyId && (
        <DeviceModal companyId={companyId} device={editing === "new" ? null : editing} onClose={() => setEditing(null)}
          onSaved={async () => { setEditing(null); await reload(); }} />
      )}
      {deleting && companyId && (
        <ConfirmModal
          title="Messgerät löschen"
          text={`„${deviceLabel(deleting)}“ löschen? Bestehende Prüfprotokolle behalten Fabrikat und Typ. Statt zu löschen
            kann ein Gerät auch als ausgemustert markiert werden.`}
          onClose={() => setDeleting(null)}
          onConfirm={async () => {
            setError(null);
            try {
              await api(`/api/companies/${companyId}/devices/${deleting.id}`, { method: "DELETE" });
              await reload();
            } catch (e) {
              setError(errorMessage(e));
            }
            setDeleting(null);
          }}
        />
      )}
    </div>
  );
}
