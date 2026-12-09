/**
 * Offline-Warteschlange („Outbox“) für Messwerte und Kopfdaten von Prüfprotokollen sowie Feldänderungen
 * der Legende (Zeilen und Legendenkopf).
 *
 * Schlägt das Speichern mangels Verbindung fehl, landen die Änderungen hier (localStorage, je Nutzer)
 * und werden nachgesendet, sobald der Server wieder erreichbar ist. Änderungen am selben Stromkreis
 * werden zusammengefasst; die Reihenfolge bleibt erhalten. Der Server prüft beim Nachsenden je Feld,
 * ob jemand anderes zwischenzeitlich einen anderen Wert eingetragen hat (409) – dann gewinnt der
 * Serverstand und der Konflikt wird angezeigt.
 */
import { api, ApiError, errorMessage } from "../api";
import type { Header } from "../protocol/types";

interface Base {
  id: string;
  rev: number;
  ts: number;
}
export interface MeasurementEntry extends Base {
  kind: "m";
  insp: string;
  circuit: string;
  label: string;
  values: Record<string, string>;
  base: number | null;
}
export interface HeaderEntry extends Base {
  kind: "h";
  insp: string;
  header: Header;
}
/** Legende: Feldänderungen einer Zeile (insp = Verteilungs-ID). */
export interface LegendCircuitEntry extends Base {
  kind: "lc";
  insp: string;
  circuit: string;
  label: string;
  values: Record<string, unknown>;
  base: number | null;
}
/** Legende: Kopfdaten (insp = Verteilungs-ID). */
export interface LegendHeaderEntry extends Base {
  kind: "lh";
  insp: string;
  values: Record<string, string>;
}
export type Entry = MeasurementEntry | HeaderEntry | LegendCircuitEntry | LegendHeaderEntry;

export interface Problem {
  insp: string;
  label: string;
  message: string;
  ts: number;
}

interface Store {
  entries: Entry[];
  problems: Problem[];
}

let userKey = "";
const listeners = new Set<() => void>();
let flushing: Promise<FlushResult> | null = null;
let snapshot: Store = { entries: [], problems: [] };

const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
const storageKey = () => `lh-outbox-v1:${userKey}`;

function load(): Store {
  if (!userKey) return { entries: [], problems: [] };
  try {
    const s = JSON.parse(localStorage.getItem(storageKey()) ?? "null");
    if (s && Array.isArray(s.entries)) return { entries: s.entries, problems: Array.isArray(s.problems) ? s.problems : [] };
  } catch {
    /* beschädigt -> leer */
  }
  return { entries: [], problems: [] };
}

function save(s: Store) {
  snapshot = s;
  if (userKey) {
    try {
      localStorage.setItem(storageKey(), JSON.stringify(s));
    } catch {
      /* Speicher voll: bleibt zumindest im Arbeitsspeicher */
    }
  }
  listeners.forEach((l) => l());
}

/** Nutzer setzen (beim Anmelden/Abmelden); jede Person hat ihre eigene Warteschlange. */
export function setOutboxUser(id: string | null) {
  if ((id ?? "") === userKey) return;
  userKey = id ?? "";
  snapshot = load();
  listeners.forEach((l) => l());
}

export function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export const getOutbox = () => snapshot;

/** Verbindungsfehler (kein Netz, Server/Proxy nicht erreichbar) – im Gegensatz zu fachlichen Fehlern. */
export function isOfflineError(e: unknown) {
  if (e instanceof ApiError) return e.status === 0 || e.status === 502 || e.status === 503 || e.status === 504;
  return e instanceof TypeError;
}

export function hasPending(insp: string) {
  return snapshot.entries.some((e) => (e.kind === "m" || e.kind === "h") && e.insp === insp);
}

// ---------------------------------------------------------------- Legende
/** Zuletzt beim Nachsenden vergebene Zeilenversionen (für direkte Speicherungen danach). */
const legendVersions: Record<string, number> = {};
export const latestLegendVersion = (circuit: string): number | undefined => legendVersions[circuit];

