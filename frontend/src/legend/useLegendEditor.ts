// Zustand des Legenden-Editors inkl. Autosave.
//
// Änderungen werden sofort lokal angezeigt und je Zeile gebündelt (Debounce) gespeichert. Pro Zeile ist
// immer nur ein Request unterwegs; Eingaben währenddessen werden danach nachgereicht. Konflikte (jemand
// anderes hat die Zeile zwischenzeitlich geändert) werden erkannt und mit dem Serverstand aufgelöst.
//
// Offline: Feldänderungen (Zeilen und Kopf) wandern in die Offline-Warteschlange (offline/outbox.ts) und werden
// nachgesendet, sobald wieder Verbindung besteht. Neue Zeilen, Löschen, Sortieren und Reihen brauchen Netz.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api, ApiError, errorMessage } from "../api";
import {
  enqueueLegendCircuit, enqueueLegendHeader, flushOutbox, isOfflineError, latestLegendVersion,
  legendPendingCount, pendingLegend, subscribe as subscribeOutbox,
} from "../offline/outbox";
import { Circuit, CircuitField, LegendData, LegendHeader, Rail, newId, nextBmk } from "./types";

export const NO_RAIL = "__ohne_reihe";
const DEBOUNCE_MS = 600;

export interface EditorState {
  rails: Rail[];
  containers: Record<string, string[]>; // Reihe -> Zeilen-IDs in Reihenfolge
  circuits: Record<string, Circuit>;
  header: LegendHeader;
}

export type SaveStatus = { busy: boolean; error: string | null; notice: string | null; savedAt: Date | null };

export function buildState(data: LegendData): EditorState {
  const containers: Record<string, string[]> = {};
  for (const r of data.rails) containers[r.id] = [];
  const circuits: Record<string, Circuit> = {};
  for (const c of data.circuits) {
    circuits[c.id] = c;
    const key = c.rail_id && containers[c.rail_id] ? c.rail_id : NO_RAIL;
    (containers[key] ??= []).push(c.id);
  }
  return { rails: [...data.rails].sort((a, b) => a.position - b.position), containers, circuits, header: data.header };
}

export function containerOf(state: EditorState, id: string): string | undefined {
  if (id in state.containers) return id;
  return Object.keys(state.containers).find((k) => state.containers[k].includes(id));
}

/** Stand vom Server plus offline gespeicherte, noch nicht übertragene Änderungen. */
function withPending(distributionId: string, data: LegendData): EditorState {
  const s = buildState(data);
  const p = pendingLegend(distributionId);
  const circuits = { ...s.circuits };
  for (const [id, v] of Object.entries(p.circuits)) if (circuits[id]) circuits[id] = { ...circuits[id], ...v } as Circuit;
  return { ...s, circuits, header: { ...s.header, ...p.header } };
}

