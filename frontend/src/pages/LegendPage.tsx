import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { PdfButton } from "../components/PdfButton";
import { MailButton } from "../components/MailButton";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  closestCorners,
  DndContext,
  DragEndEvent,
  DragOverEvent,
  DragOverlay,
  DragStartEvent,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import { arrayMove, SortableContext, sortableKeyboardCoordinates, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { api } from "../api";
import { REFRESH_MS } from "../live";
import { ConfirmModal } from "../components/Modal";
import CircuitRow, { LegendDatalists, RowActions } from "../legend/CircuitRow";
import HistoryModal from "../legend/HistoryModal";
import { LegendToolsMenu, PhasePanel } from "../legend/LegendTools";
import { Circuit, LegendData, LegendHeader } from "../legend/types";
import { containerOf, EditorState, NO_RAIL, useLegendEditor } from "../legend/useLegendEditor";

export default function LegendPage() {
  const { id } = useParams<{ id: string }>();
  const { data, isLoading, error } = useQuery({
    queryKey: ["legend", id],
    queryFn: () => api<LegendData>(`/api/distributions/${id}/legend`),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    // im Offline-Cache behalten, damit die Legende auch ohne Netz geöffnet werden kann (Abgleich beim Öffnen)
  });
  if (isLoading) return <p>Lade Legende …</p>;
  if (error || !data) return <div className="alert alert-error">{(error as Error)?.message ?? "Nicht gefunden"}</div>;
  return <LegendEditor key={id} data={data} />;
}

/** Anzahl Legendenblätter: Blatt 1 hat 22 Zeilen, jedes weitere 30. */
function sheetCount(rows: number): number {
  return rows <= 22 ? 1 : 1 + Math.ceil((rows - 22) / 30);
}

function LegendEditor({ data }: { data: LegendData }) {
  const d = data.distribution;
  const ed = useLegendEditor(d.id, data);
  const { state, status } = ed;
  const canEdit = data.permissions.includes("legend.edit");
  const [activeId, setActiveId] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<EditorState["containers"] | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [history, setHistory] = useState<{ entityId?: string; label?: string } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<Circuit | null>(null);
  const [confirmRail, setConfirmRail] = useState<string | null>(null);

  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 4 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 150, tolerance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  // aktueller Stand für Aktionen, ohne diese bei jeder Änderung neu zu erzeugen (Zeilen sind memoisiert)
  const stateRef = useRef(state);
  stateRef.current = state;
  const { updateField, flush, addCircuit, duplicateCircuit, deleteCircuit } = ed;
  const actions: RowActions = useMemo(
    () => ({
      update: updateField,
      insertBelow: (cid) => {
        const key = containerOf(stateRef.current, cid) ?? NO_RAIL;
        void addCircuit(key, cid).then(setFocusId);
      },
      duplicate: (cid) => void duplicateCircuit(cid).then((n) => n && setFocusId(n)),
      remove: (c) => (c.bmk || c.description ? setConfirmDelete(c) : void deleteCircuit(c.id)),
      history: (c) => setHistory({ entityId: c.id, label: [c.bmk, c.description].filter(Boolean).join(" ") }),
      blur: (cid) => void flush(cid),
    }),
    [updateField, addCircuit, duplicateCircuit, deleteCircuit, flush],
  );

  const fiOptions = useMemo(() => {
    const set = new Set<string>();
    Object.values(state.circuits).forEach((c) => {
      if ((c.device_type === "RCD" || c.device_type === "RCBO") && c.bmk) set.add(c.bmk.replace(/^-/, ""));
      if (c.rcd_ref) set.add(c.rcd_ref);
    });
    return [...set].sort((a, b) => a.localeCompare(b, "de", { numeric: true }));
  }, [state.circuits]);

  const containerKeys = [...state.rails.map((r) => r.id), ...((state.containers[NO_RAIL]?.length ?? 0) > 0 ? [NO_RAIL] : [])];
  const orderedCircuits = useMemo(
    () => containerKeys.flatMap((k) => (state.containers[k] ?? []).map((id) => state.circuits[id]).filter(Boolean)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [state.containers, state.circuits, state.rails],
  );
  const visibleRows = Object.values(state.circuits).filter((c) => !c.hidden).length;
  let rowIndex = 0;

  // ------------------------------------------------------------ Drag & Drop
  const onDragStart = (e: DragStartEvent) => {
    setActiveId(String(e.active.id));
    setSnapshot(state.containers);
  };
  const onDragOver = ({ active, over }: DragOverEvent) => {
    if (!over) return;
    const from = containerOf(state, String(active.id));
    const to = containerOf(state, String(over.id));
    if (!from || !to || from === to) return;
    ed.moveLocal((s) => {
      const fromItems = s.containers[from].filter((x) => x !== active.id);
      const toItems = [...s.containers[to]];
      const overIdx = toItems.indexOf(String(over.id));
      toItems.splice(overIdx >= 0 ? overIdx : toItems.length, 0, String(active.id));
      return { ...s, containers: { ...s.containers, [from]: fromItems, [to]: toItems } };
    });
  };
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    setActiveId(null);
    const before = snapshot;
    setSnapshot(null);
    if (!over) {
      if (before) ed.moveLocal((s) => ({ ...s, containers: before }));
      return;
    }
    const c = containerOf(state, String(active.id));
    let containers = state.containers;
    if (c) {
      const items = state.containers[c];
      const oldIdx = items.indexOf(String(active.id));
      const newIdx = items.indexOf(String(over.id));
      if (newIdx >= 0 && oldIdx !== newIdx) {
        containers = { ...containers, [c]: arrayMove(items, oldIdx, newIdx) };
        ed.moveLocal((s) => ({ ...s, containers }));
      }
    }
    if (before && JSON.stringify(before) !== JSON.stringify(containers)) void ed.persistOrder();
  };
  const onDragCancel = () => {
    setActiveId(null);
    if (snapshot) ed.moveLocal((s) => ({ ...s, containers: snapshot }));
    setSnapshot(null);
  };

  // Änderungen anderer automatisch übernehmen (alle 30 s, beim Zurückkehren in die App, wenn wieder online) –
  // nicht während Drag & Drop; ungespeicherte eigene Eingaben verhindern den Abgleich ohnehin.
  const dragging = useRef(false);
  dragging.current = activeId !== null;
  const { sync } = ed;
  const qc = useQueryClient();
  useEffect(() => {
    const tick = () => {
      if (document.visibilityState !== "visible" || dragging.current) return;
      // Serverstand auch in den (offline gespeicherten) Cache, damit ein Neuladen nie einen alten Stand zeigt
      void sync().then((fresh) => fresh && qc.setQueryData(["legend", d.id], fresh));
    };
    tick(); // sofort beim Öffnen: zwischengespeicherter Stand wird gleich durch den aktuellen ersetzt
    const t = window.setInterval(tick, REFRESH_MS);
    document.addEventListener("visibilitychange", tick);
    window.addEventListener("online", tick);
    return () => {
      window.clearInterval(t);
      document.removeEventListener("visibilitychange", tick);
      window.removeEventListener("online", tick);
    };
  }, [sync, qc, d.id]);

  const addRow = useCallback(
    (key: string) => void addCircuit(key).then(setFocusId),
    [addCircuit],
  );

  return (
    <div className="legend-page">
      <nav className="breadcrumb">
        <Link to="/">Projekte</Link> <span>›</span> <Link to={`/projekte/${d.project_id}`}>{d.project_name}</Link> <span>›</span>{" "}
        <Link to={`/verteilungen/${d.id}`}>{d.name}</Link> <span>›</span> <span>Legende</span>
      </nav>
      <div className="page-head lg-head">
        <div>
          <h1>Legende {d.name}</h1>
          <p className="muted small">
            {visibleRows} Zeilen in der Legende · {sheetCount(visibleRows)} Blatt (Blatt 1: 22 Zeilen, Folgeblätter: 30)
          </p>
        </div>
        <div className="btn-row">
          <SaveIndicator status={status} canEdit={canEdit} queued={ed.queued} />
          <button className="btn" onClick={() => setHistory({})}>
            Verlauf
          </button>
          <PdfButton href={`/api/distributions/${d.id}/legend.pdf`} flush={ed.flushAll} label="Legende als PDF" shortLabel="PDF" />
          <MailButton endpoint={`/api/distributions/${d.id}/legend/mail`} flush={ed.flushAll} />
          {canEdit && (
            <button className="btn" onClick={() => void ed.addRail()}>
              + Reihe
            </button>
          )}
          <LegendToolsMenu distributionId={d.id} canEdit={canEdit} hasRows={Object.keys(state.circuits).length > 0}
            flush={ed.flushAll} onApplied={ed.reload} />
        </div>
      </div>

      {status.notice && (
        <div className="alert alert-info lg-notice">
          {status.notice}{" "}
          <button className="link-btn" onClick={ed.clearNotice}>
            OK
          </button>
        </div>
      )}
      {status.error && <div className="alert alert-error">{status.error}</div>}

      <HeaderPanel header={state.header} canEdit={canEdit} onChange={ed.updateHeader} location={d.location} room={d.room} />

      <PhasePanel circuits={orderedCircuits} canEdit={canEdit}
        onSet={(id, phase) => ed.updateField(id, "phase", phase, true)} />

      <LegendDatalists fiOptions={fiOptions} />

      {state.rails.length === 0 && (state.containers[NO_RAIL]?.length ?? 0) === 0 && (
        <div className="panel empty-state">
          <p>Diese Legende ist noch leer.</p>
          {canEdit && (
            <button className="btn btn-primary" onClick={() => addRow(NO_RAIL)}>
              Erste Zeile anlegen
            </button>
          )}
          <p className="muted small">Später können Zeilen auch aus einem StriePlan-Projekt importiert werden.</p>
        </div>
      )}

      <DndContext
        sensors={sensors}
        collisionDetection={closestCorners}
        onDragStart={onDragStart}
        onDragOver={onDragOver}
        onDragEnd={onDragEnd}
        onDragCancel={onDragCancel}
        accessibility={{
          screenReaderInstructions: {
            draggable: "Leertaste zum Aufnehmen, Pfeiltasten zum Verschieben, Leertaste zum Ablegen, Escape zum Abbrechen.",
          },
        }}
      >
        {containerKeys.map((key, ri) => {
          const rail = state.rails.find((r) => r.id === key);
          const items = state.containers[key] ?? [];
          const start = rowIndex;
          rowIndex += items.length;
          return (
            <RailSection
              key={key}
              id={key}
              name={rail ? rail.name : "Ohne Reihe"}
              count={items.length}
              canEdit={canEdit && !!rail}
              canAdd={canEdit}
              first={ri === 0}
              last={ri === state.rails.length - 1}
              onRename={(n) => void ed.renameRail(key, n)}
              onMove={(dir) => void ed.moveRail(key, dir)}
              onDelete={() => setConfirmRail(key)}
              onAdd={() => addRow(key)}
            >
              <SortableContext items={items} strategy={verticalListSortingStrategy}>
                {items.map((cid, i) => (
                  <CircuitRow
                    key={cid}
                    circuit={state.circuits[cid]}
                    index={start + i}
                    canEdit={canEdit}
                    options={data.options}
                    actions={actions}
                    autoFocus={focusId === cid}
                  />
                ))}
              </SortableContext>
            </RailSection>
          );
        })}
        <DragOverlay>
          {activeId && state.circuits[activeId] ? (
            <CircuitRow circuit={state.circuits[activeId]} index={0} canEdit={canEdit} options={data.options} actions={actions} overlay />
          ) : null}
        </DragOverlay>
      </DndContext>

      {history && (
        <HistoryModal
          distributionId={d.id}
          entityId={history.entityId}
          label={history.label}
          onClose={() => setHistory(null)}
        />
      )}
      {confirmDelete && (
        <ConfirmModal
          title="Zeile löschen?"
          text={`„${[confirmDelete.bmk, confirmDelete.description].filter(Boolean).join(" ")}“ wird aus der Legende gelöscht. Die Änderung bleibt im Verlauf nachvollziehbar.`}
          onClose={() => setConfirmDelete(null)}
          onConfirm={async () => {
            const c = confirmDelete;
            setConfirmDelete(null);
            await ed.deleteCircuit(c.id);
          }}
        />
      )}
      {confirmRail && (
        <ConfirmModal
          title="Reihe löschen?"
          text={
            (state.containers[confirmRail]?.length ?? 0) > 0
              ? "Die Zeilen dieser Reihe werden an die vorherige Reihe angehängt."
              : "Die leere Reihe wird gelöscht."
          }
          onClose={() => setConfirmRail(null)}
          onConfirm={async () => {
            const r = confirmRail;
            setConfirmRail(null);
            await ed.deleteRail(r);
          }}
        />
      )}
    </div>
  );
}

function SaveIndicator({ status, canEdit, queued }: {
  status: ReturnType<typeof useLegendEditor>["status"];
  canEdit: boolean;
  queued: number;
}) {
  if (!canEdit) return <span className="save-state">Nur Lesen</span>;
  if (queued > 0) {
    return (
      <span className="save-state offline" aria-live="polite" title="Wird übertragen, sobald wieder Verbindung besteht">
        Offline gespeichert · {queued} {queued === 1 ? "Zeile wartet" : "Zeilen warten"}
      </span>
    );
  }
  if (status.busy) return <span className="save-state busy" aria-live="polite">Speichert …</span>;
  if (status.error) return <span className="save-state err" aria-live="polite">Nicht gespeichert</span>;
  return (
    <span className="save-state ok" aria-live="polite">
      {status.savedAt ? "✓ Alle Änderungen gespeichert" : "Änderungen werden automatisch gespeichert"}
    </span>
  );
}

function RailSection({
  id,
  name,
  count,
  canEdit,
  canAdd,
  first,
  last,
  onRename,
  onMove,
  onDelete,
  onAdd,
  children,
}: {
  id: string;
  name: string;
  count: number;
  canEdit: boolean;
  canAdd: boolean;
  first: boolean;
  last: boolean;
  onRename: (name: string) => void;
  onMove: (dir: -1 | 1) => void;
  onDelete: () => void;
  onAdd: () => void;
  children: React.ReactNode;
}) {
  const { setNodeRef, isOver } = useDroppable({ id });
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <section className={`panel lg-rail ${isOver ? "lg-over" : ""}`} data-testid="legend-rail">
      <div className="lg-rail-head">
        {canEdit ? (
          <input
            className="lg-rail-name"
            value={draft ?? name}
            aria-label="Name der Reihe"
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => {
              if (draft !== null && draft.trim() && draft !== name) onRename(draft.trim());
              setDraft(null);
            }}
            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          />
        ) : (
          <h2 className="lg-rail-title">{name}</h2>
        )}
        <span className="muted small">{count} Zeilen</span>
        {canEdit && (
          <div className="btn-row lg-rail-tools">
            <button className="icon-btn" title="Reihe nach oben" aria-label="Reihe nach oben" disabled={first} onClick={() => onMove(-1)}>
              ↑
            </button>
            <button className="icon-btn" title="Reihe nach unten" aria-label="Reihe nach unten" disabled={last} onClick={() => onMove(1)}>
              ↓
            </button>
            <button className="icon-btn danger" title="Reihe löschen" aria-label="Reihe löschen" onClick={onDelete}>
              🗑
            </button>
          </div>
        )}
      </div>
      <div className="lg-table" ref={setNodeRef}>
        <div className="lg-colhead" aria-hidden="true">
          <span />
          <span>FI</span>
          <span>F</span>
          <span>Bezeichnung</span>
          <span>Typ</span>
          <span>Char.</span>
          <span>max. A</span>
          <span>pol.</span>
          <span>Leitung</span>
          <span>Querschnitt</span>
          <span />
        </div>
        {children}
        {count === 0 && <div className="lg-drop-hint muted small">Zeilen hierher ziehen oder neue Zeile anlegen.</div>}
      </div>
      {canAdd && (
        <button className="btn btn-ghost lg-add" onClick={onAdd}>
          + Zeile
        </button>
      )}
    </section>
  );
}