export function legendPendingCount(distribution: string) {
  return snapshot.entries.filter((e) => (e.kind === "lc" || e.kind === "lh") && e.insp === distribution).length;
}

/** Wartende Legendenänderungen einer Verteilung: je Zeile die Felder, dazu Kopfdaten. */
export function pendingLegend(distribution: string) {
  const circuits: Record<string, Record<string, unknown>> = {};
  let header: Record<string, string> = {};
  for (const e of snapshot.entries) {
    if (e.insp !== distribution) continue;
    if (e.kind === "lc") circuits[e.circuit] = { ...circuits[e.circuit], ...e.values };
    else if (e.kind === "lh") header = { ...header, ...e.values };
  }
  return { circuits, header };
}

export function enqueueLegendCircuit(distribution: string, circuit: string, label: string,
  values: Record<string, unknown>, base: number | null) {
  const s = load();
  const same = [...s.entries].reverse().find((e) => e.kind === "lc" && e.insp === distribution && e.circuit === circuit) as
    LegendCircuitEntry | undefined;
  if (same) {
    same.values = { ...same.values, ...values };
    same.label = label || same.label;
    same.rev += 1;
    same.ts = Date.now();
  } else {
    s.entries.push({ kind: "lc", id: newId(), rev: 0, insp: distribution, circuit, label, values, base, ts: Date.now() });
  }
  save(s);
}

export function enqueueLegendHeader(distribution: string, values: Record<string, string>) {
  const s = load();
  const same = s.entries.find((e) => e.kind === "lh" && e.insp === distribution) as LegendHeaderEntry | undefined;
  if (same) {
    same.values = { ...same.values, ...values };
    same.rev += 1;
    same.ts = Date.now();
  } else {
    s.entries.push({ kind: "lh", id: newId(), rev: 0, insp: distribution, values, ts: Date.now() });
  }
  save(s);
}

export function pendingValues(insp: string): Record<string, Record<string, string>> {
  const out: Record<string, Record<string, string>> = {};
  for (const e of snapshot.entries) if (e.kind === "m" && e.insp === insp) out[e.circuit] = { ...out[e.circuit], ...e.values };
  return out;
}

export function pendingHeader(insp: string): Header {
  let h: Header = {};
  for (const e of snapshot.entries) if (e.kind === "h" && e.insp === insp) h = mergeHeader(h, e.header);
  return h;
}

export function mergeHeader(base: Header, patch: Header): Header {
  const out: Header = { ...base, ...patch };
  if (base.checks || patch.checks) {
    const checks = { ...(base.checks ?? {}) };
    for (const [sec, items] of Object.entries(patch.checks ?? {})) checks[sec] = { ...(checks[sec] ?? {}), ...items };
    out.checks = checks;
  }
  return out;
}

export function enqueueMeasurement(insp: string, circuit: string, label: string, values: Record<string, string>,
  base: number | null) {
  const s = load();
  // mit dem letzten offenen Eintrag desselben Stromkreises zusammenfassen
  const same = [...s.entries].reverse().find((e) => e.kind === "m" && e.insp === insp && e.circuit === circuit) as
    MeasurementEntry | undefined;
  if (same) {
    same.values = { ...same.values, ...values };
    same.rev += 1;
    same.ts = Date.now();
  } else {
    s.entries.push({ kind: "m", id: newId(), rev: 0, insp, circuit, label, values, base, ts: Date.now() });
  }
  save(s);
}

export function enqueueHeader(insp: string, header: Header) {
  const s = load();
  const last = s.entries[s.entries.length - 1];
  if (last && last.kind === "h" && last.insp === insp) {
    last.header = mergeHeader(last.header, header);
    last.rev += 1;
    last.ts = Date.now();
  } else {
    s.entries.push({ kind: "h", id: newId(), rev: 0, insp, header, ts: Date.now() });
  }
  save(s);
}

export function dismissProblems() {
  save({ ...load(), problems: [] });
}

/** Alles verwerfen (z. B. beim Abmelden auf Wunsch). */
export function clearOutbox() {
  save({ entries: [], problems: [] });
}

