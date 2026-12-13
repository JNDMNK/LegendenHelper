import { KeyboardEvent, memo, useEffect, useRef, useState } from "react";
import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { CABLE_TYPES, CHARACTERISTICS, CROSS_SECTIONS, CURRENTS, Circuit, CircuitField, defaultModules, isRcd, PHASES } from "./types";

export interface RowActions {
  update: (id: string, field: CircuitField, value: unknown, immediate?: boolean) => void;
  insertBelow: (id: string) => void;
  duplicate: (id: string) => void;
  remove: (c: Circuit) => void;
  history: (c: Circuit) => void;
  blur: (id: string) => void;
}

/** Enter springt in dasselbe Feld der nächsten Zeile (schnelle Erfassung). */
function onEnterNext(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== "Enter" || e.shiftKey || (e.target as HTMLElement).tagName === "TEXTAREA") return;
  e.preventDefault();
  const col = (e.target as HTMLElement).dataset.col;
  if (!col) return;
  const all = [...document.querySelectorAll<HTMLElement>(`[data-col="${col}"]`)];
  const next = all[all.indexOf(e.target as HTMLElement) + 1];
  if (next) {
    next.focus();
    if (next instanceof HTMLInputElement) next.select();
  }
}

function Cell({ label, className = "", children }: { label: string; className?: string; children: React.ReactNode }) {
  return (
    <label className={`lg-cell ${className}`}>
      <span className="lg-cell-label">{label}</span>
      {children}
    </label>
  );
}

