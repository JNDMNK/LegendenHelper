import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, errorMessage, Project, ProjectSummary } from "../api";
import Modal, { ConfirmModal } from "../components/Modal";
import { ErrorBox, Field, SelectField, TextArea } from "../components/Form";
import { Circuit } from "./types";

interface Template {
  id: string;
  name: string;
  description: string;
  circuit_count: number;
  rails: string[];
  created_by: string;
  created_by_id: string | null;
  created_at: string | null;
}

/** „⋯ Mehr“ im Kopf der Legende: Beschriftungsstreifen, Vorlagen speichern/übernehmen. */
export function LegendToolsMenu({ distributionId, canEdit, hasRows, flush, onApplied }: {
  distributionId: string;
  canEdit: boolean;
  hasRows: boolean;
  flush: () => Promise<unknown>;
  onApplied: () => Promise<void>;
}) {
  const [menu, setMenu] = useState(false);
  const [dialog, setDialog] = useState<"strips" | "save" | "apply" | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setMenu(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menu]);
  const open = (d: typeof dialog) => {
    setMenu(false);
    setDialog(d);
  };
  return (
    <div className="lg-menu-wrap" ref={ref}>
      <button className="btn" aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu((m) => !m)}
        title="Beschriftungsstreifen, Vorlagen">
        ⋯<span className="hide-mobile"> Mehr</span>
      </button>
      {menu && (
        <div className="lg-menu lg-menu-right" role="menu">
          <button role="menuitem" onClick={() => open("strips")}>Beschriftungsstreifen drucken</button>
          {canEdit && hasRows && <button role="menuitem" onClick={() => open("save")}>Als Vorlage speichern</button>}
          {canEdit && (
            <button role="menuitem" onClick={() => open("apply")}>Aus Vorlage / anderer Verteilung übernehmen</button>
          )}
        </div>
      )}
      {dialog === "strips" && <StripsModal distributionId={distributionId} flush={flush} onClose={() => setDialog(null)} />}
      {dialog === "save" && <SaveTemplateModal distributionId={distributionId} flush={flush} onClose={() => setDialog(null)} />}
      {dialog === "apply" && (
        <ApplyModal distributionId={distributionId} onClose={() => setDialog(null)}
          onApplied={async () => {
            await onApplied();
            setDialog(null);
          }} />
      )}
    </div>
  );
}

function StripsModal({ distributionId, flush, onClose }: {
  distributionId: string;
  flush: () => Promise<unknown>;
  onClose: () => void;
}) {
  const saved = JSON.parse(localStorage.getItem("lh-strips") || "{}");
  const [pitch, setPitch] = useState<string>(saved.pitch ?? "18");
  const [height, setHeight] = useState<string>(saved.height ?? "12");
  const [rating, setRating] = useState<boolean>(saved.rating ?? true);
  const href = `/api/distributions/${distributionId}/strips.pdf?${new URLSearchParams({ pitch, height, rating: String(rating) })}`;
  const go = async (e: React.MouseEvent) => {
    e.preventDefault();
    localStorage.setItem("lh-strips", JSON.stringify({ pitch, height, rating }));
    const w = window.open("about:blank", "_blank");
    await flush().catch(() => undefined);
    if (w) w.location.href = href;
    else window.location.href = href;
  };
  return (
    <Modal title="Beschriftungsstreifen" onClose={onClose}
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose}>Schließen</button>
          <a className="btn btn-primary" href={href} target="_blank" rel="noopener" onClick={(e) => void go(e)}>PDF öffnen</a>
        </>
      }>
      <p className="muted small">
        Je Reihe ein Streifen im Raster der Reiheneinbaugeräte: BMK, Bezeichnung und Absicherung. Die Breite jedes Geräts
        kommt aus der Polzahl (1-polig = 1 TE, 1+N = 2 TE, 3+N = 4 TE) und lässt sich je Zeile unter „Details → Breite
        (TE)“ anpassen. Ausgeblendete Zeilen bleiben als leeres Feld stehen. Lange Reihen werden auf mehrere Stücke
        verteilt.
      </p>
      <SelectField label="Teilung" value={pitch} onChange={(e) => setPitch(e.target.value)}
        options={[{ value: "18", label: "18 mm (Standard)" }, { value: "17.5", label: "17,5 mm" }]} />
      <SelectField label="Streifenhöhe" value={height} onChange={(e) => setHeight(e.target.value)}
        options={["9", "12", "15", "18"].map((h) => ({ value: h, label: `${h} mm` }))} />
      <label className="checkbox">
        <input type="checkbox" checked={rating} onChange={(e) => setRating(e.target.checked)} />
        Absicherung (z. B. B16, 40A 30mA A) mit drucken
      </label>
      <p className="muted small">Wichtig: in Originalgröße drucken („Tatsächliche Größe“), nicht „An Seite anpassen“.</p>
    </Modal>
  );
}

