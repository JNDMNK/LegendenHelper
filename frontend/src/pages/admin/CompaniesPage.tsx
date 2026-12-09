import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { ImportArchiveButton } from "../../components/Backup";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Company, errorMessage } from "../../api";
import CopyLink from "../../components/CopyLink";
import { ErrorBox, Field, FormGrid } from "../../components/Form";
import Modal from "../../components/Modal";

function CreateCompanyModal({ onClose, onCreated }: { onClose: () => void; onCreated: (c: Company) => void }) {
  const [v, setV] = useState({ name: "", street: "", zip_code: "", city: "", admin_email: "", admin_name: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onCreated(await api<Company>("/api/companies", { method: "POST", body: v }));
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal
      title="Firma anlegen"
      onClose={onClose}
      wide
      footer={
        <>
          <button className="btn" onClick={onClose}>
            Abbrechen
          </button>
          <button className="btn btn-primary" form="company-form" disabled={busy}>
            Anlegen
          </button>
        </>
      }
    >
      <form id="company-form" onSubmit={submit}>
        <ErrorBox error={error} />
        <FormGrid>
          <Field label="Firmenname" required value={v.name} onChange={set("name")} autoFocus />
          <Field label="Straße" value={v.street} onChange={set("street")} />
          <Field label="PLZ" value={v.zip_code} onChange={set("zip_code")} />
          <Field label="Ort" value={v.city} onChange={set("city")} />
        </FormGrid>
        <h3 className="form-section">Erster Firmen-Admin</h3>
        <FormGrid>
          <Field label="E-Mail" type="email" required value={v.admin_email} onChange={set("admin_email")} />
          <Field label="Name" value={v.admin_name} onChange={set("admin_name")} />
        </FormGrid>
      </form>
    </Modal>
  );
}

export default function CompaniesPage() {
  const qc = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<Company | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { data } = useQuery({ queryKey: ["companies"], queryFn: () => api<Company[]>("/api/companies") });

  return (
    <div>
      <div className="page-head">
        <h1>Firmen</h1>
        <div className="btn-row">
          <ImportArchiveButton url="/api/companies/import" label="Firma importieren" kind="company"
            onDone={() => void qc.invalidateQueries({ queryKey: ["companies"] })} />
          <button className="btn btn-primary" onClick={() => setCreating(true)}>
            + Firma anlegen
          </button>
        </div>
      </div>
      <ErrorBox error={error} />
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Firma</th>
              <th>Ort</th>
              <th>Nutzer</th>
              <th>Projekte</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data?.map((c) => (
              <tr key={c.id} className={c.active ? "" : "row-inactive"}>
                <td data-label="Firma">
                  <strong>{c.name}</strong>
                </td>
                <td data-label="Ort">{[c.zip_code, c.city].filter(Boolean).join(" ") || "—"}</td>
                <td data-label="Nutzer">{c.user_count}</td>
                <td data-label="Projekte">{c.project_count}</td>
                <td data-label="Status">
                  {c.active ? <span className="status status-abgeschlossen">aktiv</span> : <span className="status">deaktiviert</span>}
                </td>
                <td className="td-actions">
                  <Link className="btn btn-sm" to={`/verwaltung/nutzer?firma=${c.id}`}>
                    Nutzer
                  </Link>
                  <Link className="btn btn-sm" to={`/verwaltung/firma?firma=${c.id}`}>
                    Firmendaten
                  </Link>
                  <Link className="btn btn-sm" to={`/verwaltung/kunden?firma=${c.id}`}>
                    Kunden
                  </Link>
                  <Link className="btn btn-sm" to={`/verwaltung/messgeraete?firma=${c.id}`}>
                    Messgeräte
                  </Link>
                  <Link className="btn btn-sm" to={`/verwaltung/audit?firma=${c.id}`}>
                    Audit
                  </Link>
                  <button
                    className="btn btn-sm"
                    onClick={async () => {
                      setError(null);
                      try {
                        await api(`/api/companies/${c.id}`, { method: "PATCH", body: { active: !c.active } });
                        await qc.invalidateQueries({ queryKey: ["companies"] });
                      } catch (e) {
                        setError(errorMessage(e));
                      }
                    }}
                  >
                    {c.active ? "Deaktivieren" : "Aktivieren"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {creating && (
        <CreateCompanyModal
          onClose={() => setCreating(false)}
          onCreated={async (c) => {
            setCreating(false);
            setCreated(c);
            await qc.invalidateQueries({ queryKey: ["companies"] });
          }}
        />
      )}
      {created && (
        <Modal title={`Firma „${created.name}“ angelegt`} onClose={() => setCreated(null)}>
          {created.admin_setup_link && (
            <CopyLink
              link={created.admin_setup_link}
              label="Über diesen Link vergibt der Firmen-Admin sein Passwort (2 Stunden gültig):"
            />
          )}
        </Modal>
      )}
    </div>
  );
}
