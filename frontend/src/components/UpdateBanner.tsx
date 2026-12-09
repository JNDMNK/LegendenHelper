import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";

/** Wird gerade in ein Feld getippt? Dann nicht mitten in der Eingabe neu laden. */
function editing(): boolean {
  const el = document.activeElement as HTMLElement | null;
  if (!el) return false;
  return el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || !!el.closest("canvas, .modal");
}

/**
 * Sobald ein neuer Service Worker (= neue App-Version) die Seite übernommen hat, lädt die App sich selbst neu.
 * Wird gerade etwas eingegeben, erscheint ein Hinweis; neu geladen wird dann beim nächsten Seitenwechsel, wenn
 * die Seite in den Hintergrund geht oder auf Klick. Offene Eingaben werden beim Verlassen (pagehide) gespeichert.
 */
export function UpdateBanner() {
  const [ready, setReady] = useState(false);
  const location = useLocation();
  const first = useRef(true);

  useEffect(() => {
    const sw = navigator.serviceWorker;
    if (!sw) return;
    const hadController = !!sw.controller;
    const onChange = () => {
      if (!hadController) return; // erste Installation: nichts zu aktualisieren
      if (document.visibilityState === "hidden" || !editing()) window.location.reload();
      else setReady(true);
    };
    sw.addEventListener("controllerchange", onChange);
    // offene Tabs beim Start, regelmäßig und beim Zurückkehren auf Updates prüfen
    const check = () => void sw.getRegistration().then((r) => r?.update()).catch(() => {});
    const onVisible = () => document.visibilityState === "visible" && check();
    document.addEventListener("visibilitychange", onVisible);
    const t = window.setInterval(check, 15 * 60 * 1000);
    check();
    return () => {
      sw.removeEventListener("controllerchange", onChange);
      document.removeEventListener("visibilitychange", onVisible);
      window.clearInterval(t);
    };
  }, []);

  // aufgeschobenes Update: beim nächsten Seitenwechsel oder wenn die Seite in den Hintergrund geht
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (ready) window.location.reload();
  }, [location.pathname]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!ready) return;
    const onHide = () => document.visibilityState === "hidden" && window.location.reload();
    document.addEventListener("visibilitychange", onHide);
    return () => document.removeEventListener("visibilitychange", onHide);
  }, [ready]);

  if (!ready) return null;
  return (
    <div className="update-banner" role="status">
      Neue Version verfügbar – wird beim nächsten Seitenwechsel geladen.
      <button className="btn btn-sm btn-primary" onClick={() => window.location.reload()}>
        Jetzt neu laden
      </button>
    </div>
  );
}
