import { useEffect, useState } from "react";

/**
 * Zeigt einen Hinweis, sobald ein neuer Service Worker (= neue App-Version) die Seite übernommen hat.
 * Neu laden erst auf Klick, damit niemand mitten in der Eingabe unterbrochen wird; offene Eingaben
 * werden beim Verlassen der Seite (pagehide) ohnehin gespeichert.
 */
export function UpdateBanner() {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const sw = navigator.serviceWorker;
    if (!sw) return;
    const hadController = !!sw.controller;
    const onChange = () => hadController && setReady(true);
    sw.addEventListener("controllerchange", onChange);
    // offene Tabs regelmäßig und beim Zurückkehren auf Updates prüfen
    const check = () => void sw.getRegistration().then((r) => r?.update()).catch(() => {});
    const onVisible = () => document.visibilityState === "visible" && check();
    document.addEventListener("visibilitychange", onVisible);
    const t = window.setInterval(check, 30 * 60 * 1000);
    return () => {
      sw.removeEventListener("controllerchange", onChange);
      document.removeEventListener("visibilitychange", onVisible);
      window.clearInterval(t);
    };
  }, []);
  if (!ready) return null;
  return (
    <div className="update-banner" role="status">
      Neue Version verfügbar.
      <button className="btn btn-sm btn-primary" onClick={() => window.location.reload()}>
        Jetzt neu laden
      </button>
    </div>
  );
}