export function useLegendEditor(distributionId: string, initial: LegendData) {
  const [state, setStateRaw] = useState<EditorState>(() => withPending(distributionId, initial));
  const stateRef = useRef(state);
  const setState = useCallback((fn: (s: EditorState) => EditorState) => {
    setStateRaw((prev) => {
      const next = fn(prev);
      stateRef.current = next;
      return next;
    });
  }, []);

  const [status, setStatus] = useState<SaveStatus>({ busy: false, error: null, notice: null, savedAt: null });
  const pending = useRef<Record<string, Partial<Record<CircuitField, unknown>>>>({});
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const inflight = useRef<Record<string, Promise<void> | undefined>>({});
  const creating = useRef<Record<string, Promise<unknown> | undefined>>({});
  const versions = useRef<Record<string, number>>(Object.fromEntries(initial.circuits.map((c) => [c.id, c.version])));
  const ops = useRef(0);
  const headerPending = useRef<Partial<LegendHeader>>({});
  const headerTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const refreshBusy = useCallback(() => {
    const busy =
      ops.current > 0 ||
      Object.keys(pending.current).length > 0 ||
      Object.keys(headerPending.current).length > 0 ||
      Object.keys(inflight.current).length > 0;
    setStatus((s) => ({ ...s, busy, savedAt: busy ? s.savedAt : s.error ? s.savedAt : new Date() }));
  }, []);

  /** Führt einen Server-Aufruf aus und pflegt die Statusanzeige. */
  const run = useCallback(
    async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
      ops.current++;
      setStatus((s) => ({ ...s, busy: true }));
      try {
        const r = await fn();
        setStatus((s) => ({ ...s, error: null }));
        return r;
      } catch (e) {
        setStatus((s) => ({ ...s, error: errorMessage(e) }));
        return undefined;
      } finally {
        ops.current--;
        refreshBusy();
      }
    },
    [refreshBusy],
  );

  // ------------------------------------------------------------ Neu laden
  const reload = useCallback(async () => {
    const data = await api<LegendData>(`/api/distributions/${distributionId}/legend`);
    versions.current = Object.fromEntries(data.circuits.map((c) => [c.id, c.version]));
    pending.current = {};
    setState(() => withPending(distributionId, data));
  }, [distributionId, setState]);

  /** Nichts ungespeichert, nichts unterwegs? */
  const isIdle = useCallback(
    () =>
      ops.current === 0 &&
      !Object.keys(pending.current).length &&
      !Object.keys(headerPending.current).length &&
      !Object.keys(inflight.current).length &&
      !Object.keys(creating.current).length &&
      !Object.keys(timers.current).length &&
      !headerTimer.current,
    [],
  );

  /**
   * Abgleich mit dem Server (Änderungen anderer übernehmen). Wird nur angewendet, wenn lokal gerade nichts
   * ungespeichert ist – vorher und nach dem Laden geprüft, damit keine Eingabe überschrieben wird.
   * Liefert den geladenen Serverstand (oder null, wenn nicht abgeglichen wurde).
   */
  const sync = useCallback(async (): Promise<LegendData | null> => {
    if (!isIdle()) return null;
    let data: LegendData;
    try {
      data = await api<LegendData>(`/api/distributions/${distributionId}/legend`);
    } catch {
      return null; // offline o. Ä.: beim nächsten Mal erneut
    }
    if (!isIdle()) return null;
    const next = withPending(distributionId, data);
    if (signature(next) !== signature(stateRef.current)) {
      versions.current = Object.fromEntries(data.circuits.map((c) => [c.id, c.version]));
      setState(() => next);
    }
    return data;
  }, [distributionId, isIdle, setState]);

  // ------------------------------------------------------------ Zeilen speichern
  const flush = useCallback(
    async (id: string): Promise<void> => {
      clearTimeout(timers.current[id]);
      delete timers.current[id];
      if (inflight.current[id]) {
        await inflight.current[id];
        if (pending.current[id]) return flush(id);
        return;
      }
      if (creating.current[id]) await creating.current[id];
      const changes = pending.current[id];
      if (!changes) return;
      delete pending.current[id];
      const base = Math.max(versions.current[id] ?? 0, latestLegendVersion(id) ?? 0);
      const label = () => {
        const c = stateRef.current.circuits[id];
        return c ? [c.bmk, c.description].filter(Boolean).join(" ") : "";
      };
      // Warten schon offline gespeicherte Änderungen dieser Legende, hinten anstellen (Reihenfolge bleibt erhalten)
      if (legendPendingCount(distributionId) > 0) {
        enqueueLegendCircuit(distributionId, id, label(), changes, base);
        void flushOutbox();
        refreshBusy();
        return;
      }
      const p = (async () => {
        try {
          const res = await api<Circuit>(`/api/circuits/${id}`, {
            method: "PATCH",
            body: { ...changes, base_version: base },
          });
          versions.current[id] = res.version;
          setState((s) => (s.circuits[id] ? { ...s, circuits: { ...s.circuits, [id]: { ...s.circuits[id], version: res.version } } } : s));
          setStatus((s) => ({ ...s, error: null }));
        } catch (e) {
          if (e instanceof ApiError && e.status === 409) {
            const current = (e.data as { detail?: { current?: Circuit } })?.detail?.current;
            if (current) {
              versions.current[id] = current.version;
              delete pending.current[id];
              setState((s) => ({ ...s, circuits: { ...s.circuits, [id]: current } }));
            }
            setStatus((s) => ({
              ...s,
              notice: "Eine Zeile wurde zwischenzeitlich von jemand anderem geändert. Der aktuelle Stand wurde übernommen.",
            }));
          } else if (e instanceof ApiError && e.status === 404) {
            delete pending.current[id];
            setStatus((s) => ({ ...s, notice: "Eine Zeile wurde zwischenzeitlich gelöscht." }));
            setState((s) => removeLocal(s, id));
          } else if (isOfflineError(e)) {
            // keine Verbindung: auf dem Gerät speichern und später nachsenden
            enqueueLegendCircuit(distributionId, id, label(), { ...changes, ...pending.current[id] }, base);
            delete pending.current[id];
            setStatus((s) => ({ ...s, error: null }));
          } else {
            // Serverfehler: Änderungen zurücklegen und später erneut versuchen
            pending.current[id] = { ...changes, ...pending.current[id] };
            setStatus((s) => ({ ...s, error: `Speichern fehlgeschlagen: ${errorMessage(e)} – neuer Versuch folgt.` }));
            timers.current[id] = setTimeout(() => void flush(id), 5000);
          }
        }
      })();
      inflight.current[id] = p;
      refreshBusy();
      await p;
      delete inflight.current[id];
      refreshBusy();
      if (pending.current[id] && !timers.current[id]) await flush(id);
    },
    [distributionId, refreshBusy, setState],
  );

  const flushAll = useCallback(async () => {
    const ids = new Set([...Object.keys(pending.current), ...Object.keys(inflight.current)]);
    await Promise.all([...ids].map((id) => flush(id)));
    await Promise.all(Object.values(creating.current));
  }, [flush]);

  const updateField = useCallback(
    (id: string, field: CircuitField, value: unknown, immediate = false) => {
      setState((s) => (s.circuits[id] ? { ...s, circuits: { ...s.circuits, [id]: { ...s.circuits[id], [field]: value } } } : s));
      pending.current[id] = { ...pending.current[id], [field]: value };
      clearTimeout(timers.current[id]);
      timers.current[id] = setTimeout(() => void flush(id), immediate ? 0 : DEBOUNCE_MS);
      setStatus((s) => ({ ...s, busy: true }));
    },
    [flush, setState],
  );

  // ------------------------------------------------------------ Zeilen anlegen / löschen / duplizieren
  const addCircuit = useCallback(
    async (railKey: string, afterId?: string): Promise<string> => {
      const s = stateRef.current;
      const list = s.containers[railKey] ?? [];
      const refId = afterId ?? list[list.length - 1];
      const ref = refId ? s.circuits[refId] : undefined;
      const id = newId();
      const c: Circuit = {
        id,
        rail_id: railKey === NO_RAIL ? null : railKey,
        position: 0,
        version: 1,
        bmk: ref ? nextBmk(ref.bmk) : "",
        rcd_ref: ref && ref.device_type !== "RCD" ? ref.rcd_ref : ref?.device_type === "RCD" ? ref.bmk.replace(/^-/, "") : "",
        description: "",
        room: "",
        device_type: "LS",
        characteristic: ref?.device_type === "LS" ? ref.characteristic : "B",
        rated_current: ref?.device_type === "LS" ? ref.rated_current : "16",
        poles: ref?.device_type === "LS" ? ref.poles : "1",
        rcd_residual_ma: "",
        rcd_type: "",
        cable_type: "",
        cable_cross_section: "",
        cable_suggested: false,
        protocol_rated_current: "",
        protocol_characteristic: "",
        notes: "",
        hidden: false,
        phase: "",
        modules: "",
        source_key: null,
        updated_at: null,
      };
      versions.current[id] = 1;
      setState((st) => {
        const items = [...(st.containers[railKey] ?? [])];
        const idx = afterId ? items.indexOf(afterId) + 1 : items.length;
        items.splice(idx, 0, id);
        return { ...st, containers: { ...st.containers, [railKey]: items }, circuits: { ...st.circuits, [id]: c } };
      });
      const { id: _i, position: _p, version: _v, source_key: _s, updated_at: _u, ...fields } = c;
      const body = { id, ...fields, rail_id: c.rail_id, after_id: afterId };
      const p = run(() => api<Circuit>(`/api/distributions/${distributionId}/circuits`, { method: "POST", body }));
      creating.current[id] = p;
      const res = await p;
      delete creating.current[id];
      if (!res) setState((st) => removeLocal(st, id));
      return id;
    },
    [distributionId, run, setState],
  );

  const deleteCircuit = useCallback(
    async (id: string) => {
      clearTimeout(timers.current[id]);
      delete pending.current[id];
      if (creating.current[id]) await creating.current[id];
      if (inflight.current[id]) await inflight.current[id];
      const before = stateRef.current;
      setState((s) => removeLocal(s, id));
      const ok = await run(() => api(`/api/circuits/${id}`, { method: "DELETE" }).then(() => true));
      if (!ok) setState(() => before);
    },
    [run, setState],
  );

  const duplicateCircuit = useCallback(
    async (id: string) => {
      await flush(id);
      const res = await run(() => api<Circuit>(`/api/circuits/${id}/duplicate`, { method: "POST" }));
      if (!res) return;
      versions.current[res.id] = res.version;
      setState((s) => {
        const key = containerOf(s, id) ?? NO_RAIL;
        const items = [...s.containers[key]];
        items.splice(items.indexOf(id) + 1, 0, res.id);
        return { ...s, containers: { ...s.containers, [key]: items }, circuits: { ...s.circuits, [res.id]: res } };
      });
      return res.id;
    },
    [flush, run, setState],
  );

  // ------------------------------------------------------------ Reihenfolge (Drag & Drop)
  const moveLocal = useCallback(
    (fn: (s: EditorState) => EditorState) => setState(fn),
    [setState],
  );

  const persistOrder = useCallback(async () => {
    await Promise.all(Object.values(creating.current));
    const s = stateRef.current;
    const keys = [...s.rails.map((r) => r.id), NO_RAIL];
    const items = keys.flatMap((k) => (s.containers[k] ?? []).map((id) => ({ id, rail_id: k === NO_RAIL ? null : k })));
    setState((st) => {
      const circuits = { ...st.circuits };
      for (const it of items) if (circuits[it.id]) circuits[it.id] = { ...circuits[it.id], rail_id: it.rail_id };
      return { ...st, circuits };
    });
    const res = await run(() => api(`/api/distributions/${distributionId}/circuits/order`, { method: "PUT", body: { items } }));
    if (res === undefined) {
      setStatus((st) => ({ ...st, notice: "Die Legende wurde zwischenzeitlich geändert und neu geladen." }));
      await flushAll();
      await reload();
    }
  }, [distributionId, flushAll, reload, run, setState]);

  // ------------------------------------------------------------ Reihen
  const addRail = useCallback(async () => {
    const r = await run(() => api<Rail>(`/api/distributions/${distributionId}/rails`, { method: "POST", body: {} }));
    if (r) setState((s) => ({ ...s, rails: [...s.rails, r], containers: { ...s.containers, [r.id]: [] } }));
    return r;
  }, [distributionId, run, setState]);

  const renameRail = useCallback(
    async (id: string, name: string) => {
      setState((s) => ({ ...s, rails: s.rails.map((r) => (r.id === id ? { ...r, name } : r)) }));
      if (name.trim()) await run(() => api(`/api/rails/${id}`, { method: "PATCH", body: { name } }));
    },
    [run, setState],
  );

  const deleteRail = useCallback(
    async (id: string) => {
      await flushAll();
      const ok = await run(() => api(`/api/rails/${id}`, { method: "DELETE" }).then(() => true));
      if (ok) await reload();
    },
    [flushAll, reload, run],
  );

  const moveRail = useCallback(
    async (id: string, dir: -1 | 1) => {
      const rails = [...stateRef.current.rails];
      const i = rails.findIndex((r) => r.id === id);
      const j = i + dir;
      if (i < 0 || j < 0 || j >= rails.length) return;
      [rails[i], rails[j]] = [rails[j], rails[i]];
      setState((s) => ({ ...s, rails }));
      const res = await run(() =>
        api(`/api/distributions/${distributionId}/rails/order`, { method: "PUT", body: { ids: rails.map((r) => r.id) } }),
      );
      if (res === undefined) await reload();
    },
    [distributionId, reload, run, setState],
  );

  // ------------------------------------------------------------ Kopf
  const flushHeader = useCallback(async () => {
    if (headerTimer.current) clearTimeout(headerTimer.current);
    headerTimer.current = null;
    const body = headerPending.current;
    if (!Object.keys(body).length) return;
    headerPending.current = {};
    if (legendPendingCount(distributionId) > 0) {
      enqueueLegendHeader(distributionId, body as Record<string, string>);
      void flushOutbox();
      refreshBusy();
      return;
    }
    ops.current++;
    try {
      await api(`/api/distributions/${distributionId}/legend-header`, { method: "PATCH", body });
      setStatus((s) => ({ ...s, error: null }));
    } catch (e) {
      if (isOfflineError(e)) enqueueLegendHeader(distributionId, body as Record<string, string>);
      else setStatus((s) => ({ ...s, error: errorMessage(e) }));
    } finally {
      ops.current--;
      refreshBusy();
    }
  }, [distributionId, refreshBusy]);

  // ------------------------------------------------------------ Offline-Warteschlange
  const queued = useSyncExternalStore(subscribeOutbox, () => legendPendingCount(distributionId));
  const queuedBefore = useRef(queued);
  useEffect(() => {
    // alles nachgesendet: neue Zeilenversionen und evtl. Änderungen anderer übernehmen
    if (queuedBefore.current > 0 && queued === 0) void sync();
    queuedBefore.current = queued;
  }, [queued, sync]);

  const updateHeader = useCallback(
    (field: keyof LegendHeader, value: string) => {
      setState((s) => ({ ...s, header: { ...s.header, [field]: value } }));
      headerPending.current = { ...headerPending.current, [field]: value };
      if (headerTimer.current) clearTimeout(headerTimer.current);
      headerTimer.current = setTimeout(() => void flushHeader(), DEBOUNCE_MS);
      setStatus((s) => ({ ...s, busy: true }));
    },
    [flushHeader, setState],
  );

  // ------------------------------------------------------------ Seite verlassen
  useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (Object.keys(pending.current).length || Object.keys(headerPending.current).length || ops.current > 0) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    const onHide = () => {
      if (document.visibilityState === "hidden") {
        void flushAll();
        void flushHeader();
      }
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    document.addEventListener("visibilitychange", onHide);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      document.removeEventListener("visibilitychange", onHide);
      // Beim Verlassen der Seite (SPA-Navigation) ausstehende Änderungen sofort senden
      void flushAll();
      void flushHeader();
    };
  }, [flushAll, flushHeader]);

  const clearNotice = useCallback(() => setStatus((s) => ({ ...s, notice: null })), []);

  return {
    state,
    status,
    queued,
    clearNotice,
    updateField,
    flush,
    flushAll,
    addCircuit,
    deleteCircuit,
    duplicateCircuit,
    moveLocal,
    persistOrder,
    addRail,
    renameRail,
    deleteRail,
    moveRail,
    updateHeader,
    reload,
    sync,
  };
}

/** Kompakter Vergleichswert eines Editor-Stands (Reihen, Reihenfolge, Zeilenversionen, Kopf). */
function signature(s: EditorState): string {
  return JSON.stringify([
    s.rails.map((r) => [r.id, r.name]),
    Object.entries(s.containers)
      .filter(([, v]) => v.length)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([k, v]) => [k, v.map((id) => [id, s.circuits[id]?.version, s.circuits[id]?.rail_id ?? null])]),
    s.header,
  ]);
}

function removeLocal(s: EditorState, id: string): EditorState {
  const containers = Object.fromEntries(Object.entries(s.containers).map(([k, v]) => [k, v.filter((x) => x !== id)]));
  const circuits = { ...s.circuits };
  delete circuits[id];
  return { ...s, containers, circuits };
}
