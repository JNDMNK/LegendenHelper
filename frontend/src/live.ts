// Automatische Aktualisierung von Listen und Detailseiten: alle 30 s, solange die Seite sichtbar ist,
// sowie sofort beim Zurückkehren in die App (Fokus) oder wenn die Verbindung wieder da ist.
// So sieht man Änderungen anderer, ohne Seiten hin- und herwechseln zu müssen.
export const REFRESH_MS = 30_000;

export const LIVE = {
  refetchInterval: REFRESH_MS,
  refetchIntervalInBackground: false,
  refetchOnWindowFocus: true,
  refetchOnReconnect: true,
  staleTime: 10_000,
} as const;
