import { ChangeEvent, DragEvent, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, formatDateTime } from "../api";
import { FIELD_LABELS } from "../legend/types";
import { PlanReview, ReviewOptions } from "../import/PlanReview";
import { LIVE } from "../live";

const ACCEPT = ".e-design,.pdf,.png,.jpg,.jpeg";

interface Board {
  key: string;
  name: string;
  rows: number;
  visible_rows: number;
  rails: string[];
  warnings: string[];
  distribution_id: string | null;
  distribution_name: string | null;
}
interface ImportInfo {
  id: string;
  project_id: string;
  kind: string;
  filename: string;
  size: number;
  uploaded_by: string;
  created_at: string;
  project: Record<string, string>;
  boards: Board[];
  duplicate?: boolean;
  kind_label: string;
  status: "ready" | "processing" | "error";
  error: string;
  progress: string;
  file_type: string;
  pages: number;
  method: string;
  edited: boolean;
  document: boolean;
}
interface ImportDetail extends ImportInfo {
  permissions: string[];
  project_name: string;
  distributions: { id: string; name: string }[];
}
interface DiffRow {
  status: "added" | "changed" | "conflict" | "unchanged" | "removed";
  source_key: string;
  rail: string;
  category: string;
  circuit_id?: string;
  fields: Record<string, string | boolean>;
  changes: Record<string, [string, string]>;
  conflicts: Record<string, { current: string; import: string; last_import: string }>;
  raw: { kennung?: string; beschreibung?: string; seite?: number; artikel?: string[]; bemessung?: string[] };
  protected?: boolean;
}
interface Preview {
  rows: DiffRow[];
  counts: Record<string, number>;
  rails: string[];
  warnings: string[];
}
interface Options extends ReviewOptions {
  default_import: string[];
  default_visible: string[];
}
interface BoardChoice {
  selected: boolean;
  target: string; // "" = neue UV
  name: string;
  importCats: string[];
  visibleCats: string[];
  deleteRemoved: boolean;
  takeImport: string[];
}

const STATUS: Record<DiffRow["status"], string> = {
  added: "neu",
  changed: "geändert",
  conflict: "Konflikt",
  unchanged: "unverändert",
  removed: "entfällt",
};

