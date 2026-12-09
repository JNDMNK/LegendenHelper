import { THEME_LABELS, ThemeChoice, useTheme } from "../theme";

/** Knopf in der Kopfleiste: wechselt zwischen hell und dunkel. */
export function ThemeToggle() {
  const { effective, setTheme } = useTheme();
  const next = effective === "dark" ? "light" : "dark";
  const label = next === "dark" ? "Dunkle Ansicht" : "Helle Ansicht";
  return (
    <button className="icon-btn theme-btn" type="button" onClick={() => setTheme(next)} title={label} aria-label={label}>
      {effective === "dark" ? "☀" : "☾"}
    </button>
  );
}

/** Auswahl mit „Wie System“ (unter „Mein Konto“). */
export function ThemeSelect() {
  const { choice, setTheme } = useTheme();
  return (
    <div className="seg" role="radiogroup" aria-label="Darstellung">
      {(Object.keys(THEME_LABELS) as ThemeChoice[]).map((k) => (
        <button key={k} type="button" role="radio" aria-checked={choice === k}
          className={`seg-btn ${choice === k ? "on" : ""}`} onClick={() => setTheme(k)}>
          {THEME_LABELS[k]}
        </button>
      ))}
    </div>
  );
}
