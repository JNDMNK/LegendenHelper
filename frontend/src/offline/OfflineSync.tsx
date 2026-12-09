import { useEffect, useState, useSyncExternalStore } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { dismissProblems, flushOutbox, getOutbox, subscribe } from "./outbox";

function useOnline() {
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);
  return online;
}

/**
 * Zeigt den Verbindungsstatus und sendet offline erfasste Änderungen nach
 * (bei „wieder online“, beim Zurückkehren in die App und alle 30 Sekunden).
 */
export function OfflineSync() {
  const qc = useQueryClient();
  const online = useOnline();
  const box = useSyncExternalStore(subscribe, getOutbox);
  const [sentInfo, setSentInfo] = useState<number>(0);
  const pending = box.entries.length;

  useEffect(() => {
    const run = async () => {
      if (!getOutbox().entries.length) return;
      const r = await flushOutbox();
      for (const insp of r.touched) {
        void qc.invalidateQueries({ queryKey: ["inspection", insp] });
      }
      if (r.touched.length) void qc.invalidateQueries({ queryKey: ["inspections"] });
      for (const did of r.legends) void qc.invalidateQueries({ queryKey: ["legend-circuits", did] });
      if (r.sent) {
        setSentInfo(r.sent);
        window.setTimeout(() => setSentInfo(0), 6000);
      }
    };
    const onVisible = () => document.visibilityState === "visible" && void run();
    window.addEventListener("online", run);
    document.addEventListener("visibilitychange", onVisible);
    const t = window.setInterval(run, 30_000);
    void run();
    return () => {
      window.removeEventListener("online", run);
      document.removeEventListener("visibilitychange", onVisible);
      window.clearInterval(t);
    };
  }, [qc]);

  return (
    <>
      {box.problems.length > 0 && (
        <div className="offline-bar problems" role="alert">
          <div>
            <strong>Einige offline erfasste Änderungen wurden nicht übernommen:</strong>
            <ul>
              {box.problems.slice(-5).map((p, i) => (
                <li key={i}>
                  {p.label}: {p.message}
                </li>
              ))}
            </ul>
          </div>
          <button className="btn btn-sm" onClick={dismissProblems}>
            OK
          </button>
        </div>
      )}
      {(!online || pending > 0) && (
        <div className="offline-bar" role="status">
          {!online ? (
            <span>
              <strong>Keine Verbindung.</strong> Messwerte, Protokoll-Kopfdaten und Änderungen an Legendenzeilen werden auf
              diesem Gerät gespeichert und übertragen, sobald wieder Netz da ist. Neue Zeilen, Sortieren, Importe, Fotos und
              der Protokollabschluss brauchen eine Verbindung.
            </span>
          ) : (
            <span>Verbindung da – offline erfasste Änderungen werden übertragen …</span>
          )}
          {pending > 0 && (
            <span className="offline-state">
              {pending} {pending === 1 ? "Änderung wartet" : "Änderungen warten"}
            </span>
          )}
        </div>
      )}
      {online && !pending && sentInfo > 0 && (
        <div className="update-banner" role="status">
          {sentInfo} offline erfasste {sentInfo === 1 ? "Änderung" : "Änderungen"} übertragen ✓
        </div>
      )}
    </>
  );
}
