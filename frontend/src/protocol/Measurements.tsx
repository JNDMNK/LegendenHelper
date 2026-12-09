import { KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import type { InspectionCtl } from "./useInspection";
import { colsForNet, EvalResult, GROUP_LABELS, MeasureCol, ProtoRow, protectionLabel, relevantCols } from "./types";

function cls(ev?: EvalResult) {
  return ev ? `m-${ev.status}` : "";
}

function tip(ev?: EvalResult, derived?: string) {
  return [ev?.limit && `Grenzwert ${ev.limit}`, ev?.msg, derived && `berechnet: ${derived}`].filter(Boolean).join(" · ");
}

/** Fokus per Enter/Pfeil zum nächsten Feld derselben Art (Tabelle) bzw. zum nächsten Feld (Schnelleingabe). */
function moveFocus(e: KeyboardEvent<HTMLElement>, selector: string, dir: 1 | -1) {
  const all = Array.from(document.querySelectorAll<HTMLElement>(selector));
  const i = all.indexOf(e.currentTarget);
  const next = all[i + dir];
  if (next) {
    e.preventDefault();
    next.focus();
    if (next instanceof HTMLInputElement) next.select();
  }
}

function ToggleIO({ value, onChange, disabled, options = ["io", "nio"], labels }: {
  value: string; onChange: (v: string) => void; disabled?: boolean; options?: string[]; labels?: Record<string, string>;
}) {
  return (
    <span className="io-toggle" role="group">
      {options.map((o) => (
        <button
          key={o}
          type="button"
          disabled={disabled}
          className={`io-btn io-${o} ${value === o ? "on" : ""}`}
          aria-pressed={value === o}
          onClick={() => onChange(value === o ? "" : o)}
        >
          {labels?.[o] ?? { io: "i. O.", nio: "n. i. O.", rechts: "R", links: "L", ja: "✓" }[o] ?? o}
        </button>
      ))}
    </span>
  );
}
export { ToggleIO };

function rowStatus(r: ProtoRow) {
  return r.evaluation._row?.status ?? "empty";
}

// ---------------------------------------------------------------- Tabelle (PC/Tablet)
/** Netzform aus den Kopfdaten des Protokolls, sonst aus der Verteilung */
export function netzformOf(ctl: InspectionCtl): string {
  return String(ctl.header.netzform || ctl.data?.distribution.net_form || "");
}

function groupsOf(cols: MeasureCol[]) {
  const out: { group: string; span: number }[] = [];
  for (const c of cols) {
    const last = out[out.length - 1];
    if (last && last.group === c.group) last.span += 1;
    else out.push({ group: c.group, span: 1 });
  }
  return out;
}

export function MeasureTable({ ctl, readOnly }: { ctl: InspectionCtl; readOnly: boolean }) {
  const rows = ctl.data!.rows;
  const cols = colsForNet(netzformOf(ctl), rows);
  return (
    <div className="table-wrap mt-wrap">
      <table className="table mt">
        <thead>
          <tr className="mt-groups">
            <th colSpan={3} />
            {groupsOf(cols).map((g) => (
              <th key={g.group} colSpan={g.group === "RCD" ? g.span + 1 : g.span}>{GROUP_LABELS[g.group] ?? g.group}</th>
            ))}
            <th colSpan={3} />
          </tr>
          <tr>
            <th className="mt-sticky">BMK</th>
            <th className="mt-desc">Bezeichnung</th>
            <th>Schutz</th>
            {cols.map((c) => (
              <th key={c.key} className="mt-num">
                {c.short}
                <span className="mt-unit">{c.unit}</span>
              </th>
            ))}
            <th>Test</th>
            <th>Drehfeld</th>
            <th>Bewertung</th>
            <th>Bemerkung</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const cid = r.circuit.id ?? "";
            const rel = new Set(relevantCols(r.circuit).map((c) => c.key));
            const dis = readOnly || !r.circuit.id;
            return (
              <tr key={cid || r.circuit.description} className={`mt-row mt-${rowStatus(r)}`}>
                <td className="mt-sticky">
                  <strong>{r.circuit.bmk || "—"}</strong>
                  {r.circuit.orphan && <span className="tag">entfernt</span>}
                </td>
                <td className="mt-desc" title={r.circuit.description}>
                  {r.circuit.description}
                  {r.circuit.rcd_ref && <span className="muted small"> · {r.circuit.rcd_ref}</span>}
                </td>
                <td className="nowrap">{protectionLabel(r.circuit)}</td>
                {cols.map((c) => {
                  const ev = r.evaluation[c.key];
                  const derived = r.derived[c.key];
                  return (
                    <td key={c.key} className={`mt-num ${rel.has(c.key) ? "" : "mt-na"}`}>
                      <input
                        className={`mt-in ${cls(ev)}`}
                        data-col={c.key}
                        inputMode="decimal"
                        disabled={dis}
                        aria-label={`${c.short} ${r.circuit.bmk}`}
                        placeholder={derived ?? (c.key === "rcd_in" ? r.circuit.rcd_residual_ma : "")}
                        title={tip(ev, derived)}
                        value={ctl.valueOf(r, c.key)}
                        onChange={(e) => ctl.setValue(cid, c.key, e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === "ArrowDown") moveFocus(e, `input[data-col="${c.key}"]`, 1);
                          if (e.key === "ArrowUp") moveFocus(e, `input[data-col="${c.key}"]`, -1);
                        }}
                      />
                    </td>
                  );
                })}
                <td>
                  {(r.circuit.is_rcd || r.circuit.rcd_protected) && (
                    <ToggleIO value={ctl.valueOf(r, "rcd_test")} disabled={dis}
                      onChange={(v) => ctl.setValue(cid, "rcd_test", v, true)} />
                  )}
                </td>
                <td>
                  {["3", "3+N", "4"].includes(r.circuit.poles ?? "") && (
                    <ToggleIO value={ctl.valueOf(r, "rotary")} disabled={dis} options={["rechts", "links"]}
                      onChange={(v) => ctl.setValue(cid, "rotary", v, true)} />
                  )}
                </td>
                <td>
                  <ToggleIO value={ctl.valueOf(r, "result")} disabled={dis}
                    onChange={(v) => ctl.setValue(cid, "result", v, true)} />
                </td>
                <td>
                  <input className="mt-in mt-remark" disabled={dis} aria-label={`Bemerkung ${r.circuit.bmk}`}
                    value={ctl.valueOf(r, "remark")} onChange={(e) => ctl.setValue(cid, "remark", e.target.value)} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------- Schnelleingabe (Handy)
export function QuickEntry({ ctl, readOnly }: { ctl: InspectionCtl; readOnly: boolean }) {
  const rows = ctl.data!.rows.filter((r) => r.circuit.id);
  const [idx, setIdx] = useState(() => Math.max(0, rows.findIndex((r) => rowStatus(r) === "empty")));
  const r = rows[Math.min(idx, rows.length - 1)];
  const first = useRef<HTMLInputElement>(null);
  const net = netzformOf(ctl);
  const cols = useMemo(() => {
    if (!r) return [];
    const allowed = new Set(colsForNet(net, ctl.data!.rows).map((c) => c.key));
    return relevantCols(r.circuit).filter((c) => allowed.has(c.key));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [r, net]);

  useEffect(() => {
    first.current?.focus({ preventScroll: true });
  }, [idx]);

  if (!r) return <div className="empty">Diese Verteilung hat noch keine Stromkreise in der Legende.</div>;
  const cid = r.circuit.id!;
  const go = (d: number) => {
    void ctl.flushAll();
    setIdx((i) => Math.min(rows.length - 1, Math.max(0, i + d)));
  };
  const showRcdTest = r.circuit.is_rcd || r.circuit.rcd_protected;
  const threePhase = ["3", "3+N", "4"].includes(r.circuit.poles ?? "");

  return (
    <div className="qe">
      <div className="qe-chips" role="tablist" aria-label="Stromkreise">
        {rows.map((x, i) => (
          <button key={x.circuit.id} role="tab" aria-selected={i === idx}
            className={`qe-chip mt-${rowStatus(x)} ${i === idx ? "on" : ""}`} onClick={() => go(i - idx)}>
            {x.circuit.bmk || i + 1}
          </button>
        ))}
      </div>
      <section className="panel qe-card">
        <div className="qe-head">
          <div>
            <div className="qe-bmk">{r.circuit.bmk || "—"}</div>
            <div className="muted">{r.circuit.description}</div>
          </div>
          <div className="qe-prot">
            <span className="tag tag-lg">{protectionLabel(r.circuit) || r.circuit.device_type}</span>
            {r.circuit.rcd_ref && <span className="muted small">über {r.circuit.rcd_ref}</span>}
          </div>
        </div>
        <div className="qe-grid">
          {cols.map((c, i) => {
            const ev = r.evaluation[c.key];
            const derived = r.derived[c.key];
            return (
              <label key={c.key} className="qe-field">
                <span className="qe-label">
                  {c.net ? `${c.group} (${c.net})` : c.group} {c.short} <span className="muted">({c.unit})</span>
                </span>
                <input
                  ref={i === 0 ? first : undefined}
                  className={`qe-in ${cls(ev)}`}
                  data-qe
                  inputMode="decimal"
                  enterKeyHint={i === cols.length - 1 ? "done" : "next"}
                  disabled={readOnly}
                  placeholder={derived ?? (c.key === "rcd_in" ? r.circuit.rcd_residual_ma : "")}
                  value={ctl.valueOf(r, c.key)}
                  onChange={(e) => ctl.setValue(cid, c.key, e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && moveFocus(e, "input[data-qe]", 1)}
                />
                <span className={`qe-hint ${ev?.status === "fail" ? "err-text" : ""}`}>
                  {ev?.limit || (derived ? `berechnet ${derived}` : "")}
                  {ev?.msg && ` ${ev.msg}`}
                </span>
              </label>
            );
          })}
        </div>
        <div className="qe-toggles">
          {showRcdTest && (
            <div className="qe-toggle"><span>RCD-Auslösung</span>
              <ToggleIO value={ctl.valueOf(r, "rcd_test")} disabled={readOnly} onChange={(v) => ctl.setValue(cid, "rcd_test", v, true)} />
            </div>
          )}
          {threePhase && (
            <div className="qe-toggle"><span>Drehfeld</span>
              <ToggleIO value={ctl.valueOf(r, "rotary")} disabled={readOnly} options={["rechts", "links"]}
                labels={{ rechts: "rechts", links: "links" }} onChange={(v) => ctl.setValue(cid, "rotary", v, true)} />
            </div>
          )}
          <div className="qe-toggle"><span>Bewertung</span>
            <ToggleIO value={ctl.valueOf(r, "result")} disabled={readOnly} onChange={(v) => ctl.setValue(cid, "result", v, true)} />
          </div>
        </div>
        <label className="field">
          <span className="field-label">Bemerkung</span>
          <input disabled={readOnly} value={ctl.valueOf(r, "remark")} onChange={(e) => ctl.setValue(cid, "remark", e.target.value)} />
        </label>
        {rowStatus(r) === "fail" && (
          <div className="alert alert-error small">Grenzwert nicht eingehalten – bitte prüfen und bewerten.</div>
        )}
      </section>
      <div className="qe-nav">
        <button className="btn" disabled={idx === 0} onClick={() => go(-1)}>‹ Zurück</button>
        <span className="muted">{idx + 1} / {rows.length}</span>
        <button className="btn btn-primary" disabled={idx >= rows.length - 1} onClick={() => go(1)}>Weiter ›</button>
      </div>
    </div>
  );
}
