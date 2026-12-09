import { useEffect, useState } from "react";

export type ThemeChoice = "system" | "light" | "dark";
const KEY = "lh-theme";
const EVENT = "lh-theme-change";

export const THEME_LABELS: Record<ThemeChoice, string> = { system: "Wie System", light: "Hell", dark: "Dunkel" };

export function getTheme(): ThemeChoice {
  try {
    const t = localStorage.getItem(KEY);
    return t === "light" || t === "dark" ? t : "system";
  } catch {
    return "system";
  }
}

const media = () => window.matchMedia?.("(prefers-color-scheme: dark)");

/** Tatsächlich angezeigte Ansicht (bei „Wie System“ nach Betriebssystem). */
export function effectiveTheme(choice: ThemeChoice = getTheme()): "light" | "dark" {
  return choice === "system" ? (media()?.matches ? "dark" : "light") : choice;
}

function apply(choice: ThemeChoice): void {
  const root = document.documentElement;
  if (choice === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", choice);
  const meta = document.querySelector('meta[name="theme-color"]');
  meta?.setAttribute("content", effectiveTheme(choice) === "dark" ? "#0b1015" : "#1f2933");
}

export function setTheme(choice: ThemeChoice): void {
  try {
    if (choice === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, choice);
  } catch {
    /* privater Modus: nur für diese Sitzung */
  }
  apply(choice);
  window.dispatchEvent(new Event(EVENT));
}

/** Aktuelle Wahl + angezeigte Ansicht; aktualisiert sich bei Änderung (auch in anderen Tabs und am System). */
export function useTheme(): { choice: ThemeChoice; effective: "light" | "dark"; setTheme: (c: ThemeChoice) => void } {
  const [choice, setChoice] = useState<ThemeChoice>(getTheme);
  const [, tick] = useState(0);
  useEffect(() => {
    const update = () => setChoice(getTheme());
    const onStorage = (e: StorageEvent) => {
      if (e.key === KEY) {
        apply(getTheme());
        update();
      }
    };
    const m = media();
    const onMedia = () => {
      apply(getTheme());
      tick((n) => n + 1);
    };
    window.addEventListener(EVENT, update);
    window.addEventListener("storage", onStorage);
    m?.addEventListener?.("change", onMedia);
    return () => {
      window.removeEventListener(EVENT, update);
      window.removeEventListener("storage", onStorage);
      m?.removeEventListener?.("change", onMedia);
    };
  }, []);
  return { choice, effective: effectiveTheme(choice), setTheme };
}

/** Beim Start einmal anwenden (theme-init.js setzt das Attribut schon vorab; hier kommt theme-color dazu). */
export function initTheme(): void {
  apply(getTheme());
}
