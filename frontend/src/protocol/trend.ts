// Messwert-Verlauf: Vergleich mit dem letzten abgeschlossenen Protokoll derselben Verteilung.

/** höher ist besser (Isolationswiderstand) bzw. niedriger ist besser (Impedanzen, Auslösezeit) */
const HIGHER_BETTER = new Set(["riso_wo", "riso_w"]);
const LOWER_BETTER: Record<string, number> = { zs: 0.1, zn: 0.1, rpe: 0.1, rcd_ta: 5, rcd_ul: 2 }; // Mindestabstand

export function num(v: string | undefined): { n: number; prefix: string } | null {
  const m = /^\s*([<>]?)\s*(\d+(?:[.,]\d+)?)\s*$/.exec(v ?? "");
  return m ? { n: parseFloat(m[2].replace(",", ".")), prefix: m[1] } : null;
}

export interface Trend {
  prev: string;
  worse: boolean;
  text: string; // z. B. "vorher 0,40 (+35 %)"
}

export function trendOf(key: string, cur: string | undefined, prev: string | undefined): Trend | null {
  if (!prev) return null;
  const p = num(prev);
  const c = num(cur);
  if (!p || !c) return { prev, worse: false, text: `vorher ${prev}` };
  let worse = false;
  if (HIGHER_BETTER.has(key)) {
    // „>999“ zu „>999“ ist unverändert; ein Abfall auf weniger als die Hälfte ist auffällig
    worse = c.prefix !== ">" && c.n < p.n * 0.5;
  } else if (key in LOWER_BETTER) {
    worse = c.prefix !== "<" && c.n > p.n * 1.3 && c.n - p.n >= LOWER_BETTER[key];
  }
  const pct = p.n > 0 && !p.prefix && !c.prefix ? Math.round(((c.n - p.n) / p.n) * 100) : null;
  const delta = pct !== null && pct !== 0 ? ` (${pct > 0 ? "+" : ""}${pct} %)` : "";
  return { prev, worse, text: `vorher ${prev}${delta}` };
}
