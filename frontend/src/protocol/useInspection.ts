import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, errorMessage } from "../api";
import type { Header, Inspection, ProtoRow } from "./types";

export type SaveState = "idle" | "saving" | "saved" | "error";

/**
 * Lädt ein Prüfprotokoll und speichert Änderungen automatisch:
 * Messwerte je Stromkreis (0,6 s nach der letzten Eingabe), Kopfdaten gesammelt (0,8 s).
 */
export function useInspection(id: string) {
  const qc = useQueryClient();
  const key = ["inspection", id];
  const query = useQuery({ queryKey: key, queryFn: () => api<Inspection>(`/api/inspections/${id}`) });
  const [drafts, setDrafts] = useState<Record<string, Record<string, string>>>({});
  const [headerDraft, setHeaderDraft] = useState<Header>({});
  const [state, setState] = useState<SaveState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const timers = useRef<Record<string, number>>({});
  const pending = useRef<Record<string, Record<string, string>>>({});
  const headerPending = useRef<Header>({});
  const inflight = useRef(0);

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
    inflight.current += 1;
    setState("saving");
  };
  const end = (ok: boolean) => {
    inflight.current -= 1;
    if (inflight.current <= 0) setState(ok ? "saved" : "error");
  };

  const flushRow = useCallback(
    async (circuitId: string) => {
      const values = pending.current[circuitId];
      if (!values || !Object.keys(values).length) return;
      delete pending.current[circuitId];
      const row = qc.getQueryData<Inspection>(key)?.rows.find((r) => r.circuit.id === circuitId);
      begin();
      try {
        const res = await api<ProtoRow & { circuit_id: string }>(`/api/inspections/${id}/measurements/${circuitId}`, {
          method: "PUT",
          body: { values, base_version: row?.version ?? null },
        });
        patchRow(circuitId, { values: res.values, derived: res.derived, evaluation: res.evaluation, version: res.version,
          id: res.id, updated_by: res.updated_by, updated_at: res.updated_at });
        setDrafts((d) => {
          const cur = { ...(d[circuitId] ?? {}) };
          for (const [k, v] of Object.entries(values)) if (cur[k] === v) delete cur[k];
          return { ...d, [circuitId]: cur };
        });
        setError(null);
        end(true);
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) {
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
    [id, patchRow, qc],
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
    begin();
    try {
      const res = await api<{ header: Header; summary_problems: string[]; u0: number; version: number }>(
        `/api/inspections/${id}`,
        { method: "PATCH", body: { header: body } },
      );
      qc.setQueryData<Inspection>(key, (old) =>
        old ? { ...old, header: res.header, version: res.version, summary: { ...old.summary, problems: res.summary_problems } } : old,
      );
      setHeaderDraft((d) => {
        const cur = { ...d };
        for (const k of Object.keys(body)) if (k !== "checks" && cur[k] === body[k]) delete cur[k];
        if (body.checks) delete cur.checks;
        return cur;
      });
      if (res.u0 !== qc.getQueryData<Inspection>(key)?.u0) void qc.invalidateQueries({ queryKey: key });
      setError(null);
      end(true);
    } catch (e) {
      setError(errorMessage(e));
      end(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, qc]);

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
  }, [flushHeader, flushRow]);

  // Beim Verlassen ausstehende Änderungen noch senden
  useEffect(() => {
    const onHide = () => void flushAll();
    window.addEventListener("pagehide", onHide);
    return () => {
      window.removeEventListener("pagehide", onHide);
      void flushAll();
    };
  }, [flushAll]);

  const data = query.data;
  const header: Header = data
    ? {
        ...data.header,
        ...headerDraft,
        checks: (() => {
          const c = { ...(data.header.checks ?? {}) };
          for (const [s, items] of Object.entries(headerDraft.checks ?? {})) c[s] = { ...(c[s] ?? {}), ...items };
          return c;
        })(),
      }
    : {};
  const valueOf = (row: ProtoRow, field: string) => drafts[row.circuit.id ?? ""]?.[field] ?? row.values[field] ?? "";

  return {
    query, data, header, drafts, valueOf, setValue, setHeader, flushAll, state, error, notice,
    clearNotice: () => setNotice(null),
    replace: (insp: Inspection) => qc.setQueryData(key, insp),
    reload: () => qc.invalidateQueries({ queryKey: key }),
  };
}

export type InspectionCtl = ReturnType<typeof useInspection>;