function CircuitRow({
  circuit: c,
  index,
  canEdit,
  options,
  actions,
  autoFocus,
  overlay,
}: {
  circuit: Circuit;
  index: number;
  canEdit: boolean;
  options: { device_types: string[]; poles: string[]; rcd_types: string[] };
  actions: RowActions;
  autoFocus?: boolean;
  overlay?: boolean;
}) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({
    id: c.id,
    disabled: !canEdit || overlay,
  });
  const [open, setOpen] = useState(false);
  const [menu, setMenu] = useState(false);
  const firstInput = useRef<HTMLInputElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (autoFocus) firstInput.current?.focus();
  }, [autoFocus]);

  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => !menuRef.current?.contains(e.target as Node) && setMenu(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menu]);

  const style = overlay ? undefined : { transform: CSS.Transform.toString(transform), transition };
  const set = (field: CircuitField, immediate = false) => (e: { target: { value: string } }) =>
    actions.update(c.id, field, e.target.value, immediate);
  const ro = !canEdit;
  const common = { readOnly: ro, onKeyDown: onEnterNext, onBlur: () => actions.blur(c.id) };

  return (
    <div
      ref={overlay ? undefined : setNodeRef}
      style={style}
      className={`lg-row ${isDragging && !overlay ? "lg-dragging" : ""} ${overlay ? "lg-overlay" : ""} ${c.hidden ? "lg-hidden" : ""}`}
      data-testid="legend-row"
    >
      <div className="lg-main">
        <div className="lg-handle-cell">
          {canEdit ? (
            <button
              type="button"
              className="lg-handle"
              ref={setActivatorNodeRef}
              aria-label={`Zeile ${index + 1} verschieben`}
              title="Ziehen zum Verschieben"
              {...attributes}
              {...listeners}
            >
              ⠿
            </button>
          ) : (
            <span className="lg-index">{index + 1}</span>
          )}
        </div>
        <Cell label="FI" className="c-fi">
          <input value={c.rcd_ref} onChange={set("rcd_ref")} data-col="rcd_ref" list="lg-fi-list" {...common} />
        </Cell>
        <Cell label="F" className="c-bmk">
          <input ref={firstInput} value={c.bmk} onChange={set("bmk")} data-col="bmk" {...common} />
        </Cell>
        <Cell label="Bezeichnung" className="c-desc">
          <input value={c.description} onChange={set("description")} data-col="description" {...common} />
        </Cell>
        <Cell label="Typ" className="c-type">
          <select value={c.device_type} onChange={set("device_type", true)} disabled={ro} data-col="device_type" onKeyDown={onEnterNext}>
            {options.device_types.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </Cell>
        <Cell label="Char." className="c-char">
          <input value={c.characteristic} onChange={set("characteristic")} data-col="characteristic" list="lg-char-list" {...common} />
        </Cell>
        <Cell label="max. A" className="c-in">
          <input value={c.rated_current} onChange={set("rated_current")} data-col="rated_current" list="lg-in-list" inputMode="decimal" {...common} />
        </Cell>
        <Cell label="pol." className="c-poles">
          <select value={c.poles} onChange={set("poles", true)} disabled={ro} data-col="poles" onKeyDown={onEnterNext}>
            {options.poles.map((p) => (
              <option key={p} value={p}>
                {p || "–"}
              </option>
            ))}
          </select>
        </Cell>
        <Cell label="Leitung" className={`c-cable ${c.cable_suggested ? "lg-suggested" : ""}`}>
          <input
            value={c.cable_type}
            title={c.cable_suggested ? "Leitung nur vorgeschlagen (Vorbelegung)" : undefined}
            onChange={(e) => {
              actions.update(c.id, "cable_type", e.target.value);
              if (c.cable_suggested) actions.update(c.id, "cable_suggested", false);
            }}
            data-col="cable_type"
            list="lg-cable-list"
            {...common}
          />
        </Cell>
        <Cell label="Querschnitt" className="c-cs">
          <input value={c.cable_cross_section} onChange={set("cable_cross_section")} data-col="cable_cross_section"
            list="lg-cs-list" {...common} />
        </Cell>
        <div className="lg-actions">
          <button
            type="button"
            className={`icon-btn lg-expand ${open ? "open" : ""}`}
            aria-expanded={open}
            aria-label="Details"
            title="Details"
            onClick={() => setOpen((o) => !o)}
          >
            ▾
          </button>
          <div className="lg-menu-wrap" ref={menuRef}>
            <button type="button" className="icon-btn" aria-label="Weitere Aktionen" title="Weitere Aktionen" onClick={() => setMenu((m) => !m)}>
              ⋯
            </button>
            {menu && (
              <div className="lg-menu" role="menu">
                {canEdit && (
                  <>
                    <button role="menuitem" onClick={() => (setMenu(false), actions.insertBelow(c.id))}>Zeile darunter einfügen</button>
                    <button role="menuitem" onClick={() => (setMenu(false), actions.duplicate(c.id))}>Duplizieren</button>
                    <button role="menuitem" onClick={() => (setMenu(false), actions.update(c.id, "hidden", !c.hidden, true))}>
                      {c.hidden ? "In Legende anzeigen" : "In Legende ausblenden"}
                    </button>
                  </>
                )}
                <button role="menuitem" onClick={() => (setMenu(false), actions.history(c))}>Verlauf der Zeile</button>
                {canEdit && (
                  <button role="menuitem" className="danger" onClick={() => (setMenu(false), actions.remove(c))}>Löschen</button>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
      {isRcd(c) && (
        <div className="lg-rcd" data-testid="legend-rcd">
          <label>
            <span>IΔn</span>
            <input value={c.rcd_residual_ma} onChange={set("rcd_residual_ma")} inputMode="decimal" list="lg-idn-list"
              data-col="rcd_residual_ma" aria-label="Bemessungsdifferenzstrom IΔn in mA" {...common} />
            <span className="muted">mA</span>
          </label>
          <label>
            <span>Typ</span>
            <select value={c.rcd_type} onChange={set("rcd_type", true)} disabled={ro} data-col="rcd_type"
              aria-label="RCD-Typ">
              {options.rcd_types.map((t) => (
                <option key={t} value={t}>
                  {t || "–"}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {c.hidden && <div className="lg-badge">nicht in der Legende</div>}
      {open && (
        <div className="lg-details">
          <label className="lg-check">
            <input
              type="checkbox"
              checked={c.cable_suggested}
              disabled={ro}
              onChange={(e) => actions.update(c.id, "cable_suggested", e.target.checked, true)}
            />
            Leitung nur vorgeschlagen
          </label>
          {c.device_type !== "RCD" && (
            <>
              <Cell label="Absicherung Protokoll (A)">
                <input value={c.protocol_rated_current} onChange={set("protocol_rated_current")} inputMode="decimal"
                  placeholder={c.rated_current || "wie Legende"} title="Abweichender Nennstrom fürs Messprotokoll, z. B. die Vorsicherung vor dem Hauptschalter"
                  {...common} />
              </Cell>
              <Cell label="Art Protokoll">
                <input value={c.protocol_characteristic} onChange={set("protocol_characteristic")} list="lg-prot-char-list"
                  placeholder={c.protocol_rated_current ? "gG" : ""} {...common} />
              </Cell>
            </>
          )}
          <Cell label="Raum">
            <input value={c.room} onChange={set("room")} {...common} />
          </Cell>
          <Cell label="Phase">
            <select value={c.phase} onChange={set("phase", true)} disabled={ro} data-col="phase">
              {PHASES.map((p) => (
                <option key={p} value={p}>
                  {p === "L1-L3" ? "L1–L3 (Drehstrom)" : p || "–"}
                </option>
              ))}
            </select>
          </Cell>
          <Cell label="Breite (TE)">
            <input value={c.modules} onChange={set("modules")} inputMode="decimal" placeholder={String(defaultModules(c.poles))}
              title="Breite auf der Hutschiene in Teilungseinheiten (für Beschriftungsstreifen). Leer = aus der Polzahl."
              {...common} />
          </Cell>
          <Cell label="Notiz" className="lg-wide">
            <textarea value={c.notes} onChange={set("notes")} rows={2} readOnly={ro} onBlur={() => actions.blur(c.id)} />
          </Cell>
          <label className="lg-check">
            <input type="checkbox" checked={c.hidden} disabled={ro} onChange={(e) => actions.update(c.id, "hidden", e.target.checked, true)} />
            In Legende ausblenden
          </label>
          {c.source_key && <p className="muted small lg-wide">Aus Import: {c.source_key}</p>}
        </div>
      )}
    </div>
  );
}

export default memo(CircuitRow);

export function LegendDatalists({ fiOptions }: { fiOptions: string[] }) {
  return (
    <>
      <datalist id="lg-fi-list">{fiOptions.map((f) => <option key={f} value={f} />)}</datalist>
      <datalist id="lg-char-list">{CHARACTERISTICS.map((f) => <option key={f} value={f} />)}</datalist>
      <datalist id="lg-in-list">{CURRENTS.map((f) => <option key={f} value={f} />)}</datalist>
      <datalist id="lg-cs-list">{CROSS_SECTIONS.map((f) => <option key={f} value={f} />)}</datalist>
      <datalist id="lg-cable-list">{CABLE_TYPES.map((f) => <option key={f} value={f} />)}</datalist>
      <datalist id="lg-prot-char-list">{["gG", "NH", "D02", "D0", "B", "C", "D"].map((f) => <option key={f} value={f} />)}</datalist>
      <datalist id="lg-idn-list">{["10", "30", "100", "300", "500"].map((f) => <option key={f} value={f} />)}</datalist>
    </>
  );
}
