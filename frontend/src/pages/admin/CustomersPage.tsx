import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Company, errorMessage } from "../../api";
import { useAuth } from "../../auth";
import { useCompanyContext } from "../../companyContext";
import { ErrorBox, Field, FormGrid, SuccessBox, TextArea } from "../../components/Form";
import Modal, { ConfirmModal } from "../../components/Modal";
import { Customer, customerAddress, matchCustomer, useCustomers } from "../../customers";

type Values = Omit<Customer, "id" | "project_count">;
const EMPTY: Values = { name: "", customer_number: "", street: "", zip_code: "", city: "", contact: "", phone: "", email: "", note: "" };

function CustomerModal({ companyId, customer, onClose, onSaved }: {
  companyId: string; customer: Customer | null; onClose: () => void; onSaved: (msg?: string) => void;
}) {
  const [v, setV] = useState<Values>(customer ? { ...customer } : EMPTY);
  const [apply, setApply] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof Values) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });
  const linked = customer?.project_count ?? 0;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = Object.fromEntries(Object.keys(EMPTY).map((k) => [k, v[k as keyof Values]]));
    try {
      if (customer) {
        const r = await api<{ projects_updated: number }>(`/api/companies/${companyId}/customers/${customer.id}`, {
          method: "PATCH", body: { ...body, apply_to_projects: linked > 0 && apply },
        });
        onSaved(r.projects_updated ? `Gespeichert und in ${r.projects_updated} ${r.projects_updated === 1 ? "Projekt" : "Projekte"} übernommen.` : undefined);
      } else {
        await api(`/api/companies/${companyId}/customers`, { method: "POST", body });
        onSaved();
      }
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal
      title={customer ? "Kunde bearbeiten" : "Kunde anlegen"}
      onClose={onClose}
      wide
      footer={
        <>
          <button className="btn" onClick={onClose}>Abbrechen</button>
          <button className="btn btn-primary" form="customer-form" disabled={busy}>Speichern</button>
        </>
      }
    >
      <form id="customer-form" onSubmit={submit}>
        <ErrorBox error={error} />
        <FormGrid>
          <Field label="Name / Firma" required maxLength={200} value={v.name} onChange={set("name")} autoFocus />
          <Field label="Kunden-Nr." maxLength={50} value={v.customer_number} onChange={set("customer_number")}
            hint="Erscheint im Prüfprotokoll unter „Kunden Nr.“" />
          <Field label="Straße" maxLength={200} value={v.street} onChange={set("street")} />
          <Field label="PLZ" maxLength={20} value={v.zip_code} onChange={set("zip_code")} inputMode="numeric" />
          <Field label="Ort" maxLength={100} value={v.city} onChange={set("city")} />
          <Field label="Ansprechpartner" maxLength={200} value={v.contact} onChange={set("contact")} />
          <Field label="Telefon" type="tel" maxLength={50} value={v.phone} onChange={set("phone")} />
          <Field label="E-Mail" type="email" maxLength={254} value={v.email} onChange={set("email")} />
        </FormGrid>
        <TextArea label="Bemerkung" maxLength={1000} value={v.note} onChange={set("note")} />
        {linked > 0 && (
          <label className="checkbox">
            <input type="checkbox" checked={apply} onChange={(e) => setApply(e.target.checked)} />
            Name, Kunden-Nr. und Adresse auch in {linked === 1 ? "das verknüpfte Projekt" : `die ${linked} verknüpften Projekte`} übernehmen
          </label>
        )}
      </form>
    </Modal>
  );
}

export default function CustomersPage() {
  const { user } = useAuth();
  const { companyId: ctxId } = useCompanyContext();
  const companyId = user?.is_superadmin ? ctxId : user?.company_id ?? null;
  const qc = useQueryClient();
  const customers = useCustomers(companyId);
  const company = useQuery({
    queryKey: ["company", companyId],
    queryFn: () => api<Company>(`/api/companies/${companyId}`),
    enabled: !!companyId && !!user?.is_superadmin,
  });
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<Customer | null | "new">(null);
  const [deleting, setDeleting] = useState<Customer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  if (user?.is_superadmin && !companyId)
    return (
      <div className="empty">
        Bitte zuerst unter <Link to="/verwaltung/firmen">Firmen</Link> eine Firma wählen.
      </div>
    );
  const reload = () => qc.invalidateQueries({ queryKey: ["customers", companyId] });
  const all = customers.data?.items ?? [];
  const items = all.filter((c) => matchCustomer(c, search));

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Kunden</h1>
          {user?.is_superadmin && <span className="muted">{company.data?.name}</span>}
        </div>
        <button className="btn btn-primary" onClick={() => setEditing("new")}>+ Kunde anlegen</button>
      </div>
      <p className="muted small">
        Beim Anlegen oder Bearbeiten eines Projekts lässt sich der Kunde hier auswählen; Name, Kunden-Nr. und Adresse
        werden ins Projekt übernommen.
      </p>
      <div className="toolbar">
        <input type="search" placeholder="Suchen (Name, Kunden-Nr., Ort, Ansprechpartner)" value={search}
          onChange={(e) => setSearch(e.target.value)} aria-label="Kunden suchen" />
      </div>
      <ErrorBox error={error ?? (customers.error ? errorMessage(customers.error) : null)} />
      {notice && <SuccessBox>{notice}</SuccessBox>}
      {customers.isLoading && <p>Lade …</p>}
      {customers.data && all.length === 0 && <div className="empty">Noch keine Kunden angelegt.</div>}
      {all.length > 0 && items.length === 0 && <div className="empty">Kein Kunde passt zur Suche.</div>}
      {items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Kunden-Nr.</th>
                <th>Adresse</th>
                <th>Ansprechpartner</th>
                <th>Kontakt</th>
                <th>Projekte</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((c) => (
                <tr key={c.id}>
                  <td data-label="Name"><strong>{c.name}</strong></td>
                  <td data-label="Kunden-Nr.">{c.customer_number || "—"}</td>
                  <td data-label="Adresse">{customerAddress(c) || "—"}</td>
                  <td data-label="Ansprechpartner">{c.contact || "—"}</td>
                  <td data-label="Kontakt">
                    {[c.phone, c.email].filter(Boolean).join(" · ") || "—"}
                  </td>
                  <td data-label="Projekte">{c.project_count}</td>
                  <td className="td-actions">
                    <button className="btn btn-sm" onClick={() => setEditing(c)}>Bearbeiten</button>
                    <button className="btn btn-sm btn-ghost" onClick={() => setDeleting(c)}>Löschen</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && companyId && (
        <CustomerModal companyId={companyId} customer={editing === "new" ? null : editing} onClose={() => setEditing(null)}
          onSaved={async (msg) => {
            setEditing(null);
            setNotice(msg ?? null);
            await reload();
            if (msg) await qc.invalidateQueries({ queryKey: ["project"] });
          }} />
      )}
      {deleting && companyId && (
        <ConfirmModal
          title="Kunde löschen"
          text={`„${deleting.name}“ löschen?${deleting.project_count ? ` ${deleting.project_count} ${deleting.project_count === 1 ? "Projekt behält" : "Projekte behalten"} die Kundendaten, nur die Verknüpfung entfällt.` : ""}`}
          onClose={() => setDeleting(null)}
          onConfirm={async () => {
            setError(null);
            try {
              await api(`/api/companies/${companyId}/customers/${deleting.id}`, { method: "DELETE" });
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
