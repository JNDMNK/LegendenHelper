import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { PdfButton } from "../components/PdfButton";
import { MailButton } from "../components/MailButton";
import { useQuery } from "@tanstack/react-query";
import { api, errorMessage, formatDateTime } from "../api";
import { ConfirmModal } from "../components/Modal";
import { ErrorBox } from "../components/Form";
import { MeasureTable, QuickEntry, ToggleIO } from "../protocol/Measurements";
import { SignatureModal } from "../protocol/SignaturePad";
import { fieldLabels, fillFromDefaults, PROJECT_FIELDS, summarize } from "../protocol/types";
import type { Definition, Header, Inspection } from "../protocol/types";
import { InspectionCtl, useInspection } from "../protocol/useInspection";
import { useAuth } from "../auth";
import { Device, deviceLabel, formatDate, useDevices } from "../devices";

const TABS = [
  { key: "kopf", label: "Kopfdaten" },
  { key: "messen", label: "Messwerte" },
  { key: "pruefen", label: "Besichtigen & Erproben" },
  { key: "abschluss", label: "Ergebnis & Unterschrift" },
];

export default function InspectionPage() {
  const { id = "" } = useParams<{ id: string }>();
  const ctl = useInspection(id);
  const [params, setParams] = useSearchParams();
  const tabParam = params.get("tab");
  const def = useQuery({ queryKey: ["protocol-definition"], queryFn: () => api<Definition>("/api/protocol/definition"),
    staleTime: Infinity });

  // leere Felder (Auftraggeber, Auftrag-Nr., Objekt + Adresse, Beauftragter) einmalig aus Projekt/Firma ergänzen
  const filled = useRef<string | null>(null);
  useEffect(() => {
    const data = ctl.data;
    if (!data || filled.current === data.id) return;
    filled.current = data.id;
    if (data.status === "abgeschlossen" || !data.permissions.includes("measurement.edit")) return;
    const patch = fillFromDefaults(ctl.header, data.defaults);
    if (Object.keys(patch).length) ctl.setHeader(patch);
  }, [ctl.data, ctl.header, ctl.setHeader]);

  if (ctl.query.isLoading || def.isLoading) return <p>Lade …</p>;
  if (ctl.query.error || !ctl.data || !def.data) return <ErrorBox error={errorMessage(ctl.query.error ?? def.error)} />;
  const insp = ctl.data;
  const closed = insp.status === "abgeschlossen";
  const canEdit = insp.permissions.includes("measurement.edit") && !closed;
  const d = insp.distribution;
  const sum = summarize(insp.rows);
  // neues Protokoll: mit den Kopfdaten (Netzform!) beginnen, sonst direkt zu den Messwerten
  const tab = tabParam ?? (sum.measured === 0 && !closed && ctl.queuedCount === 0 ? "kopf" : "messen");

  return (
    <div className="ip">
      <nav className="breadcrumb">
        <Link to="/">Projekte</Link> <span>›</span> <Link to={`/projekte/${d.project_id}`}>{d.project_name}</Link>{" "}
        <span>›</span> <Link to={`/verteilungen/${d.id}`}>{d.name}</Link> <span>›</span>{" "}
        <Link to={`/verteilungen/${d.id}/protokolle`}>Messprotokolle</Link> <span>›</span> <span>Nr. {insp.number}</span>
      </nav>
      <div className="page-head">
        <h1>
          Prüfprotokoll {insp.number}{" "}
          <span className={`status status-${insp.status}`}>{closed ? "abgeschlossen" : "Entwurf"}</span>
        </h1>
        <div className="btn-row">
          <span className="save-state" aria-live="polite">
            {ctl.queuedCount > 0 ? (
              <span className="offline-state" title="Wird automatisch nachgesendet, sobald wieder Verbindung besteht">
                Offline · {ctl.queuedCount} {ctl.queuedCount === 1 ? "Änderung wartet" : "Änderungen warten"}
              </span>
            ) : ctl.state === "saving" ? "Speichert …" : ctl.state === "saved" ? "Gespeichert ✓" : ctl.state === "error" ? "Nicht gespeichert" : ""}
          </span>
          <PdfButton href={`/api/inspections/${insp.id}/protocol.pdf`} flush={ctl.flushAll}
            label={closed ? "Protokoll als PDF" : "PDF-Vorschau (Entwurf)"} shortLabel={closed ? "PDF" : "PDF-Vorschau"} />
          <MailButton endpoint={`/api/inspections/${insp.id}/protocol/mail`} flush={ctl.flushAll} />
        </div>
      </div>
      <ErrorBox error={ctl.error} />
      {ctl.notice && (
        <div className="alert alert-info lg-notice">
          {ctl.notice}
          <button className="btn btn-sm" onClick={ctl.clearNotice}>OK</button>
        </div>
      )}
      {closed && (
        <div className="alert alert-success">
          Abgeschlossen am {formatDateTime(insp.closed_at)} von {insp.closed_by}. Werte sind schreibgeschützt; die
          Stromkreise zeigen den Stand beim Abschluss.
        </div>
      )}
      <div className="ip-summary">
        <span><strong>{sum.measured}</strong> / {sum.circuits} gemessen</span>
        {sum.fails > 0 ? (
          <span className="err-text"><strong>{sum.fails}</strong> mit Grenzwertverletzung</span>
        ) : (
          <span className="ok-text">keine Grenzwertverletzung</span>
        )}
        <span className="muted">U₀ = {insp.u0} V · Netzform {String(ctl.header.netzform ?? d.net_form)}</span>
      </div>
      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.key} role="tab" aria-selected={tab === t.key} className={`tab ${tab === t.key ? "on" : ""}`}
            onClick={() => { void ctl.flushAll(); setParams({ tab: t.key }, { replace: true }); }}>
            {t.label}
          </button>
        ))}
      </div>
      {tab === "messen" && <MeasureTab ctl={ctl} readOnly={!canEdit} />}
      {tab === "kopf" && <HeaderTab ctl={ctl} def={def.data} readOnly={!canEdit} />}
      {tab === "pruefen" && <ChecksTab ctl={ctl} def={def.data} readOnly={!canEdit} />}
      {tab === "abschluss" && <CloseTab ctl={ctl} insp={insp} readOnly={!canEdit} />}
    </div>
  );
}

