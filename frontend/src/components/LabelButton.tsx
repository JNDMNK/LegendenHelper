import { useState } from "react";
import Modal from "./Modal";
import { Field, SelectField } from "./Form";

const FORMATS = [
  { value: "a4", label: "A4-Bogen, 24 Etiketten 70 × 37 mm" },
  { value: "a4-gross", label: "A4-Bogen, 8 große Etiketten 105 × 74 mm" },
  { value: "rolle", label: "Etikettendrucker, 62 × 40 mm je Seite" },
];

/** QR-Aufkleber als PDF: einzelne Verteilung (distributionId) oder alle eines Projekts (projectId). */
export function LabelButton({ distributionId, projectId, label = "QR-Aufkleber" }: {
  distributionId?: string;
  projectId?: string;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const [fmt, setFmt] = useState(() => localStorage.getItem("lh-label-fmt") || "a4");
  const [skip, setSkip] = useState(0);
  const [count, setCount] = useState(1);
  const sheet = fmt !== "rolle";
  const base = distributionId ? `/api/distributions/${distributionId}/label.pdf` : `/api/projects/${projectId}/labels.pdf`;
  const params = new URLSearchParams({ fmt, skip: String(sheet ? skip : 0) });
  if (distributionId) params.set("count", String(count));
  const href = `${base}?${params}`;

  return (
    <>
      <button className="btn" onClick={() => setOpen(true)} title="QR-Code-Aufkleber drucken">
        <span aria-hidden>▦</span><span className="hide-mobile"> {label}</span>
      </button>
      {open && (
        <Modal title="QR-Aufkleber drucken" onClose={() => setOpen(false)}
          footer={
            <>
              <button className="btn btn-ghost" onClick={() => setOpen(false)}>Schließen</button>
              <a className="btn btn-primary" href={href} target="_blank" rel="noopener"
                onClick={() => localStorage.setItem("lh-label-fmt", fmt)}>
                PDF öffnen
              </a>
            </>
          }>
          <p className="muted small">
            Der QR-Code öffnet die Verteilung direkt in LegendenHelper (Anmeldung erforderlich). Aufkleber z. B. innen in
            die Verteilertür kleben.
          </p>
          <SelectField label="Format" value={fmt} onChange={(e) => setFmt(e.target.value)} options={FORMATS} />
          {sheet && (
            <Field label="Bereits verbrauchte Etiketten überspringen" type="number" min={0} max={47} value={skip}
              onChange={(e) => setSkip(Math.max(0, Number(e.target.value) || 0))}
              hint="Für angebrochene Bögen: so viele Felder oben links frei lassen." />
          )}
          {distributionId && (
            <Field label="Anzahl" type="number" min={1} max={48} value={count}
              onChange={(e) => setCount(Math.min(48, Math.max(1, Number(e.target.value) || 1)))} />
          )}
        </Modal>
      )}
    </>
  );
}