function SaveTemplateModal({ distributionId, flush, onClose }: {
  distributionId: string;
  flush: () => Promise<unknown>;
  onClose: () => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<Template | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await flush();
      setDone(await api<Template>(`/api/distributions/${distributionId}/legend-templates`, {
        method: "POST", body: { name, description },
      }));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Als Vorlage speichern" onClose={onClose}
      footer={done ? <button className="btn btn-primary" onClick={onClose}>OK</button> : (
        <>
          <button className="btn btn-ghost" onClick={onClose}>Abbrechen</button>
          <button className="btn btn-primary" disabled={busy || !name.trim()} onClick={() => void save()}>Speichern</button>
        </>
      )}>
      {done ? (
        <div className="alert alert-success">
          Vorlage „{done.name}“ mit {done.circuit_count} Zeilen gespeichert. Sie steht allen in der Firma beim Anlegen
          einer Legende zur Verfügung.
        </div>
      ) : (
        <>
          <ErrorBox error={error} />
          <p className="muted small">
            Reihen und Zeilen dieser Legende (inkl. Bezeichnung, Absicherung, Leitung) werden als Vorlage für die Firma
            gespeichert. Spätere Änderungen an dieser Legende ändern die Vorlage nicht.
          </p>
          <Field label="Name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)}
            placeholder="z. B. Wohnung 3 Zimmer, Zählerschrank 2 Felder" autoFocus />
          <TextArea label="Beschreibung" rows={2} maxLength={1000} value={description}
            onChange={(e) => setDescription(e.target.value)} />
        </>
      )}
    </Modal>
  );
}