export default function ImportPage() {
  const { id: projectId } = useParams<{ id: string }>();
  const [params] = useSearchParams();
  const preferredUv = params.get("uv");
  const qc = useQueryClient();
  const [importId, setImportId] = useState<string | null>(params.get("datei"));
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const [method, setMethod] = useState("auto");
  const options = useQuery({ queryKey: ["import-options"], queryFn: () => api<Options>("/api/import/options"), staleTime: 60_000 });

  const history = useQuery({
    queryKey: ["imports", projectId],
    queryFn: () => api<ImportInfo[]>(`/api/projects/${projectId}/imports`),
    ...LIVE,
  });
  const project = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api<{ id: string; name: string; permissions: string[] }>(`/api/projects/${projectId}`),
  });

  async function upload(file: File) {
    setError(null);
    const lower = file.name.toLowerCase();
    if (!ACCEPT.split(",").some((ext) => lower.endsWith(ext))) {
      setError("Bitte ein StriePlan-Projekt (.e-design), ein PDF oder ein Foto (PNG/JPG) wählen.");
      return;
    }
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("method", method);
      const res = await api<ImportInfo>(`/api/projects/${projectId}/imports`, { method: "POST", body: fd });
      await qc.invalidateQueries({ queryKey: ["imports", projectId] });
      setImportId(res.id);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setUploading(false);
    }
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    const f = e.dataTransfer.files?.[0];
    if (f) void upload(f);
  };

  return (
    <div className="import-page">
      <nav className="breadcrumb">
        <Link to="/">Projekte</Link> <span>›</span> <Link to={`/projekte/${projectId}`}>{project.data?.name ?? "Projekt"}</Link>{" "}
        <span>›</span> <span>Import</span>
      </nav>
      <h1>Verteilerplan importieren</h1>

      {!importId && (
        <>
          <label
            className={`dropzone ${drag ? "drag" : ""}`}
            onDragOver={(e) => (e.preventDefault(), setDrag(true))}
            onDragLeave={() => setDrag(false)}
            onDrop={onDrop}
          >
            <input
              type="file"
              accept={ACCEPT}
              disabled={uploading}
              onChange={(e: ChangeEvent<HTMLInputElement>) => e.target.files?.[0] && void upload(e.target.files[0])}
            />
            <strong>{uploading ? "Wird hochgeladen …" : "Verteilerplan auswählen oder hierher ziehen"}</strong>
            <span className="muted small">
              StriePlan-Projekt (.e-design) – am genauesten, alle Verteiler werden erkannt. Alternativ Plan als PDF oder Foto. Die
              Originaldatei wird versioniert an der UV gespeichert.
            </span>
          </label>
          <div className="method-row">
            <label>
              Auswertung von PDF/Foto{" "}
              <select value={method} onChange={(e) => setMethod(e.target.value)}>
                {(options.data?.methods ?? [{ key: "auto", label: "Automatisch", available: true }]).map((m) => (
                  <option key={m.key} value={m.key} disabled={!m.available}>
                    {m.label}
                    {m.available ? "" : " (nicht eingerichtet)"}
                  </option>
                ))}
              </select>
            </label>
            <span className="muted small">
              {method === "ai"
                ? "Der Plan wird zur Auswertung an Anthropic (Claude) übertragen."
                : method === "auto"
                  ? "Textebene des PDFs, bei Scans und Fotos automatisch Texterkennung."
                  : method === "ocr"
                    ? "Texterkennung auf dem Server – für Scans und Fotos."
                    : "Nur die Textebene des PDFs (exportierte Pläne)."}
            </span>
          </div>
          {error && <div className="alert alert-error">{error}</div>}

          {(history.data?.length ?? 0) > 0 && (
            <section className="panel">
              <h2>Bereits hochgeladene Dateien</h2>
              <ul className="plain-list">
                {history.data!.map((h) => (
                  <li key={h.id} className="row-between">
                    <span>
                      <strong>{h.filename}</strong>{" "}
                      <span className="muted small">
                        {formatDateTime(h.created_at)} · {h.uploaded_by} · {h.kind_label}
                        {h.status === "ready" ? ` · ${h.boards.length} Verteiler` : h.status === "error" ? " · Fehler" : " · wird ausgewertet"}
                      </span>
                    </span>
                    <span className="btn-row">
                      <a className="btn btn-ghost" href={`/api/imports/${h.id}/download`}>
                        Original
                      </a>
                      <button className="btn" onClick={() => setImportId(h.id)}>
                        Erneut verwenden
                      </button>
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}

      {importId && <ImportWizard importId={importId} preferredUv={preferredUv} onReset={() => setImportId(null)} />}
    </div>
  );
}

function ImportWizard({ importId, preferredUv, onReset }: { importId: string; preferredUv: string | null; onReset: () => void }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const detail = useQuery({
    queryKey: ["import", importId],
    queryFn: () => api<ImportDetail>(`/api/imports/${importId}`),
    refetchInterval: (query) => (query.state.data?.status === "processing" ? 1500 : false),
  });
  const options = useQuery({ queryKey: ["import-options"], queryFn: () => api<Options>("/api/import/options"), staleTime: 60_000 });
  const [reviewDirty, setReviewDirty] = useState(false);
  const [choices, setChoices] = useState<Record<string, BoardChoice>>({});
  const [active, setActive] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<
    { board_key: string; distribution_id: string; distribution_name: string; added: number; updated: number; removed: number; version: number; created: boolean }[] | null
  >(null);

  // Vorbelegung: bekannte Zuordnung, sonst neue UV; von einer UV aus aufgerufen -> diese UV
  // Auch neu belegen, wenn eine erneute Auswertung andere Verteiler liefert (z. B. anderer Name per OCR) –
  // sonst zeigt die Auswahl auf Verteiler, die es nicht mehr gibt.
  const boardSig = detail.data?.status === "ready" ? detail.data.boards.map((b) => b.key).join("\u0000") : "";
  useEffect(() => {
    if (!detail.data || detail.data.status !== "ready" || !options.data) return;
    const keys = Object.keys(choices);
    if (keys.length && detail.data.boards.every((b) => b.key in choices) && keys.length === detail.data.boards.length) return;
    const d = detail.data;
    const init: Record<string, BoardChoice> = {};
    const single = d.boards.length === 1;
    for (const b of d.boards) {
      const pre = preferredUv && (single || b.distribution_id === preferredUv) ? preferredUv : b.distribution_id;
      init[b.key] = {
        selected: preferredUv ? pre === preferredUv : true,
        target: pre ?? "",
        name: b.name,
        importCats: options.data.default_import,
        visibleCats: options.data.default_visible,
        deleteRemoved: true,
        takeImport: [],
      };
    }
    setChoices(init);
    setActive(d.boards.find((b) => init[b.key].selected)?.key ?? d.boards[0]?.key ?? null);
  }, [detail.data, options.data, preferredUv, choices, boardSig]);

  if (detail.isLoading || options.isLoading) return <p>Lade …</p>;
  if (detail.error || !detail.data) return <div className="alert alert-error">{(detail.error as Error)?.message}</div>;
  const d = detail.data;
  const canCreate = d.permissions.includes("distribution.edit");
  const canImport = d.permissions.includes("import.run");

  async function reanalyze(m: string) {
    setError(null);
    try {
      await api(`/api/imports/${importId}/analyze`, { method: "POST", body: { method: m } });
      setChoices({});
      setActive(null);
      await qc.invalidateQueries({ queryKey: ["import", importId] });
      await qc.invalidateQueries({ queryKey: ["import-result", importId] });
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const header = (
    <section className="panel">
      <div className="row-between">
        <div>
          <h2>{d.filename}</h2>
          <p className="muted small">
            {d.kind_label} · hochgeladen {formatDateTime(d.created_at)} von {d.uploaded_by}
            {d.pages ? ` · ${d.pages} ${d.pages === 1 ? "Seite" : "Seiten"}` : ""}
            {d.project?.name ? ` · Projekt in der Datei: ${d.project.name}` : ""}
            {d.edited ? " · von Hand korrigiert" : ""}
          </p>
        </div>
        <div className="btn-row">
          <a className="btn btn-ghost" href={`/api/imports/${importId}/download`}>
            Original herunterladen
          </a>
          <button className="btn" onClick={onReset}>
            Andere Datei
          </button>
        </div>
      </div>
    </section>
  );

  if (d.status === "processing") {
    return (
      <>
        {header}
        <section className="panel analysis-status" aria-live="polite">
          <span className="spinner" aria-hidden />
          <div>
            <strong>Plan wird ausgewertet …</strong>
            <p className="muted small">{d.progress || "Bitte einen Moment Geduld."} Die Seite aktualisiert sich automatisch.</p>
          </div>
        </section>
      </>
    );
  }
  if (d.status === "error") {
    return (
      <>
        {header}
        <section className="panel">
          <div className="alert alert-error">{d.error || "Die Auswertung ist fehlgeschlagen."}</div>
          {canImport && options.data && (
            <div className="btn-row">
              <span className="muted small">Anders auswerten:</span>
              {options.data.methods
                .filter((m) => m.key !== "auto")
                .map((m) => (
                  <button key={m.key} className="btn" disabled={!m.available} onClick={() => void reanalyze(m.key)}>
                    {m.label}
                  </button>
                ))}
            </div>
          )}
          {error && <div className="alert alert-error">{error}</div>}
        </section>
      </>
    );
  }
  const set = (key: string, patch: Partial<BoardChoice>) => setChoices((c) => ({ ...c, [key]: { ...c[key], ...patch } }));
  const selected = d.boards.filter((b) => choices[b.key]?.selected);
  const activeBoard = active ? d.boards.find((b) => b.key === active) : undefined;

  async function apply() {
    setApplying(true);
    setError(null);
    try {
      const res = await api<{ results: NonNullable<typeof results> }>(`/api/imports/${importId}/apply`, {
        method: "POST",
        body: {
          boards: selected.map((b) => {
            const c = choices[b.key];
            return {
              board_key: b.key,
              distribution_id: c.target || null,
              name: c.name,
              options: { import_categories: c.importCats, visible_categories: c.visibleCats },
              delete_removed: c.deleteRemoved,
              take_import: c.takeImport,
            };
          }),
        },
      });
      setResults(res.results);
      await qc.invalidateQueries({ queryKey: ["project", d.project_id] });
      await qc.invalidateQueries({ queryKey: ["import", importId] });
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setApplying(false);
    }
  }

  if (results) {
    return (
      <section className="panel">
        <h2>Import übernommen</h2>
        <ul className="plain-list">
          {results.map((r) => (
            <li key={r.board_key} className="row-between">
              <span>
                <strong>{r.distribution_name}</strong> {r.created && <span className="tag">neu angelegt</span>}{" "}
                <span className="muted small">
                  Version {r.version}: {r.added} neu, {r.updated} geändert, {r.removed} entfernt
                </span>
              </span>
              <Link className="btn btn-primary" to={`/verteilungen/${r.distribution_id}/legende`}>
                Legende prüfen
              </Link>
            </li>
          ))}
        </ul>
        <button className="btn" onClick={() => navigate(`/projekte/${d.project_id}`)}>
          Zum Projekt
        </button>
      </section>
    );
  }

  return (
    <>
      {header}
      {d.document && options.data && (
        <PlanReview
          importId={importId}
          pages={d.pages}
          kindLabel={d.kind_label}
          options={options.data}
          canEdit={canImport}
          onDirty={setReviewDirty}
          onReanalyze={reanalyze}
          onSaved={() => {
            setChoices({});
            void qc.invalidateQueries({ queryKey: ["import", importId] });
            void qc.invalidateQueries({ queryKey: ["import-preview", importId] });
          }}
        />
      )}
      <section className="panel">
        <h3 className="form-section">{d.document ? "In die Legende übernehmen" : "Verteiler in der Datei"}</h3>
        <div className="board-list">
          {d.boards.map((b) => {
            const c = choices[b.key];
            if (!c) return null;
            return (
              <div key={b.key} className={`board-item ${active === b.key ? "active" : ""} ${c.selected ? "" : "off"}`}>
                <label className="lg-check">
                  <input type="checkbox" checked={c.selected} onChange={(e) => set(b.key, { selected: e.target.checked })} />
                  <strong>{b.name}</strong>
                </label>
                <span className="muted small">
                  {b.visible_rows} Schutzorgane/Schalter · {b.rows} Geräte gesamt
                </span>
                <select
                  value={c.target}
                  disabled={!c.selected}
                  aria-label={`Ziel für ${b.name}`}
                  onChange={(e) => set(b.key, { target: e.target.value })}
                >
                  {canCreate && <option value="">Neue UV anlegen</option>}
                  {!canCreate && !c.target && <option value="">– UV wählen –</option>}
                  {d.distributions.map((x) => (
                    <option key={x.id} value={x.id}>
                      In „{x.name}“ übernehmen
                    </option>
                  ))}
                </select>
                {c.target === "" && canCreate && (
                  <input value={c.name} disabled={!c.selected} aria-label="Name der neuen UV" onChange={(e) => set(b.key, { name: e.target.value })} />
                )}
                <button className="btn btn-ghost" disabled={!c.selected} onClick={() => setActive(b.key)}>
                  Prüfen
                </button>
                {b.warnings.map((w) => (
                  <span key={w} className="small err-text">
                    {w}
                  </span>
                ))}
              </div>
            );
          })}
        </div>
      </section>

      {activeBoard && choices[activeBoard.key] && options.data && (
        <BoardReview
          key={activeBoard.key + choices[activeBoard.key].target}
          importId={importId}
          board={activeBoard}
          choice={choices[activeBoard.key]}
          options={options.data}
          onChange={(p) => set(activeBoard.key, p)}
        />
      )}

      {error && <div className="alert alert-error">{error}</div>}
      <div className="sticky-actions">
        <span className="muted small">
          {reviewDirty ? "Bitte zuerst die Korrekturen speichern." : `${selected.length} von ${d.boards.length} Verteilern ausgewählt`}
        </span>
        <button
          className="btn btn-primary"
          disabled={applying || reviewDirty || selected.length === 0 || selected.some((b) => !choices[b.key].target && !canCreate)}
          onClick={() => void apply()}
        >
          {applying ? "Übernehme …" : "Import übernehmen"}
        </button>
      </div>
    </>
  );
}

function BoardReview({
  importId,
  board,
  choice,
  options,
  onChange,
}: {
  importId: string;
  board: Board;
  choice: BoardChoice;
  options: Options;
  onChange: (p: Partial<BoardChoice>) => void;
}) {
  const [filter, setFilter] = useState<"relevant" | "all">("relevant");
  const body = useMemo(
    () => ({
      board_key: board.key,
      distribution_id: choice.target || null,
      options: { import_categories: choice.importCats, visible_categories: choice.visibleCats },
    }),
    [board.key, choice.target, choice.importCats, choice.visibleCats],
  );
  const q = useQuery({
    queryKey: ["import-preview", importId, body],
    queryFn: () => api<Preview>(`/api/imports/${importId}/preview`, { method: "POST", body }),
  });
  const toggle = (list: string[], k: string) => (list.includes(k) ? list.filter((x) => x !== k) : [...list, k]);
  const isReimport = !!choice.target && (q.data?.rows.some((r) => r.status !== "added") ?? false);
  const rows = (q.data?.rows ?? []).filter((r) => filter === "all" || r.status !== "unchanged");

  return (
    <section className="panel">
      <div className="row-between">
        <h2>Abgleich mit der Legende: {board.name}</h2>
        {q.data && (
          <div className="diff-counts">
            {(["added", "changed", "conflict", "removed", "unchanged"] as const).map((k) =>
              q.data!.counts[k] ? (
                <span key={k} className={`diff-badge st-${k}`}>
                  {q.data!.counts[k]} {STATUS[k]}
                </span>
              ) : null,
            )}
          </div>
        )}
      </div>

      <details className="import-options">
        <summary>Optionen: übernommene und sichtbare Gerätearten</summary>
        <table className="table opt-table">
          <thead>
            <tr>
              <th>Geräteart</th>
              <th>übernehmen</th>
              <th>in Legende sichtbar</th>
            </tr>
          </thead>
          <tbody>
            {options.categories.map((c) => (
              <tr key={c.key}>
                <td>{c.label}</td>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`${c.label} übernehmen`}
                    checked={choice.importCats.includes(c.key)}
                    onChange={() => onChange({ importCats: toggle(choice.importCats, c.key) })}
                  />
                </td>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`${c.label} sichtbar`}
                    disabled={!choice.importCats.includes(c.key)}
                    checked={choice.visibleCats.includes(c.key)}
                    onChange={() => onChange({ visibleCats: toggle(choice.visibleCats, c.key) })}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">Ausgeblendete Zeilen stehen im Editor, erscheinen aber nicht im Legenden-PDF.</p>
      </details>

      {isReimport && (
        <div className="alert alert-info">
          Erneuter Import in eine bestehende UV: Bestehende Zeilen werden aktualisiert (Messwerte bleiben erhalten), von Hand
          angelegte Zeilen bleiben unberührt. Bei Konflikten bleibt standardmäßig der Wert aus der App.
          <label className="lg-check" style={{ marginTop: "0.5rem" }}>
            <input type="checkbox" checked={choice.deleteRemoved} onChange={(e) => onChange({ deleteRemoved: e.target.checked })} />
            Zeilen löschen, die im neuen Plan nicht mehr vorkommen
          </label>
        </div>
      )}

      {q.isLoading && <p>Lese Plan …</p>}
      {q.error && <div className="alert alert-error">{(q.error as Error).message}</div>}
      {q.data && (
        <>
          <div className="toolbar">
            <label className="lg-check">
              <input type="checkbox" checked={filter === "all"} onChange={(e) => setFilter(e.target.checked ? "all" : "relevant")} />
              Unveränderte Zeilen anzeigen
            </label>
          </div>
          <div className="table-wrap">
            <table className="table diff-table">
              <thead>
                <tr>
                  <th>Status</th>
                  <th>Reihe</th>
                  <th>FI</th>
                  <th>F</th>
                  <th>Bezeichnung</th>
                  <th>Typ</th>
                  <th>Absicherung</th>
                  <th>pol.</th>
                  <th>Leitung</th>
                  <th>Quelle</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <DiffTableRow
                    key={r.source_key + r.status}
                    r={r}
                    take={choice.takeImport.includes(r.source_key)}
                    onTake={(v) =>
                      onChange({ takeImport: v ? [...choice.takeImport, r.source_key] : choice.takeImport.filter((x) => x !== r.source_key) })
                    }
                  />
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={10} className="muted">
                      Keine Änderungen gegenüber der bestehenden Legende.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

function val(r: DiffRow, f: string) {
  const v = r.fields[f];
  const ch = r.changes[f];
  const cf = r.conflicts[f];
  if (ch)
    return (
      <>
        <del>{ch[0] || "–"}</del> <ins>{ch[1] || "–"}</ins>
      </>
    );
  if (cf)
    return (
      <span className="conflict-cell" title={`App: ${cf.current} · Plan: ${cf.import}`}>
        {cf.current || "–"} <span className="muted">/ Plan: {cf.import || "–"}</span>
      </span>
    );
  return <>{String(v ?? "")}</>;
}

function DiffTableRow({ r, take, onTake }: { r: DiffRow; take: boolean; onTake: (v: boolean) => void }) {
  const rating = [r.fields.characteristic, r.fields.rated_current && `${r.fields.rated_current} A`, r.fields.rcd_residual_ma && `${r.fields.rcd_residual_ma} mA`]
    .filter(Boolean)
    .join(" · ");
  const changedRating = r.changes.characteristic || r.changes.rated_current || r.changes.rcd_residual_ma;
  return (
    <tr className={`diff-row st-${r.status} ${r.fields.hidden ? "is-hidden" : ""}`}>
      <td data-label="Status">
        <span className={`diff-badge st-${r.status}`}>{STATUS[r.status]}</span>
        {r.fields.hidden && <div className="muted small">ausgeblendet</div>}
        {r.status === "conflict" && (
          <label className="lg-check small">
            <input type="checkbox" checked={take} onChange={(e) => onTake(e.target.checked)} /> Planwert übernehmen
          </label>
        )}
        {r.protected && <div className="small">bleibt (Messwerte)</div>}
      </td>
      <td data-label="Reihe">{r.rail}</td>
      <td data-label="FI">{val(r, "rcd_ref")}</td>
      <td data-label="F">
        <strong>{val(r, "bmk")}</strong>
      </td>
      <td data-label="Bezeichnung">{val(r, "description")}</td>
      <td data-label="Typ">{val(r, "device_type")}</td>
      <td data-label="Absicherung">
        {changedRating ? (
          <>
            {val(r, "characteristic")} {val(r, "rated_current")} {r.changes.rcd_residual_ma && val(r, "rcd_residual_ma")}
          </>
        ) : (
          rating
        )}
      </td>
      <td data-label="pol.">{val(r, "poles")}</td>
      <td data-label="Leitung">{val(r, "cable_cross_section")}</td>
      <td data-label="Quelle" className="muted small">
        {r.raw.seite ? `S. ${r.raw.seite} · ` : ""}
        {r.raw.kennung}
        {r.raw.artikel?.[0] ? ` · ${r.raw.artikel[0]}` : ""}
        {Object.keys(r.conflicts).length > 0 && (
          <div>Konflikt: {Object.keys(r.conflicts).map((k) => FIELD_LABELS[k] ?? k).join(", ")}</div>
        )}
      </td>
    </tr>
  );
}
