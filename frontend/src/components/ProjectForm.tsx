import { FormEvent, KeyboardEvent, useState } from "react";
import { STATUS_LABELS } from "../api";
import { Customer, customerAddress, matchCustomer, useCustomers } from "../customers";
import { ErrorBox, Field, FormGrid, SelectField, TextArea } from "./Form";
import Modal from "./Modal";

export interface ProjectFormValues {
  name: string;
  number: string;
  customer_id: string | null;
  customer_number: string;
  customer: string;
  customer_street: string;
  customer_zip: string;
  customer_city: string;
  street: string;
  zip_code: string;
  city: string;
  status: string;
  notes: string;
  save_customer?: boolean;
}

export const EMPTY_PROJECT: ProjectFormValues = {
  name: "",
  number: "",
  customer_id: null,
  customer_number: "",
  customer: "",
  customer_street: "",
  customer_zip: "",
  customer_city: "",
  street: "",
  zip_code: "",
  city: "",
  status: "in_arbeit",
  notes: "",
  save_customer: true,
};

export default function ProjectFormModal({
  title,
  companyId,
  initial,
  onSubmit,
  onClose,
}: {
  title: string;
  companyId: string | null | undefined;
  initial: ProjectFormValues;
  onSubmit: (v: ProjectFormValues) => Promise<void>;
  onClose: () => void;
}) {
  const [v, setV] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof ProjectFormValues) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });
  const customers = useCustomers(companyId);
  const list = customers.data?.items ?? [];
  const linked = list.find((c) => c.id === v.customer_id) ?? null;
  const pick = (c: Customer) =>
    setV({ ...v, customer_id: c.id, customer: c.name, customer_number: c.customer_number, customer_street: c.street,
      customer_zip: c.zip_code, customer_city: c.city });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSubmit(v);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Fehler");
      setBusy(false);
    }
  }

  return (
    <Modal
      title={title}
      onClose={onClose}
      wide
      footer={
        <>
          <button className="btn" type="button" onClick={onClose}>
            Abbrechen
          </button>
          <button className="btn btn-primary" form="project-form" disabled={busy}>
            Speichern
          </button>
        </>
      }
    >
      <form id="project-form" onSubmit={submit}>
        <ErrorBox error={error} />
        <FormGrid>
          <Field label="Projektname" required value={v.name} onChange={set("name")} autoFocus />
          <Field label="Projektnummer" value={v.number} onChange={set("number")} />
          <SelectField
            label="Status"
            value={v.status}
            onChange={set("status")}
            options={Object.entries(STATUS_LABELS).map(([value, label]) => ({ value, label }))}
          />
        </FormGrid>
        <h3 className="form-section">Kunde / Auftraggeber</h3>
        {v.customer_id ? (
          <div className="customer-link">
            <span>
              Aus der Kundendatenbank: <strong>{linked?.name ?? v.customer}</strong>
              {linked?.customer_number ? ` · ${linked.customer_number}` : ""}
            </span>
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => setV({ ...v, customer_id: null, save_customer: false })}
              title="Verknüpfung lösen; die eingetragenen Daten bleiben im Projekt">
              Verknüpfung lösen
            </button>
          </div>
        ) : (
          list.length > 0 && <p className="muted small">Name eintippen, um einen Kunden aus der Kundendatenbank zu übernehmen.</p>
        )}
        <FormGrid>
          <CustomerNameField value={v.customer} onChange={(customer) => setV({ ...v, customer })}
            suggestions={v.customer_id ? [] : list} onPick={pick} />
          <Field label="Kunden-Nr." value={v.customer_number} onChange={set("customer_number")} maxLength={50} />
          <Field label="Straße" value={v.customer_street} onChange={set("customer_street")} />
          <Field label="PLZ" value={v.customer_zip} onChange={set("customer_zip")} inputMode="numeric" />
          <Field label="Ort" value={v.customer_city} onChange={set("customer_city")} />
        </FormGrid>
        {!v.customer_id && v.customer.trim() && customers.data?.can_edit && (
          <label className="checkbox">
            <input type="checkbox" checked={!!v.save_customer} onChange={(e) => setV({ ...v, save_customer: e.target.checked })} />
            Als neuen Kunden in der Kundendatenbank speichern
          </label>
        )}
        <h3 className="form-section">Anlagenadresse (Objekt)</h3>
        <FormGrid>
          <Field label="Straße" value={v.street} onChange={set("street")} />
          <Field label="PLZ" value={v.zip_code} onChange={set("zip_code")} inputMode="numeric" />
          <Field label="Ort" value={v.city} onChange={set("city")} />
        </FormGrid>
        <TextArea label="Notizen" value={v.notes} onChange={set("notes")} />
      </form>
    </Modal>
  );
}

/** Namensfeld mit Vorschlägen aus der Kundendatenbank (Pfeiltasten + Enter oder Klick). */
function CustomerNameField({ value, onChange, suggestions, onPick }: {
  value: string; onChange: (v: string) => void; suggestions: Customer[]; onPick: (c: Customer) => void;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const hits = suggestions.filter((c) => matchCustomer(c, value)).slice(0, 8);
  const show = open && hits.length > 0;

  function choose(c: Customer) {
    onPick(c);
    setOpen(false);
  }
  function onKey(e: KeyboardEvent<HTMLInputElement>) {
    if (!show) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => (a + (e.key === "ArrowDown" ? 1 : hits.length - 1)) % hits.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      choose(hits[Math.min(active, hits.length - 1)]);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  }

  return (
    <label className="field suggest">
      <span className="field-label">Kunde</span>
      <input value={value} autoComplete="off" role="combobox" aria-expanded={show} aria-autocomplete="list"
        onChange={(e) => { onChange(e.target.value); setOpen(true); setActive(0); }}
        onFocus={() => setOpen(true)} onBlur={() => window.setTimeout(() => setOpen(false), 150)} onKeyDown={onKey} />
      {show && (
        <ul className="suggest-list" role="listbox">
          {hits.map((c, i) => (
            <li key={c.id} role="option" aria-selected={i === active} className={i === active ? "active" : ""}
              onMouseDown={(e) => { e.preventDefault(); choose(c); }} onMouseEnter={() => setActive(i)}>
              <strong>{c.name}</strong>
              {c.customer_number && <span className="muted"> · {c.customer_number}</span>}
              {customerAddress(c) && <div className="muted small">{customerAddress(c)}</div>}
            </li>
          ))}
        </ul>
      )}
    </label>
  );
}