// ---------------------------------------------------------------- Messwerte
function MeasureTab({ ctl, readOnly }: { ctl: InspectionCtl; readOnly: boolean }) {
  const narrow = typeof window !== "undefined" && window.innerWidth < 900;
  const [quick, setQuick] = useState(() => localStorage.getItem("lh-quick-entry") === "1" || (narrow && localStorage.getItem("lh-quick-entry") !== "0"));
  useEffect(() => localStorage.setItem("lh-quick-entry", quick ? "1" : "0"), [quick]);
  if (!ctl.data!.rows.length) {
    return <div className="empty">Die Legende dieser Verteilung ist leer. Stromkreise zuerst in der Legende anlegen oder importieren.</div>;
  }
  return (
    <>
      <div className="toolbar">
        <div className="seg" role="group" aria-label="Ansicht">
          <button className={`seg-btn ${!quick ? "on" : ""}`} onClick={() => setQuick(false)}>Tabelle</button>
          <button className={`seg-btn ${quick ? "on" : ""}`} onClick={() => setQuick(true)}>Schnelleingabe</button>
        </div>
        <span className="muted small mt-help">
          Komma oder Punkt, „&gt;999“ für Messbereichsende. Ik wird aus Zs berechnet (Ik = U₀ / Zs), wenn nur ein Wert
          gemessen wird. Rot = Grenzwert nicht eingehalten (Maus über das Feld zeigt den Grenzwert).
        </span>
      </div>
      {quick ? <QuickEntry ctl={ctl} readOnly={readOnly} /> : <MeasureTable ctl={ctl} readOnly={readOnly} />}
    </>
  );
}

// ---------------------------------------------------------------- Kopfdaten
function HField({ ctl, k, label, readOnly, type = "text", wide, list }: {
  ctl: InspectionCtl; k: string; label: string; readOnly: boolean; type?: string; wide?: boolean; list?: string;
}) {
  return (
    <label className={`field ${wide ? "lg-wide" : ""}`}>
      <span className="field-label">{label}</span>
      <input type={type} list={list} disabled={readOnly}
        value={type === "month" ? String(ctl.header[k] ?? "").slice(0, 7) : String(ctl.header[k] ?? "")}
        placeholder={type === "month" ? "JJJJ-MM" : undefined}
        onChange={(e) => ctl.setHeader({ [k]: e.target.value })} />
    </label>
  );
}

