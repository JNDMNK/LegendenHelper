import { useRef, useState } from "react";
import { api, errorMessage } from "../api";
import Modal from "./Modal";
import { ErrorBox } from "./Form";

export interface ImportReport {
  company_id: string;
  project_ids: string[];
  counts: Record<string, number>;
  users_created: string[];
  users_matched: string[];
  users_skipped: string[];
  files: number;
  warnings: string[];
}

const COUNT_LABELS: Record<string, string> = {
  projects: "Projekte", distributions: "Verteilungen", circuits: "Stromkreise", inspections: "Prüfprotokolle",
  measurements: "Messungen", import_files: "Originaldateien", change_log: "Verlaufseinträge",
};

/** Button „… importieren“: ZIP auswählen, hochladen, Ergebnis anzeigen. */
export function ImportArchiveButton({ url, label, kind, extra, onDone }: {
  url: string;
  label: string;
  kind: "project" | "company";
  extra?: Record<string, string>;
  onDone?: (r: ImportReport) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);

  async function upload(file: File) {
    setBusy(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      for (const [k, v] of Object.entries(extra ?? {})) if (v) fd.append(k, v);
      const r = await api<ImportReport>(url, { method: "POST", body: fd });
      setReport(r);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <>
      <input ref={input} type="file" accept=".zip,application/zip" hidden
        onChange={(e) => e.target.files?.[0] && void upload(e.target.files[0])} />
      <button className="btn" disabled={busy} onClick={() => input.current?.click()}>
        {busy ? "Wird eingespielt …" : label}
      </button>
      {error && (
        <Modal title="Import fehlgeschlagen" onClose={() => setError(null)}
          footer={<button className="btn" onClick={() => setError(null)}>Schließen</button>}>
          <ErrorBox error={error} />
        </Modal>
      )}
      {report && (
        <Modal title={kind === "company" ? "Firma eingespielt" : "Projekt eingespielt"}
          onClose={() => { setReport(null); onDone?.(report); }}
          footer={<button className="btn btn-primary" onClick={() => { setReport(null); onDone?.(report); }}>OK</button>}>
          <ul className="report-list">
            {Object.entries(COUNT_LABELS).filter(([k]) => report.counts[k]).map(([k, l]) => (
              <li key={k}><strong>{report.counts[k]}</strong> {l}</li>
            ))}
          </ul>
          {kind === "company" && report.users_created.length > 0 && (
            <p>
              <strong>{report.users_created.length} Nutzer angelegt</strong> ({report.users_created.join(", ")}). Sie
              haben noch kein Passwort: unter <em>Nutzer</em> für jede Person einen Link zum Passwort-Setzen erzeugen.
            </p>
          )}
          {report.users_skipped.length > 0 && (
            <p className="muted">
              Nicht zugeordnet (E-Mail gehört zu einer anderen Firma oder existiert hier nicht):{" "}
              {report.users_skipped.join(", ")}. Projektrechte dieser Personen wurden nicht übernommen.
            </p>
          )}
          {report.warnings.map((w) => <p key={w} className="err-text">{w}</p>)}
        </Modal>
      )}
    </>
  );
}

export function ExportCompanySection({ companyId }: { companyId: string }) {
  return (
    <section className="panel">
      <h2>Datensicherung &amp; Umzug</h2>
      <p className="muted small">
        Exportiert alle Projekte der Firma mit Verteilungen, Legenden, Prüfprotokollen (inkl. Unterschriften),
        Änderungsverlauf und Original-Plandateien als ZIP. Enthalten sind auch Firmendaten, Logo, Einstellungen und die
        Nutzerliste – aber keine Passwörter, keine 2FA-Schlüssel und kein KI-Schlüssel. Eingespielt wird die Datei vom
        Instanz-Admin (Superadmin) unter <em>Firmen</em>; einzelne Projekte lassen sich auch über <em>Projekte →
        Projekt importieren</em> einspielen.
      </p>
      <a className="btn" href={`/api/companies/${companyId}/export`} download>
        Firma exportieren (ZIP)
      </a>
    </section>
  );
}
