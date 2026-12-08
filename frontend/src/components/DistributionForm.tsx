import { FormEvent, useState } from "react";
import { NET_FORMS } from "../api";
import { ErrorBox, Field, FormGrid, SelectField, TextArea } from "./Form";
import Modal from "./Modal";

export interface DistributionFormValues {
  name: string;
  location: string;
  room: string;
  feed: string;
  net_form: string;
  meter_number: string;
  meter_reading: string;
  notes: string;
}

export const EMPTY_DISTRIBUTION: DistributionFormValues = {
  name: "",
  location: "",
  room: "",
  feed: "",
  net_form: "TN-S",
  meter_number: "",
  meter_reading: "",
  notes: "",
};

export default function DistributionFormModal({
  title,
  initial,
  onSubmit,
  onClose,
}: {
  title: string;
  initial: DistributionFormValues;
  onSubmit: (v: DistributionFormValues) => Promise<void>;
  onClose: () => void;
}) {
  const [v, setV] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof DistributionFormValues) => (e: { target: { value: string } }) =>
    setV({ ...v, [k]: e.target.value });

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
          <button className="btn btn-primary" form="dist-form" disabled={busy}>
            Speichern
          </button>
        </>
      }
    >
      <form id="dist-form" onSubmit={submit}>
        <ErrorBox error={error} />
        <FormGrid>
          <Field label="Bezeichnung" required placeholder="z. B. UV-EG-01" value={v.name} onChange={set("name")} autoFocus />
          <SelectField
            label="Netzform"
            value={v.net_form}
            onChange={set("net_form")}
            options={NET_FORMS.map((n) => ({ value: n, label: n }))}
          />
          <Field label="Standort" placeholder="z. B. Erdgeschoss" value={v.location} onChange={set("location")} />
          <Field label="Raum" value={v.room} onChange={set("room")} />
          <Field label="Einspeisung" placeholder="z. B. NYY-J 5x16 aus HV" value={v.feed} onChange={set("feed")} />
          <Field label="Zähler-Nr." value={v.meter_number} onChange={set("meter_number")} />
          <Field label="Zählerstand" value={v.meter_reading} onChange={set("meter_reading")} />
        </FormGrid>
        <TextArea label="Zusatzbemerkung" value={v.notes} onChange={set("notes")} />
      </form>
    </Modal>
  );
}