function HeaderTab({ ctl, def, readOnly }: { ctl: InspectionCtl; def: Definition; readOnly: boolean }) {
  const h = ctl.header;
  const std = h.pruefung_nach ?? [];
  const defaults = ctl.data?.defaults;
  const differs = !!defaults && PROJECT_FIELDS.some((k) => (defaults[k] ?? "") !== String(h[k] ?? ""));
  return (
    <section className="panel">
      {!readOnly && defaults && (
        <div className="panel-head">
          <p className="muted small">
            Kunden-Nr., Auftraggeber, Auftrag-Nr. und Objekt kommen aus dem Projekt, der Beauftragte aus den Firmendaten.
          </p>
          <button className="btn btn-sm" disabled={!differs}
            title="Kunden-Nr., Auftraggeber, Auftrag-Nr., Objekt, Adresse und Beauftragten mit den aktuellen Projekt- und Firmendaten überschreiben"
            onClick={() => ctl.setHeader(Object.fromEntries(PROJECT_FIELDS.map((k) => [k, defaults[k] ?? ""])))}>
            Aus Projekt übernehmen
          </button>
        </div>
      )}
      <div className="form-grid">
        <HField ctl={ctl} k="kunden_nr" label="Kunden-Nr." readOnly={readOnly} />
        <HField ctl={ctl} k="auftrag_nr" label="Auftrag-Nr." readOnly={readOnly} />
        <HField ctl={ctl} k="auftraggeber" label="Auftraggeber" readOnly={readOnly} wide />
        <HField ctl={ctl} k="objekt" label="Objekt" readOnly={readOnly} wide />
        <HField ctl={ctl} k="objekt_adresse" label="Adresse des Objekts" readOnly={readOnly} wide />
        <HField ctl={ctl} k="anlage" label="Anlage" readOnly={readOnly} wide />
      </div>
      <h3 className="form-section">Prüfung nach</h3>
      <div className="check-row">
        {def.standards.map((s) => (
          <label key={s.key} className="lg-check">
            <input type="checkbox" disabled={readOnly} checked={std.includes(s.key)}
              onChange={(e) => ctl.setHeader({ pruefung_nach: e.target.checked ? [...std, s.key] : std.filter((x) => x !== s.key) })} />
            {s.label}
          </label>
        ))}
      </div>
      <h3 className="form-section">Prüfanlass</h3>
      <div className="seg seg-wrap" role="radiogroup">
        {def.reasons.map((r) => (
          <button key={r.key} type="button" role="radio" aria-checked={h.anlass === r.key} disabled={readOnly}
            className={`seg-btn ${h.anlass === r.key ? "on" : ""}`} onClick={() => ctl.setHeader({ anlass: r.key })}>
            {r.label}
          </button>
        ))}
      </div>
      <div className="form-grid mt-1">
        <HField ctl={ctl} k="beginn" label="Beginn der Prüfung" type="date" readOnly={readOnly} />
        <HField ctl={ctl} k="ende" label="Ende der Prüfung" type="date" readOnly={readOnly} />
        <HField ctl={ctl} k="pruefer" label="Prüfer" readOnly={readOnly} />
        <HField ctl={ctl} k="beauftragter" label="Beauftragter des Auftraggebers" readOnly={readOnly} />
        <HField ctl={ctl} k="netz_u" label="Netz (V)" list="net-voltages" readOnly={readOnly} />
        <datalist id="net-voltages"><option value="230/400" /><option value="230" /><option value="400" /></datalist>
        <label className="field">
          <span className="field-label">Netzform</span>
          <select disabled={readOnly} value={String(h.netzform ?? "")} onChange={(e) => ctl.setHeader({ netzform: e.target.value })}>
            {["TN-C", "TN-S", "TN-C-S", "TT", "IT"].map((n) => <option key={n}>{n}</option>)}
          </select>
        </label>
        <HField ctl={ctl} k="netzbetreiber" label="Netzbetreiber" readOnly={readOnly} />
      </div>
      <h3 className="form-section">Verwendete Messgeräte (nach VDE 0100-600)</h3>
      <DeviceSlots ctl={ctl} companyId={ctl.data?.distribution.company_id} readOnly={readOnly} />
    </section>
  );
}