export interface FlushResult {
  sent: number;
  offline: boolean;
  touched: string[]; // betroffene Protokolle (neu laden)
  legends: string[]; // betroffene Verteilungen (Legende neu laden)
}

async function send(e: Entry): Promise<number | null> {
  if (e.kind === "m") {
    const r = await api<{ version: number }>(`/api/inspections/${e.insp}/measurements/${e.circuit}`, {
      method: "PUT",
      body: { values: e.values, base_version: e.base },
    });
    return r?.version ?? null;
  }
  if (e.kind === "lc") {
    const base = Math.max(e.base ?? 0, legendVersions[e.circuit] ?? 0) || null;
    const r = await api<{ version: number }>(`/api/circuits/${e.circuit}`, {
      method: "PATCH",
      body: { ...e.values, base_version: base },
    });
    if (r?.version) legendVersions[e.circuit] = r.version;
    return r?.version ?? null;
  }
  if (e.kind === "lh") {
    await api(`/api/distributions/${e.insp}/legend-header`, { method: "PATCH", body: e.values });
    return null;
  }
  await api(`/api/inspections/${e.insp}`, { method: "PATCH", body: { header: e.header } });
  return null;
}

/** Warteschlange der Reihe nach abarbeiten; bricht beim ersten Verbindungsfehler ab. */
export function flushOutbox(): Promise<FlushResult> {
  if (flushing) return flushing;
  flushing = (async () => {
    const res: FlushResult = { sent: 0, offline: false, touched: [], legends: [] };
    for (;;) {
      const first = load().entries[0];
      if (!first) break;
      const e: Entry = JSON.parse(JSON.stringify(first));
      const problems: Problem[] = [];
      let version: number | null = null;
      try {
        version = await send(e);
        res.sent += 1;
      } catch (err) {
        if (isOfflineError(err)) {
          res.offline = true;
          break;
        }
        if (err instanceof ApiError && err.status === 401) {
          res.offline = true; // abgemeldet: aufheben, bis die Person sich wieder anmeldet
          break;
        }
        const label = e.kind === "m" ? e.label || "Messwerte" : e.kind === "lc" ? `Legende ${e.label || "Zeile"}`
          : e.kind === "lh" ? "Legendenkopf" : "Kopfdaten";
        const message = err instanceof ApiError && err.status === 409
          ? "wurde zwischenzeitlich von jemand anderem geändert – der Wert auf dem Server wurde beibehalten."
          : errorMessage(err);
        problems.push({ insp: e.insp, label, message, ts: Date.now() });
      }
      // Eintrag entfernen (Erfolg oder nicht behebbarer Fehler). Kam während des Sendens Neues hinzu,
      // bleiben bei Messwerten nur die geänderten Felder stehen; Kopfdaten werden einfach erneut gesendet.
      const cur = load();
      const idx = cur.entries.findIndex((x) => x.id === e.id);
      if (idx >= 0) {
        const x = cur.entries[idx];
        if (x.rev === e.rev) cur.entries.splice(idx, 1);
        else if ((x.kind === "m" && e.kind === "m") || (x.kind === "lc" && e.kind === "lc")) {
          for (const [k, v] of Object.entries(e.values)) if (x.values[k] === v) delete x.values[k];
          if (!Object.keys(x.values).length) cur.entries.splice(idx, 1);
        }
      }
      // weitere Einträge desselben Stromkreises bauen auf dem eben gespeicherten Stand auf
      if (version !== null && (e.kind === "m" || e.kind === "lc")) {
        for (const x of cur.entries) {
          if ((x.kind === "m" || x.kind === "lc") && x.kind === e.kind && x.insp === e.insp && x.circuit === e.circuit) {
            x.base = version;
          }
        }
      }
      cur.problems.push(...problems);
      save(cur);
      const list = e.kind === "lc" || e.kind === "lh" ? res.legends : res.touched;
      if (!list.includes(e.insp)) list.push(e.insp);
    }
    return res;
  })().finally(() => {
    flushing = null;
  });
  return flushing;
}