function ApplyModal({ distributionId, onClose, onApplied }: {
  distributionId: string;
  onClose: () => void;
  onApplied: () => Promise<void>;
}) {
  const [mode, setMode] = useState<"template" | "distribution">("template");
  const templates = useQuery({ queryKey: ["legend-templates"], queryFn: () => api<Template[]>("/api/legend-templates") });
  const projects = useQuery({
    queryKey: ["projects"], queryFn: () => api<ProjectSummary[]>("/api/projects"), enabled: mode === "distribution",
  });
  const [projectId, setProjectId] = useState("");
  const project = useQuery({
    queryKey: ["project", projectId], queryFn: () => api<Project>(`/api/projects/${projectId}`), enabled: !!projectId,
  });
  const [templateId, setTemplateId] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState<Template | null>(null);
  const tpl = templates.data?.find((t) => t.id === templateId);
  const dists = (project.data?.distributions ?? []).filter((d) => d.id !== distributionId);

  const apply = async () => {
    setBusy(true);
    setError(null);
    try {
      await api(`/api/distributions/${distributionId}/legend/apply`, {
        method: "POST", body: mode === "template" ? { template_id: templateId } : { source_distribution_id: sourceId },
      });
      await onApplied();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (deleting) {
    return (
      <ConfirmModal title="Vorlage löschen?" text={`Die Vorlage „${deleting.name}“ wird gelöscht.`} error={error}
        onClose={() => setDeleting(null)}
        onConfirm={async () => {
          try {
            await api(`/api/legend-templates/${deleting.id}`, { method: "DELETE" });
            await templates.refetch();
            setTemplateId("");
            setDeleting(null);
          } catch (e) {
            setError(errorMessage(e));
            setDeleting(null);
          }
        }} />
    );
  }

  return (
    <Modal title="Zeilen übernehmen" onClose={onClose}
      footer={
        <>
          {mode === "template" && tpl && (
            <button className="btn btn-danger-outline" onClick={() => setDeleting(tpl)}>Vorlage löschen</button>
          )}
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose}>Abbrechen</button>
          <button className="btn btn-primary" disabled={busy || (mode === "template" ? !templateId : !sourceId)}
            onClick={() => void apply()}>
            Übernehmen
          </button>
        </>
      }>
      <ErrorBox error={error} />
      <div className="seg">
        <button className={mode === "template" ? "seg-btn on" : "seg-btn"} onClick={() => setMode("template")}>Vorlage</button>
        <button className={mode === "distribution" ? "seg-btn on" : "seg-btn"} onClick={() => setMode("distribution")}>
          Andere Verteilung
        </button>
      </div>
      <p className="muted small">
        Die Reihen und Zeilen werden <strong>hinten angehängt</strong>; vorhandene Zeilen bleiben unverändert. Nicht
        Benötigtes danach einfach löschen.
      </p>
      {mode === "template" ? (
        templates.data && templates.data.length === 0 ? (
          <p className="muted">Noch keine Vorlagen. Eine Legende über „⋯ Mehr → Als Vorlage speichern“ ablegen.</p>
        ) : (
          <>
            <SelectField label="Vorlage" value={templateId} onChange={(e) => setTemplateId(e.target.value)}
              options={[{ value: "", label: "— bitte wählen —" },
                ...(templates.data ?? []).map((t) => ({ value: t.id, label: `${t.name} (${t.circuit_count} Zeilen)` }))]} />
            {tpl && (
              <p className="small muted">
                {tpl.description && <>{tpl.description}<br /></>}
                Reihen: {tpl.rails.join(", ") || "—"} · angelegt von {tpl.created_by}
              </p>
            )}
          </>
        )
      ) : (
        <>
          <SelectField label="Projekt" value={projectId} onChange={(e) => { setProjectId(e.target.value); setSourceId(""); }}
            options={[{ value: "", label: "— bitte wählen —" },
              ...(projects.data ?? []).map((p) => ({ value: p.id, label: [p.number, p.name].filter(Boolean).join(" · ") }))]} />
          {projectId && (
            <SelectField label="Verteilung" value={sourceId} onChange={(e) => setSourceId(e.target.value)}
              options={[{ value: "", label: dists.length ? "— bitte wählen —" : "keine weitere Verteilung" },
                ...dists.map((d) => ({ value: d.id, label: d.name }))]} />
          )}
        </>
      )}
    </Modal>
  );
}

const NOT_OUTGOING = new Set(["RCD", "Klemme", "Hauptschalter", "Lasttrennschalter", "Überspannungsschutz"]);

/** Phasenverteilung: Zuordnung L1/L2/L3 je Stromkreis und Summe der Nennströme je Außenleiter. */
export function PhasePanel({ circuits, canEdit, onSet }: {
  circuits: Circuit[];
  canEdit: boolean;
  onSet: (id: string, phase: string) => void;
}) {
  // Einspeisung, reine FI-Schalter, Überspannungsschutz und Klemmen sind keine Abgänge
  const rows = useMemo(() => circuits.filter((c) => !c.hidden && !NOT_OUTGOING.has(c.device_type)), [circuits]);
  const sums = useMemo(() => {
    const s = { L1: { n: 0, a: 0 }, L2: { n: 0, a: 0 }, L3: { n: 0, a: 0 } };
    for (const c of rows) {
      const a = parseFloat((c.rated_current || "").replace(",", ".")) || 0;
      const ph = c.phase === "L1-L3" ? ["L1", "L2", "L3"] : ["L1", "L2", "L3"].includes(c.phase) ? [c.phase] : [];
      for (const p of ph) {
        s[p as "L1"].n += 1;
        s[p as "L1"].a += a;
      }
    }
    return s;
  }, [rows]);
  const single = rows.filter((c) => c.device_type === "LS" || c.device_type === "RCBO");
  const open = single.filter((c) => !c.phase).length;
  const amps = [sums.L1.a, sums.L2.a, sums.L3.a];
  const max = Math.max(...amps, 1);
  const min = Math.min(...amps);
  const skew = max > 0 && (max - min) / max > 0.3 && max - min >= 16;
  if (!single.length) return null;
  return (
    <details className="panel lg-phase-panel">
      <summary>
        Phasenverteilung{" "}
        <span className="muted small">
          {(["L1", "L2", "L3"] as const).map((p) => `${p}: ${sums[p].a.toLocaleString("de-DE")} A`).join(" · ")}
          {open > 0 && ` · ${open} ohne Phase`}
        </span>
        {skew && <span className="tag tag-warn"> Schieflast</span>}
      </summary>
      <div className="phase-bars">
        {(["L1", "L2", "L3"] as const).map((p) => (
          <div key={p} className="phase-bar">
            <span className="phase-name">{p}</span>
            <span className="phase-track"><span style={{ width: `${(sums[p].a / max) * 100}%` }} /></span>
            <span className="small">{sums[p].a.toLocaleString("de-DE")} A · {sums[p].n} Stromkreise</span>
          </div>
        ))}
      </div>
      {skew && (
        <p className="small warn-text">
          Die Summe der Nennströme ist ungleich verteilt (mehr als 30 % Unterschied). Das ist nur ein Anhaltspunkt – die
          tatsächliche Last hängt von den Verbrauchern ab.
        </p>
      )}
      <ul className="plain-list phase-list">
        {rows.map((c) => (
          <li key={c.id}>
            <span className="phase-label">
              <strong>{c.bmk || "—"}</strong> <span className="muted">{c.description}</span>{" "}
              <span className="small muted">{[c.characteristic + (c.rated_current || ""), c.poles].filter(Boolean).join(" · ")}</span>
            </span>
            <span className="seg seg-sm">
              {["L1", "L2", "L3", "L1-L3"].map((p) => (
                <button key={p} className={c.phase === p ? "seg-btn on" : "seg-btn"} disabled={!canEdit}
                  onClick={() => onSet(c.id, c.phase === p ? "" : p)} title={p === "L1-L3" ? "Drehstrom" : p}>
                  {p === "L1-L3" ? "3~" : p}
                </button>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
