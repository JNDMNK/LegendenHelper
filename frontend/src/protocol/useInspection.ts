import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, errorMessage } from "../api";
import { LIVE } from "../live";
import type { Header, Inspection, ProtoRow } from "./types";
import {
  enqueueHeader, enqueueMeasurement, flushOutbox, getOutbox, hasPending, isOfflineError, mergeHeader, pendingHeader,
  pendingValues, subscribe,
} from "../offline/outbox";

export type SaveState = "idle" | "saving" | "saved" | "error" | "offline";

/**
 * Lädt ein Prüfprotokoll und speichert Änderungen automatisch:
 * Messwerte je Stromkreis (0,6 s nach der letzten Eingabe), Kopfdaten gesammelt (0,8 s).
 * Ohne Verbindung landen die Änderungen in der Offline-Warteschlange und werden später nachgesendet.
 */
export function useInspection(id: string) {
  const qc = useQueryClient();
  const key = ["inspection", id];
  const timers = useRef<Record<string, number>>({});
  const pending = useRef<Record<string, Record<string, string>>>({});
  const headerPending = useRef<Header>({});
  const inflight = useRef(0);
  /** Gerade nichts ungespeichert/unterwegs? Nur dann darf der Serverstand automatisch nachgeladen werden. */
  const idle = () =>
    inflight.current <= 0 && !Object.keys(pending.current).length && !Object.keys(headerPending.current).length &&
    !hasPending(id);
  const query = useQuery({
    queryKey: key,
    queryFn: () => api<Inspection>(`/api/inspections/${id}`),
    // Änderungen anderer (Kollege misst parallel) automatisch übernehmen – aber nie während eigener Eingaben
    refetchInterval: () => (idle() ? LIVE.refetchInterval : false),
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: () => idle(),
    staleTime: LIVE.staleTime,
  });
  const [drafts, setDrafts] = useState<Record<string, Record<string, string>>>({});
  const [headerDraft, setHeaderDraft] = useState<Header>({});
  const [state, setState] = useState<SaveState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  useSyncExternalStore(subscribe, getOutbox); // neu rendern, wenn sich die Warteschlange ändert

  const patchRow = useCallback(
    (circuitId: string, row: Partial<ProtoRow>) => {
      qc.setQueryData<Inspection>(key, (old) =>
        old ? { ...old, rows: old.rows.map((r) => (r.circuit.id === circuitId ? { ...r, ...row } : r)) } : old,
      );
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [qc, id],
  );

  const begin = () => {
    void qc.cancelQueries({ queryKey: key });
    inflight.current += 1;
    setState("saving");
  };
  const end = (ok: boolean) => {
    inflight.current -= 1;
    if (inflight.current <= 0) setState(ok ? "saved" : "error");
  };
  const clearDraft = (circuitId: string, values: Record<string, string>) =>
    setDrafts((d) => {
      const cur = { ...(d[circuitId] ?? {}) };
      for (const [k, v] of Object.entries(values)) if (cur[k] === v) delete cur[k];
      return { ...d, [circuitId]: cur };
    });
  /** Warteschlange nachsenden; danach Stand vom Server holen. */
  const syncQueue = useCallback(async () => {
    const r = await flushOutbox();
    if (r.offline) setState("offline");
    else {
      setState("saved");
      if (r.touched.includes(id)) void qc.invalidateQueries({ queryKey: ["inspection", id] });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, qc]);

  const flushRow = useCallback(
    async (circuitId: string) => {
      const values = pending.current[circuitId];
      if (!values || !Object.keys(values).length) return;
      delete pending.current[circuitId];
      const row = qc.getQueryData<Inspection>(key)?.rows.find((r) => r.circuit.id === circuitId);
      const label = [row?.circuit.bmk, row?.circuit.description].filter(Boolean).join(" ");
      if (hasPending(id)) {
        // ältere Änderungen warten noch: hinten anstellen, damit die Reihenfolge stimmt
        enqueueMeasurement(id, circuitId, label, values, row?.version ?? null);
        clearDraft(circuitId, values);
        await syncQueue();
        return;
      }
      begin();
      try {
        const res = await api<ProtoRow & { circuit_id: string }>(`/api/inspections/${id}/measurements/${circuitId}`, {
          method: "PUT",
          body: { values, base_version: row?.version ?? null },
        });
        patchRow(circuitId, { values: res.values, derived: res.derived, evaluation: res.evaluation, version: res.version,
          id: res.id, updated_by: res.updated_by, updated_at: res.updated_at });
        clearDraft(circuitId, values);
        setError(null);
        end(true);
      } catch (e) {
        if (isOfflineError(e)) {
          enqueueMeasurement(id, circuitId, label, values, row?.version ?? null);
          clearDraft(circuitId, values);
          inflight.current -= 1;
          setState("offline");
        } else if (e instanceof ApiError && e.status === 409) {
          const cur = (e.data as { detail?: { current?: ProtoRow } })?.detail?.current;
          if (cur) patchRow(circuitId, cur);
          setDrafts((d) => ({ ...d, [circuitId]: {} }));
          setNotice("Die Messwerte dieses Stromkreises wurden gleichzeitig von jemand anderem geändert. Der aktuelle Stand wurde geladen.");
          end(true);
        } else {
          setError(errorMessage(e));
          end(false);
        }
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [id, patchRow, qc, syncQueue],
  );

  const setValue = useCallback(
    (circuitId: string, field: string, value: string, immediate = false) => {
      setDrafts((d) => ({ ...d, [circuitId]: { ...(d[circuitId] ?? {}), [field]: value } }));
      pending.current[circuitId] = { ...(pending.current[circuitId] ?? {}), [field]: value };
      window.clearTimeout(timers.current[circuitId]);
      if (immediate) void flushRow(circuitId);
      else timers.current[circuitId] = window.setTimeout(() => void flushRow(circuitId), 600);
    },
    [flushRow],
  );

  const flushHeader = useCallback(async () => {
    const body = headerPending.current;
    if (!Object.keys(body).length) return;
    headerPending.current = {};
    const dropDraft = () =>
      setHeaderDraft((d) => {
        const cur = { ...d };
        for (const k of Object.keys(body)) if (k !== "checks" && cur[k] === body[k]) delete cur[k];
        if (body.checks) delete cur.checks;
        return cur;
      });
    if (hasPending(id)) {
      enqueueHeader(id, body);
      dropDraft();
      await syncQueue();
      return;
    }
    begin();
    try {
      const res = await api<{ header: Header; summary_problems: string[]; u0: number; version: number }>(
        `/api/inspections/${id}`,
        { method: "PATCH", body: { header: body } },
      );
      qc.setQueryData<Inspection>(key, (old) =>
        old ? { ...old, header: res.header, version: res.version, summary: { ...old.summary, problems: res.summary_problems } } : old,
      );
      dropDraft();
      if (res.u0 !== qc.getQueryData<Inspection>(key)?.u0) void qc.invalidateQueries({ queryKey: key });
      setError(null);
      end(true);
    } catch (e) {
      if (isOfflineError(e)) {
        enqueueHeader(id, body);
        dropDraft();
        inflight.current -= 1;
        setState("offline");
      } else {
        setError(errorMessage(e));
        end(false);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, qc, syncQueue]);

  const setHeader = useCallback(
    (patch: Header) => {
      const merge = (base: Header): Header => {
        const out = { ...base, ...patch };
        if (patch.checks) {
          const checks = { ...(base.checks ?? {}) };
          for (const [sec, items] of Object.entries(patch.checks)) checks[sec] = { ...(checks[sec] ?? {}), ...items };
          out.checks = checks;
        }
        return out;
      };
      setHeaderDraft(merge);
      headerPending.current = merge(headerPending.current);
      window.clearTimeout(timers.current.__header);
      timers.current.__header = window.setTimeout(() => void flushHeader(), 800);
    },
    [flushHeader],
  );

  const flushAll = useCallback(async () => {
    for (const t of Object.values(timers.current)) window.clearTimeout(t);
    await Promise.all([flushHeader(), ...Object.keys(pending.current).map((c) => flushRow(c))]);
    if (hasPending(id)) await syncQueue();
  }, [flushHeader, flushRow, id, syncQueue]);

  // Beim Verlassen ausstehende Änderungen noch senden
  useEffect(() => {
    const onHide = () => void flushAll();
    window.addEventListener("pagehide", onHide);
    return () => {
      window.removeEventListener("pagehide", onHide);
      void flushAll();
    };
  }, [flushAll]);

  // Beim Öffnen (oder wenn wieder online) wartende Änderungen nachsenden
  useEffect(() => {
    if (hasPending(id)) void syncQueue();
  }, [id, syncQueue]);

  const data = query.data;
  const queued = pendingValues(id);
  const header: Header = data ? mergeHeader(mergeHeader(data.header, pendingHeader(id)), headerDraft) : {};
  const valueOf = (row: ProtoRow, field: string) => {
    const cid = row.circuit.id ?? "";
    return drafts[cid]?.[field] ?? queued[cid]?.[field] ?? row.values[field] ?? "";
  };
  const queuedCount = getOutbox().entries.filter((e) => e.insp === id).length;

  return {
    query, data, header, drafts, queued, queuedCount, valueOf, setValue, setHeader, flushAll, state, error, notice,
    clearNotice: () => setNotice(null),
    pendingNow: () => hasPending(id),
    replace: (insp: Inspection) => qc.setQueryData(key, insp),
    reload: () => qc.invalidateQueries({ queryKey: key }),
  };
}

export type InspectionCtl = ReturnType<typeof useInspection>;
