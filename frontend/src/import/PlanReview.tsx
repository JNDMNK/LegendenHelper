import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../api";
import { CHARACTERISTICS, CROSS_SECTIONS, CURRENTS, newId } from "../legend/types";

/** Eine erkannte Zeile, wie sie die Auswertung (PDF-Text, OCR, KI) liefert. */
export interface PlanRow {
  source_key: string;
  rail: string;
  category: string;
  bmk: string;
  rcd_ref: string;
  description: string;
  device_type: string;
  characteristic: string;
  rated_current: string;
  poles: string;
  rcd_residual_ma: string;
  rcd_type: string;
  cable_cross_section: string;
  raw: { seite?: number | null; bbox?: number[]; bemessung?: string; ziel?: string; quelle?: string; konfidenz?: number; bearbeitet?: boolean };
}
interface PlanBoard {
  key: string;
  name: string;
  rails: string[];
  warnings: string[];
  rows: PlanRow[];
}
interface PlanResult {
  boards: PlanBoard[];
}
export interface ReviewOptions {
  categories: { key: string; label: string }[];
  methods: { key: string; label: string; available: boolean }[];
  device_types: string[];
  poles: string[];
  rcd_types: string[];
}

type Row = PlanRow & { _id: string };

const EMPTY: Omit<PlanRow, "raw"> = {
  source_key: "",
  rail: "",
  category: "schutz",
  bmk: "",
  rcd_ref: "",
  description: "",
  device_type: "LS",
  characteristic: "",
  rated_current: "",
  poles: "",
  rcd_residual_ma: "",
  rcd_type: "",
  cable_cross_section: "",
};