// ---------------------------------------------------------------- Verwendete Messgeräte
function DeviceSlots({ ctl, companyId, readOnly }: { ctl: InspectionCtl; companyId?: string; readOnly: boolean }) {
  const devices = useDevices(companyId);
  const items = devices.data?.items ?? [];
  const canManage = !!devices.data?.can_edit;
  if (devices.isLoading) return <p className="muted small">Lade Messgeräte …</p>;
  return (
    <>
      <div className="device-grid">
        <DeviceSlot ctl={ctl} n={1} items={items} readOnly={readOnly} />
        <DeviceSlot ctl={ctl} n={2} items={items} readOnly={readOnly} />
      </div>
      {items.length === 0 && (
        <p className="muted small">
          Noch keine Messgeräte hinterlegt.
          {canManage && <> Geräte lassen sich unter <Link to="/verwaltung/messgeraete">Verwaltung › Messgeräte</Link> anlegen und
            hier dann auswählen.</>}
        </p>
      )}
    </>
  );
}

const FREE = "__frei";

function DeviceSlot({ ctl, n, items, readOnly }: { ctl: InspectionCtl; n: 1 | 2; items: Device[]; readOnly: boolean }) {
  const h = ctl.header as Header;
  const kId = `geraet${n}_id`, kFab = `geraet${n}_fabrikat`, kTyp = `geraet${n}_typ`;
  const id = String(h[kId] ?? "");
  const fab = String(h[kFab] ?? ""), typ = String(h[kTyp] ?? "");
  const selected = items.find((d) => d.id === id);
  const [free, setFree] = useState(!selected && !!(fab || typ));
  const options = items.filter((d) => d.active || d.id === id);
  const value = selected && !free ? id : free || fab || typ ? FREE : "";
  const showText = items.length === 0 || value === FREE;
  const suffix = n === 2 ? " (2. Gerät)" : "";

  function choose(v: string) {
    if (v === FREE) {
      setFree(true);
      ctl.setHeader({ [kId]: "" });
      return;
    }
    setFree(false);
    const d = items.find((x) => x.id === v);
    ctl.setHeader(d ? { [kId]: d.id, [kFab]: d.manufacturer, [kTyp]: d.model } : { [kId]: "", [kFab]: "", [kTyp]: "" });
  }

  return (
    <div className="device-slot">
      {items.length > 0 && (
        <label className="field">
          <span className="field-label">Messgerät{n === 2 ? " 2" : " 1"}</span>
          <select disabled={readOnly} value={value} onChange={(e) => choose(e.target.value)}>
            <option value="">— kein Gerät —</option>
            {options.map((d) => (
              <option key={d.id} value={d.id}>
                {deviceLabel(d)}{d.calibration_due ? " – Kalibrierung abgelaufen" : ""}{d.active ? "" : " (ausgemustert)"}
              </option>
            ))}
            <option value={FREE}>Anderes Gerät (frei eingeben) …</option>
          </select>
          {selected && !free && (
            <span className={`field-hint ${selected.calibration_due ? "err-text" : ""}`}>
              {selected.calibrated_until
                ? `${selected.calibration_due ? "Kalibrierung abgelaufen am" : "kalibriert bis"} ${formatDate(selected.calibrated_until)}`
                : "kein Kalibrierdatum hinterlegt"}
            </span>
          )}
        </label>
      )}
      {showText && (
        <div className="device-free">
          <HField ctl={ctl} k={kFab} label={`Fabrikat${suffix}`} readOnly={readOnly} />
          <HField ctl={ctl} k={kTyp} label={`Typ${suffix}`} readOnly={readOnly} />
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- Besichtigen / Erproben / Potentialausgleich
function ChecksTab({ ctl, def, readOnly }: { ctl: InspectionCtl; def: Definition; readOnly: boolean }) {
  const checks = ctl.header.checks ?? {};
  return (
    <>
      {def.checks.map((sec) => {
        const vals = checks[sec.key] ?? {};
        const all = (v: string) => ctl.setHeader({ checks: { [sec.key]: Object.fromEntries(sec.items.map((i) => [i.key, v])) } });
        return (
          <section key={sec.key} className="panel">
            <div className="panel-head">
              <h2>{sec.label}</h2>
              {!readOnly && sec.kind === "io" && (
                <button className="btn btn-sm" onClick={() => all("io")}>Alle i. O.</button>
              )}
            </div>
            <ul className="check-list">
              {sec.items.map((it) => (
                <li key={it.key} className={`check-item ${vals[it.key] === "nio" ? "check-nio" : ""}`}>
                  <span>{it.label}</span>
                  {sec.kind === "io" ? (
                    <ToggleIO value={vals[it.key] ?? ""} disabled={readOnly}
                      onChange={(v) => ctl.setHeader({ checks: { [sec.key]: { [it.key]: v } } })} />
                  ) : (
                    <ToggleIO value={vals[it.key] ?? ""} disabled={readOnly} options={["ja"]} labels={{ ja: "✓ nachgewiesen" }}
                      onChange={(v) => ctl.setHeader({ checks: { [sec.key]: { [it.key]: v } } })} />
                  )}
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      <section className="panel">
        <h2>Weitere Nachweise</h2>
        <div className="form-grid">
          <HField ctl={ctl} k="spannungsfall" label="Spannungsfall nachgewiesen (%)" readOnly={readOnly} />
          <HField ctl={ctl} k="erdung_re" label="Erdungswiderstand RE (Ω)" readOnly={readOnly} />
          <label className="lg-check">
            <input type="checkbox" disabled={readOnly} checked={!!ctl.header.schutzleiter_ok}
              onChange={(e) => ctl.setHeader({ schutzleiter_ok: e.target.checked })} />
            Durchgängigkeit des Schutzleiters ≤ 1 Ω
          </label>
          <label className="lg-check">
            <input type="checkbox" disabled={readOnly} checked={!!ctl.header.ergaenzungsblaetter}
              onChange={(e) => ctl.setHeader({ ergaenzungsblaetter: e.target.checked })} />
            siehe Ergänzungsblätter
          </label>
        </div>
      </section>
    </>
  );
}

// ---------------------------------------------------------------- Ergebnis, Unterschrift, Abschluss
function Choice({ ctl, k, options, readOnly }: { ctl: InspectionCtl; k: string; options: [string, string][]; readOnly: boolean }) {
  const v = String((ctl.header as Header)[k] ?? "");
  return (
    <div className="seg seg-wrap" role="radiogroup">
      {options.map(([key, label]) => (
        <button key={key} type="button" role="radio" aria-checked={v === key} disabled={readOnly}
          className={`seg-btn ${v === key ? "on" : ""}`} onClick={() => ctl.setHeader({ [k]: v === key ? "" : key })}>
          {label}
        </button>
      ))}
    </div>
  );
}

function CloseTab({ ctl, insp, readOnly }: { ctl: InspectionCtl; insp: Inspection; readOnly: boolean }) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [signing, setSigning] = useState<null | "pruefer" | "auftraggeber">(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmReopen, setConfirmReopen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const canSign = insp.permissions.includes("report.sign") && !readOnly;
  const canReopen = insp.permissions.includes("project.edit");
  const closed = insp.status === "abgeschlossen";
  const canDelete = closed ? insp.permissions.includes("project.delete") : insp.permissions.includes("measurement.edit");

  async function act(path: string, method = "POST") {
    setBusy(true);
    setError(null);
    try {
      await ctl.flushAll();
      if (ctl.pendingNow()) {
        setError("Es warten noch offline erfasste Änderungen. Bitte warten, bis wieder eine Verbindung besteht.");
        return;
      }
      const res = await api<Inspection>(`/api/inspections/${insp.id}${path}`, { method });
      ctl.replace(res);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  const fails = insp.rows.filter((r) => r.evaluation._row?.status === "fail");
  return (
    <>
      <ErrorBox error={error} />
      {(fails.length > 0 || insp.summary.problems.length > 0) && (
        <section className="panel">
          <h2>Hinweise vor dem Abschluss</h2>
          <ul className="plain-list">
            {fails.map((r) => (
              <li key={r.circuit.id ?? r.circuit.description} className="err-text">
                {[r.circuit.bmk, r.circuit.description].filter(Boolean).join(" ")}: Grenzwert nicht eingehalten ({fieldLabels(r.evaluation._row.msg)})
              </li>
            ))}
            {insp.summary.problems.map((p) => <li key={p}>{p}</li>)}
          </ul>
        </section>
      )}
      <section className="panel">
        <h2>Prüfergebnis</h2>
        <Choice ctl={ctl} k="ergebnis" readOnly={readOnly}
          options={[["keine_maengel", "keine Mängel festgestellt"], ["maengel", "Mängel festgestellt"]]} />
        {ctl.header.ergebnis === "maengel" && (
          <label className="field mt-1">
            <span className="field-label">Festgestellte Mängel</span>
            <textarea rows={3} disabled={readOnly} value={String(ctl.header.maengel ?? "")}
              onChange={(e) => ctl.setHeader({ maengel: e.target.value })} />
          </label>
        )}
        <div className="form-grid mt-1">
          <div className="field">
            <span className="field-label">Prüfplakette angebracht</span>
            <Choice ctl={ctl} k="plakette" readOnly={readOnly} options={[["ja", "ja"], ["nein", "nein"]]} />
          </div>
          <HField ctl={ctl} k="naechster_termin" label="Nächster Prüftermin (Monat/Jahr)" type="month" readOnly={readOnly} />
        </div>
        <h3 className="form-section">Erklärung der Prüfperson</h3>
        <Choice ctl={ctl} k="konform" readOnly={readOnly} options={[
          ["ja", "entspricht den anerkannten Regeln der Elektrotechnik"],
          ["nein", "entspricht nicht den anerkannten Regeln"],
        ]} />
        <h3 className="form-section">Auftraggeber</h3>
        <label className="lg-check">
          <input type="checkbox" disabled={readOnly} checked={!!ctl.header.ag_uebernommen}
            onChange={(e) => ctl.setHeader({ ag_uebernommen: e.target.checked })} />
          Gemäß Übergabebericht elektrische Anlage vollständig übernommen
        </label>
        <label className="lg-check">
          <input type="checkbox" disabled={readOnly} checked={!!ctl.header.ag_zustandsbericht}
            onChange={(e) => ctl.setHeader({ ag_zustandsbericht: e.target.checked })} />
          Zustandsbericht erhalten
        </label>
      </section>

      <section className="panel">
        <h2>Unterschriften</h2>
        <div className="sig-grid">
          {(["pruefer", "auftraggeber"] as const).map((role) => {
            const s = insp.signatures[role];
            return (
              <div key={role} className="sig-box">
                <div className="field-label">{role === "pruefer" ? "Prüfer" : "Auftraggeber"}</div>
                {s ? (
                  <>
                    <img src={s.image} alt={`Unterschrift ${s.name}`} className="sig-img" />
                    <div className="small">{s.name} · {[s.place, s.date].filter(Boolean).join(", ")}</div>
                    {canSign && (
                      <button className="btn btn-sm btn-ghost" disabled={busy} onClick={() => act(`/sign/${role}`, "DELETE")}>
                        Unterschrift entfernen
                      </button>
                    )}
                  </>
                ) : canSign ? (
                  <button className="btn" onClick={() => setSigning(role)}>Unterschreiben</button>
                ) : (
                  <span className="muted">—</span>
                )}
              </div>
            );
          })}
        </div>
      </section>

      <div className="btn-row">
        {!closed && canSign && (
          <button className="btn btn-primary" disabled={busy} onClick={() => act("/close")}>
            Protokoll abschließen
          </button>
        )}
        {closed && canReopen && (
          <button className="btn" disabled={busy} onClick={() => setConfirmReopen(true)}>Wieder öffnen</button>
        )}
        {canDelete && (
          <button className="btn btn-danger-outline" disabled={busy} onClick={() => setConfirmDelete(true)}>Protokoll löschen</button>
        )}
      </div>

      {signing && (
        <SignatureModal
          title={signing === "pruefer" ? "Unterschrift Prüfer" : "Unterschrift Auftraggeber"}
          initialName={signing === "pruefer" ? String(ctl.header.pruefer || user?.name || "") : ""}
          onClose={() => setSigning(null)}
          onSave={async (v) => {
            await ctl.flushAll();
            const res = await api<{ signatures: Inspection["signatures"]; version: number }>(
              `/api/inspections/${insp.id}/sign`, { method: "POST", body: { role: signing, ...v } });
            ctl.replace({ ...insp, signatures: res.signatures, version: res.version });
            setSigning(null);
          }}
        />
      )}
      {confirmReopen && (
        <ConfirmModal title="Protokoll wieder öffnen?" confirmLabel="Wieder öffnen" danger={false}
          text="Die Unterschriften werden entfernt und müssen nach der Änderung neu geleistet werden."
          onClose={() => setConfirmReopen(false)}
          onConfirm={async () => { setConfirmReopen(false); await act("/reopen"); }} />
      )}
      {confirmDelete && (
        <ConfirmModal title="Protokoll löschen?" text={`Prüfprotokoll ${insp.number} mit allen Messwerten wird gelöscht.`}
          onClose={() => setConfirmDelete(false)}
          onConfirm={async () => {
            await api(`/api/inspections/${insp.id}`, { method: "DELETE" });
            navigate(`/verteilungen/${insp.distribution.id}/protokolle`);
          }} />
      )}
    </>
  );
}
