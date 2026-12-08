import { FormEvent, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../../api";
import { ErrorBox, SuccessBox } from "../../components/Form";

interface Limits {
  limits: Record<string, number | Record<string, number>>;
  defaults: Record<string, number | Record<string, number>>;
  custom: string[];
}

const FIELDS: { key: string; label: string; unit: string; hint?: string; step?: string }[] = [
  { key: "u0", label: "Spannung gegen Erde U₀", unit: "V", hint: "Wird sonst aus „Netz“ im Protokollkopf bestimmt." },
  { key: "riso_min", label: "Isolationswiderstand mind.", unit: "MΩ", step: "0.01" },
  { key: "rpe_max", label: "Schutzleiterwiderstand max.", unit: "Ω", step: "0.01" },
  { key: "zs_factor", label: "Korrekturfaktor Zs", unit: "", step: "0.01", hint: "1 = ohne Abschlag; 0,67 berücksichtigt die Leitererwärmung." },
  { key: "rcd_ta_max", label: "RCD-Auslösezeit max.", unit: "ms" },
  { key: "rcd_imess_min", label: "RCD-Auslösestrom mind.", unit: "× IΔn", step: "0.01" },
  { key: "rcd_imess_max", label: "RCD-Auslösestrom max.", unit: "× IΔn", step: "0.01" },
  { key: "ul_max", label: "Berührungsspannung max.", unit: "V" },
  { key: "drop_max", label: "Spannungsfall max.", unit: "%", step: "0.1" },
];

const fmtMap = (m: Record<string, number>) => Object.entries(m).map(([k, v]) => `${k}=${v}`).join(", ");
function parseMap(s: string): Record<string, number> {
  const out: Record<string, number> = {};
  for (const part of s.split(/[,;\n]/)) {
    const [k, v] = part.split("=").map((x) => x.trim());
    if (k && v && !Number.isNaN(Number(v.replace(",", ".")))) out[k] = Number(v.replace(",", "."));
  }
  return out;
}

/** Grenzwerte für die Prüfung der Messwerte (je Firma). */
export function ProtocolLimitsSection({ companyId }: { companyId: string }) {
  const qc = useQueryClient();
  const key = ["protocol-limits", companyId];
  const q = useQuery({ queryKey: key, queryFn: () => api<Limits>(`/api/companies/${companyId}/protocol-limits`) });
  const [vals, setVals] = useState<Record<string, string>>({});
  const [ia, setIa] = useState("");
  const [gg, setGg] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    if (!q.data) return;
    const l = q.data.limits;
    setVals(Object.fromEntries(FIELDS.map((f) => [f.key, String(l[f.key]).replace(".", ",")])));
    setIa(fmtMap(l.ia_factor as Record<string, number>));
    setGg(fmtMap(l.gg_ia as Record<string, number>));
  }, [q.data]);

  async function put(body: Record<string, unknown>, msg: string) {
    setError(null);
    setSaved(null);
    try {
      const res = await api<Limits>(`/api/companies/${companyId}/protocol-limits`, { method: "PUT", body });
      qc.setQueryData(key, res);
      await qc.invalidateQueries({ queryKey: ["inspection"] });
      setSaved(msg);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = {};
    for (const f of FIELDS) {
      const n = Number((vals[f.key] ?? "").replace(",", "."));
      if (vals[f.key] !== "" && !Number.isNaN(n) && n !== q.data?.limits[f.key]) body[f.key] = n;
    }
    body.ia_factor = parseMap(ia);
    body.gg_ia = parseMap(gg);
    void put(body, "Grenzwerte gespeichert.");
  }

  if (!q.data) return q.error ? <ErrorBox error={errorMessage(q.error)} /> : null;
  return (
    <section className="panel">
      <h2>Grenzwerte Messprotokoll</h2>
      <p className="muted small">
        Standardwerte nach DIN VDE 0100-600. Die Prüfung im Protokoll ist eine Hilfe und ersetzt nicht die Bewertung durch
        die Prüfperson. Zs-Grenzwert: U₀ / Ia × Faktor; bei RCD-geschützten Stromkreisen alternativ UL / IΔn.
      </p>
      <form onSubmit={submit}>
        <ErrorBox error={error} />
        {saved && <SuccessBox>{saved}</SuccessBox>}
        <div className="form-grid">
          {FIELDS.map((f) => (
            <label key={f.key} className="field">
              <span className="field-label">
                {f.label} {f.unit && <span className="muted">({f.unit})</span>}
                {q.data.custom.includes(f.key) && <span className="tag">angepasst</span>}
              </span>
              <input inputMode="decimal" value={vals[f.key] ?? ""} onChange={(e) => setVals({ ...vals, [f.key]: e.target.value })} />
              {f.hint && <span className="field-hint">{f.hint}</span>}
            </label>
          ))}
        </div>
        <label className="field">
          <span className="field-label">Abschaltstrom LS: Vielfaches von In je Charakteristik</span>
          <input value={ia} onChange={(e) => setIa(e.target.value)} />
          <span className="field-hint">z. B. B=5, C=10, D=20</span>
        </label>
        <label className="field">
          <span className="field-label">Abschaltstrom gG-Sicherungen in 0,4 s (In=Ia in A)</span>
          <textarea rows={2} value={gg} onChange={(e) => setGg(e.target.value)} />
          <span className="field-hint">Richtwerte – bitte mit den Herstellerangaben abgleichen.</span>
        </label>
        <div className="btn-row">
          <button className="btn btn-primary">Speichern</button>
          <button type="button" className="btn btn-ghost" onClick={() => put({ reset: true }, "Auf Standardwerte zurückgesetzt.")}>
            Standardwerte wiederherstellen
          </button>
        </div>
      </form>
    </section>
  );
}