function HeaderPanel({
  header,
  canEdit,
  onChange,
  location,
  room,
}: {
  header: LegendHeader;
  canEdit: boolean;
  onChange: (f: keyof LegendHeader, v: string) => void;
  location: string;
  room: string;
}) {
  const field = (f: keyof LegendHeader, label: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <label className="field">
      <span className="field-label">{label}</span>
      <input value={header[f]} readOnly={!canEdit} onChange={(e) => onChange(f, e.target.value)} {...props} />
    </label>
  );
  return (
    <details className="panel lg-header-panel">
      <summary>
        Legendenkopf{" "}
        <span className="muted small">
          {[header.legend_installer, header.legend_date && new Date(header.legend_date).toLocaleDateString("de-DE"), location, room]
            .filter(Boolean)
            .join(" · ") || "Monteur, Datum, Zähler …"}
        </span>
      </summary>
      <div className="form-grid">
        {field("legend_installer", "Monteur")}
        {field("legend_date", "Datum", { type: "date" })}
        {field("meter_number", "Zähler-Nr.")}
        {field("meter_reading", "Zählerstand", { inputMode: "decimal" })}
      </div>
      <label className="field">
        <span className="field-label">Zusatzbemerkung</span>
        <textarea value={header.notes} readOnly={!canEdit} rows={2} onChange={(e) => onChange("notes", e.target.value)} />
      </label>
      <p className="muted small">Objekt, Auftraggeber, Standort und Raum kommen aus Projekt und Verteilung.</p>
    </details>
  );
}
