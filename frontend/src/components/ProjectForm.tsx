import { FormEvent, useState } from "react";
import { STATUS_LABELS } from "../api";
import { ErrorBox, Field, FormGrid, SelectField, TextArea } from "./Form";
import Modal from "./Modal";

export interface ProjectFormValues {
  name: string;
  number: string;
  customer: string;
  customer_street: string;
  customer_zip: string;
  customer_city: string;
  street: string;
  zip_code: string;
  city: string;
  status: string;
  notes: string;
}

export const EMPTY_PROJECT: ProjectFormValues = {
  name: "",
  number: "",
  customer: "",
  customer_street: "",
  customer_zip: "",
  customer_city: "",
  street: "",
  zip_code: "",
  city: "",
  status: "in_arbeit",
  notes: "",
};

export default function ProjectFormModal({
  title,
  initial,
  onSubmit,
  onClose,
}: {
  title: string;
  initial: ProjectFormValues;
  onSubmit: (v: ProjectFormValues) => Promise<void>;
  onClose: () => void;
}) {
  const [v, setV] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof ProjectFormValues) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value });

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
        <FormGrid>
          <Field label="Kunde" value={v.customer} onChange={set("customer")} />
          <Field label="Straße" value={v.customer_street} onChange={set("customer_street")} />
          <Field label="PLZ" value={v.customer_zip} onChange={set("customer_zip")} inputMode="numeric" />
          <Field label="Ort" value={v.customer_city} onChange={set("customer_city")} />
        </FormGrid>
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
