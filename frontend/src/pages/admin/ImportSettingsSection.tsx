import { FormEvent, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../../api";
import { CABLE_TYPES } from "../../legend/types";
import { ErrorBox, Field, FormGrid, SelectField, SuccessBox } from "../../components/Form";

interface ImportSettings {
  default_cable_type: string;
  ai_enabled: boolean;
  ai_model: string;
  ai_key_set: boolean;
  ai_models: string[];
  ocr_available: boolean;
}

/** Einstellungen für den Planimport: Kabeltyp-Vorgabe, Texterkennung, optionale KI-Auswertung. */
export function ImportSettingsSection({ companyId }: { companyId: string }) {
  const qc = useQueryClient();
  const key = ["import-settings", companyId];
  const q = useQuery({ queryKey: key, queryFn: () => api<ImportSettings>(`/api/companies/${companyId}/import-settings`) });
  const [cable, setCable] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [enabled, setEnabled] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!q.data) return;
    setCable(q.data.default_cable_type);
    setModel(q.data.ai_model);
    setEnabled(q.data.ai_enabled);
  }, [q.data]);

  async function save(body: Record<string, unknown>, msg = "Gespeichert.") {
    setError(null);
    setSaved(null);
    setBusy(true);
    try {
      const res = await api<ImportSettings>(`/api/companies/${companyId}/import-settings`, { method: "PUT", body });
      qc.setQueryData(key, res);
      await qc.invalidateQueries({ queryKey: ["import-options"] });
      setApiKey("");
      setSaved(msg);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const body: Record<string, unknown> = { default_cable_type: cable, ai_model: model };
    if (apiKey.trim()) body.ai_key = apiKey.trim();
    body.ai_enabled = enabled && (q.data?.ai_key_set || !!apiKey.trim());
    void save(body);
  }

  if (!q.data) return q.error ? <ErrorBox error={errorMessage(q.error)} /> : null;
  const s = q.data;
  return (
    <section className="panel">
      <h2>Import &amp; KI</h2>
      <p className="muted small">
        Gilt für den Import von Verteilerplänen. Texterkennung (OCR) für Scans und Fotos:{" "}
        {s.ocr_available ? <strong>verfügbar</strong> : <strong className="err-text">auf dem Server nicht installiert</strong>}.
      </p>
      <form onSubmit={submit}>
        <ErrorBox error={error} />
        {saved && <SuccessBox>{saved}</SuccessBox>}
        <FormGrid>
          <Field
            label="Leitungstyp-Vorgabe"
            list="cable-types"
            value={cable}
            onChange={(e) => setCable(e.target.value)}
            hint="Wird beim Import als Vorschlag eingetragen und markiert."
          />
          <datalist id="cable-types">
            {CABLE_TYPES.map((c) => (
              <option key={c} value={c} />
            ))}
          </datalist>
        </FormGrid>

        <h3 className="form-section">KI-Auswertung (optional)</h3>
        <p className="muted small">
          Pläne, die weder Textebene noch Texterkennung zuverlässig lesen, können von Claude (Anthropic) ausgewertet werden. Dabei
          wird die hochgeladene Datei an Anthropic übertragen. Sie benötigen einen eigenen API-Schlüssel aus der Anthropic Console;
          die Kosten werden über dieses Konto abgerechnet. Der Schlüssel wird verschlüsselt gespeichert und nicht wieder angezeigt.
        </p>
        <label className="lg-check">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          KI-Auswertung für diese Firma erlauben
        </label>
        <FormGrid>
          <Field
            label="API-Schlüssel"
            type="password"
            autoComplete="off"
            value={apiKey}
            placeholder={s.ai_key_set ? "•••••••• (hinterlegt – zum Ändern neu eingeben)" : "sk-ant-…"}
            onChange={(e) => setApiKey(e.target.value)}
          />
          <SelectField
            label="Modell"
            value={model}
            onChange={(e) => setModel(e.target.value)}
            options={Array.from(new Set([...s.ai_models, model])).map((m) => ({
              value: m,
              label: m === s.ai_models[0] ? `${m} (empfohlen)` : m,
            }))}
          />
        </FormGrid>
        <div className="btn-row">
          <button className="btn btn-primary" disabled={busy}>
            Speichern
          </button>
          {s.ai_key_set && (
            <button
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={() => window.confirm("API-Schlüssel löschen? Die KI-Auswertung wird damit ausgeschaltet.") && void save({ ai_key: "" }, "Schlüssel gelöscht, KI-Auswertung aus.")}
            >
              Schlüssel löschen
            </button>
          )}
          <span className="muted small">
            Status: {s.ai_enabled ? "eingeschaltet" : "aus"} · Schlüssel {s.ai_key_set ? "hinterlegt" : "nicht hinterlegt"}
          </span>
        </div>
      </form>
    </section>
  );
}