export function PlanReview({
  importId,
  pages,
  kindLabel,
  options,
  canEdit,
  onSaved,
  onReanalyze,
  onDirty,
}: {
  importId: string;
  pages: number;
  kindLabel: string;
  options: ReviewOptions;
  canEdit: boolean;
  onSaved: () => void;
  onReanalyze: (method: string) => Promise<void>;
  onDirty?: (dirty: boolean) => void;
}) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["import-result", importId], queryFn: () => api<PlanResult>(`/api/imports/${importId}/result`) });
  const [boardKey, setBoardKey] = useState<string | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [name, setName] = useState("");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [sel, setSel] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | "visible" | "unsure">("all");
  const [method, setMethod] = useState("ocr");
  const viewer = useRef<HTMLDivElement>(null);
  const table = useRef<HTMLDivElement>(null);

  const board = q.data?.boards.find((b) => b.key === boardKey) ?? q.data?.boards[0];
  useEffect(() => {
    if (!board || dirty) return;
    setBoardKey(board.key);
    setName(board.name);
    setRows(board.rows.map((r) => ({ ...r, _id: newId() })));
    const first = board.rows.find((r) => r.raw.seite)?.raw.seite;
    if (first) setPage(first);
  }, [board, dirty]);

  useEffect(() => onDirty?.(dirty), [dirty, onDirty]);

  const rails = useMemo(() => Array.from(new Set(rows.map((r) => r.rail).filter(Boolean))), [rows]);
  const selected = rows.find((r) => r._id === sel);
  const onPage = rows.filter((r) => r.raw.seite === page && r.raw.bbox);
  const unsure = (r: Row) => (r.raw.konfidenz !== undefined && r.raw.konfidenz < 70) || (!r.bmk && !r.description);
  const shown = rows.filter((r) =>
    filter === "all" ? true : filter === "unsure" ? unsure(r) : ["schutz", "schalter"].includes(r.category),
  );

  function select(r: Row) {
    setSel(r._id);
    if (r.raw.seite) setPage(r.raw.seite);
  }
  // markiertes Gerät in den sichtbaren Bereich scrollen
  useEffect(() => {
    if (!selected?.raw.bbox || selected.raw.seite !== page) return;
    const el = viewer.current?.querySelector<HTMLElement>(".pr-box.sel");
    el?.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
  }, [selected, page, zoom]);

  function update(id: string, patch: Partial<PlanRow>) {
    setRows((rs) => rs.map((r) => (r._id === id ? { ...r, ...patch, raw: { ...r.raw, bearbeitet: true } } : r)));
    setDirty(true);
  }
  function remove(id: string) {
    setRows((rs) => rs.filter((r) => r._id !== id));
    setDirty(true);
  }
  function add() {
    const after = rows.findIndex((r) => r._id === sel);
    const base = after >= 0 ? rows[after] : rows[rows.length - 1];
    const row: Row = { ...EMPTY, rail: base?.rail || "Einspeisung", rcd_ref: base?.rcd_ref || "", raw: { seite: page, bearbeitet: true }, _id: newId() };
    setRows((rs) => {
      const i = after >= 0 ? after + 1 : rs.length;
      return [...rs.slice(0, i), row, ...rs.slice(i)];
    });
    setSel(row._id);
    setDirty(true);
  }

  async function save(): Promise<boolean> {
    if (!board) return false;
    setSaving(true);
    setError(null);
    try {
      await api(`/api/imports/${importId}/boards/${encodeURIComponent(board.key)}`, {
        method: "PUT",
        body: { name, rows: rows.map(({ _id, ...r }) => r) },
      });
      setDirty(false);
      await qc.invalidateQueries({ queryKey: ["import-result", importId] });
      onSaved();
      return true;
    } catch (e) {
      setError(errorMessage(e));
      return false;
    } finally {
      setSaving(false);
    }
  }

  if (q.isLoading) return <p>Lade Erkennung …</p>;
  if (q.error || !board) return <div className="alert alert-error">{errorMessage(q.error)}</div>;

  return (
    <section className="panel plan-review">
      <div className="row-between">
        <div>
          <h2>Erkennung prüfen</h2>
          <p className="muted small">
            Ausgewertet per {kindLabel}. Zeile anklicken, um sie im Plan zu sehen – Werte direkt korrigieren, Zeilen ergänzen oder
            löschen. Danach unten übernehmen.
          </p>
        </div>
        {canEdit && (
          <div className="btn-row">
            <select value={method} onChange={(e) => setMethod(e.target.value)} aria-label="Auswertung">
              {options.methods
                .filter((m) => m.key !== "auto")
                .map((m) => (
                  <option key={m.key} value={m.key} disabled={!m.available}>
                    {m.label}
                    {m.available ? "" : " (nicht verfügbar)"}
                  </option>
                ))}
            </select>
            <button
              className="btn btn-ghost"
              onClick={() => {
                if (window.confirm("Neu auswerten? Ihre Korrekturen in dieser Prüfansicht gehen dabei verloren.")) {
                  setDirty(false);
                  void onReanalyze(method);
                }
              }}
            >
              Neu auswerten
            </button>
          </div>
        )}
      </div>
      {board.warnings.map((w) => (
        <div key={w} className="alert alert-warn small">
          {w}
        </div>
      ))}

      <div className="pr-split">
        <div className="pr-viewer">
          <div className="pr-toolbar">
            <button className="btn btn-ghost" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Vorherige Seite">
              ‹
            </button>
            <span className="small">
              Seite {page} / {pages}
            </span>
            <button className="btn btn-ghost" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label="Nächste Seite">
              ›
            </button>
            <span className="pr-spacer" />
            <button className="btn btn-ghost" onClick={() => setZoom((z) => Math.max(0.5, z / 1.25))} aria-label="Verkleinern">
              −
            </button>
            <span className="small">{Math.round(zoom * 100)} %</span>
            <button className="btn btn-ghost" onClick={() => setZoom((z) => Math.min(4, z * 1.25))} aria-label="Vergrößern">
              +
            </button>
          </div>
          <div className="pr-canvas" ref={viewer}>
            <div className="pr-page" style={{ width: `${zoom * 100}%` }}>
              <img src={`/api/imports/${importId}/pages/${page}`} alt={`Planseite ${page}`} draggable={false} />
              {onPage.map((r) => {
                const [x0, y0, x1, y1] = r.raw.bbox!;
                return (
                  <button
                    key={r._id}
                    type="button"
                    className={`pr-box ${r._id === sel ? "sel" : ""}`}
                    title={`${r.bmk} ${r.description}`}
                    style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }}
                    onClick={() => {
                      setSel(r._id);
                      requestAnimationFrame(() =>
                        table.current?.querySelector("tr.sel")?.scrollIntoView({ block: "center", behavior: "smooth" }),
                      );
                    }}
                  />
                );
              })}
            </div>
          </div>
        </div>

        <div className="pr-table-wrap">
          <div className="pr-toolbar">
            <label className="small">
              Verteiler{" "}
              <input value={name} disabled={!canEdit} onChange={(e) => (setName(e.target.value), setDirty(true))} aria-label="Name des Verteilers" />
            </label>
            <span className="pr-spacer" />
            <select value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)} aria-label="Filter">
              <option value="all">Alle {rows.length} Zeilen</option>
              <option value="visible">Nur Schutzorgane/Schalter</option>
              <option value="unsure">Nur unsichere ({rows.filter(unsure).length})</option>
            </select>
          </div>
          <div className="pr-table-scroll" ref={table}>
            <table className="pr-table">
              <thead>
                <tr>
                  <th>S.</th>
                  <th>BMK</th>
                  <th>Bezeichnung</th>
                  <th>Typ</th>
                  <th>Char.</th>
                  <th>In</th>
                  <th>Pole</th>
                  <th>IΔn</th>
                  <th>FI</th>
                  <th>qmm</th>
                  <th>Reihe</th>
                  <th>Kategorie</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr
                    key={r._id}
                    className={`${r._id === sel ? "sel" : ""} ${unsure(r) ? "unsure" : ""}`}
                    onClick={() => select(r)}
                    title={[r.raw.bemessung && `Plan: ${r.raw.bemessung}`, r.raw.konfidenz !== undefined && `Erkennung ${r.raw.konfidenz} %`]
                      .filter(Boolean)
                      .join(" · ")}
                  >
                    <td className="muted">{r.raw.seite ?? "–"}</td>
                    <td>
                      <input className="w-s" value={r.bmk} disabled={!canEdit} onChange={(e) => update(r._id, { bmk: e.target.value })} aria-label="BMK" />
                    </td>
                    <td>
                      <input
                        className="w-l"
                        value={r.description}
                        disabled={!canEdit}
                        onChange={(e) => update(r._id, { description: e.target.value })}
                        aria-label="Bezeichnung"
                      />
                    </td>
                    <td>
                      <select value={r.device_type} disabled={!canEdit} onChange={(e) => update(r._id, { device_type: e.target.value })} aria-label="Gerätetyp">
                        {options.device_types.map((t) => (
                          <option key={t}>{t}</option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <input
                        className="w-xs"
                        list="pr-chars"
                        value={r.characteristic}
                        disabled={!canEdit}
                        onChange={(e) => update(r._id, { characteristic: e.target.value })}
                        aria-label="Charakteristik"
                      />
                    </td>
                    <td>
                      <input
                        className="w-xs"
                        list="pr-currents"
                        value={r.rated_current}
                        disabled={!canEdit}
                        onChange={(e) => update(r._id, { rated_current: e.target.value })}
                        aria-label="Nennstrom"
                      />
                    </td>
                    <td>
                      <select value={r.poles} disabled={!canEdit} onChange={(e) => update(r._id, { poles: e.target.value })} aria-label="Pole">
                        {options.poles.map((p) => (
                          <option key={p} value={p}>
                            {p || "–"}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <input
                        className="w-xs"
                        value={r.rcd_residual_ma}
                        disabled={!canEdit}
                        onChange={(e) => update(r._id, { rcd_residual_ma: e.target.value })}
                        aria-label="IΔn"
                      />
                    </td>
                    <td>
                      <input className="w-s" value={r.rcd_ref} disabled={!canEdit} onChange={(e) => update(r._id, { rcd_ref: e.target.value })} aria-label="FI" />
                    </td>
                    <td>
                      <input
                        className="w-s"
                        list="pr-qmm"
                        value={r.cable_cross_section}
                        disabled={!canEdit}
                        onChange={(e) => update(r._id, { cable_cross_section: e.target.value })}
                        aria-label="Querschnitt"
                      />
                    </td>
                    <td>
                      <input
                        className="w-s"
                        list="pr-rails"
                        value={r.rail}
                        disabled={!canEdit}
                        onChange={(e) => update(r._id, { rail: e.target.value })}
                        aria-label="Reihe"
                      />
                    </td>
                    <td>
                      <select value={r.category} disabled={!canEdit} onChange={(e) => update(r._id, { category: e.target.value })} aria-label="Kategorie">
                        {options.categories.map((c) => (
                          <option key={c.key} value={c.key}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      {canEdit && (
                        <button
                          className="btn btn-ghost btn-icon"
                          title="Zeile löschen"
                          aria-label="Zeile löschen"
                          onClick={(e) => (e.stopPropagation(), remove(r._id))}
                        >
                          ×
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <datalist id="pr-chars">{CHARACTERISTICS.concat(["D01", "D02", "D03", "NH00", "NH1"]).map((c) => <option key={c} value={c} />)}</datalist>
            <datalist id="pr-currents">{CURRENTS.map((c) => <option key={c} value={c} />)}</datalist>
            <datalist id="pr-qmm">{CROSS_SECTIONS.map((c) => <option key={c} value={c} />)}</datalist>
            <datalist id="pr-rails">{rails.map((c) => <option key={c} value={c} />)}</datalist>
          </div>
          {error && <div className="alert alert-error">{error}</div>}
          {canEdit && (
            <div className="row-between pr-actions">
              <button className="btn" onClick={add}>
                + Zeile
              </button>
              <span className="btn-row">
                {dirty && <span className="muted small">Ungespeicherte Korrekturen</span>}
                <button className="btn btn-primary" disabled={!dirty || saving} onClick={() => void save()}>
                  {saving ? "Speichere …" : "Korrekturen speichern"}
                </button>
              </span>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
