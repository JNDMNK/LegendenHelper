// Spracheingabe für Messwerte: „F3 Zs null komma vier zwei Riso größer 999 in Ordnung“.
//
// Die Erkennung selbst übernimmt der Browser (Web Speech API: Chrome/Android schickt die Aufnahme dafür an Google,
// Safari/iOS an Apple). Hier wird nur der erkannte Text ausgewertet.

export interface VoiceResult {
  bmk: string | null; // erkannter Stromkreis (Original-BMK) oder null
  values: Record<string, string>;
  result: "io" | "nio" | null;
  next: boolean;
  heard: string;
}

const UNITS: Record<string, number> = {
  null: 0, eins: 1, ein: 1, eine: 1, zwei: 2, zwo: 2, drei: 3, vier: 4, fünf: 5, sechs: 6, sieben: 7, acht: 8, neun: 9,
  zehn: 10, elf: 11, zwölf: 12, dreizehn: 13, vierzehn: 14, fünfzehn: 15, sechzehn: 16, siebzehn: 17, achtzehn: 18,
  neunzehn: 19, zwanzig: 20, dreißig: 30, vierzig: 40, fünfzig: 50, sechzig: 60, siebzig: 70, achtzig: 80, neunzig: 90,
  hundert: 100, tausend: 1000,
};

/** Feld-Schlüsselwörter (längere zuerst prüfen) */
const FIELDS: [RegExp, string][] = [
  [/\b(riso|r iso|isolation(?:swiderstand)?|iso)\s+mit\s+verbraucher\b/, "riso_w"],
  [/\b(riso|r iso|isolation(?:swiderstand)?|iso)(\s+ohne\s+verbraucher)?\b/, "riso_wo"],
  [/\b(messspannung|prüfspannung)\b/, "riso_u"],
  [/\b(schleifenimpedanz|schleife|z s|zs|zett s|zet s)\b/, "zs"],
  [/\b(netzimpedanz|z i|zi|zn|z n|zett i)\b/, "zn"],
  [/\b(schutzleiter(?:widerstand)?|niederohm(?:ig)?|r pe|rpe|r p e|rlo|r lo)\b/, "rpe"],
  [/\b(auslösezeit|auslöse zeit|zeit|t a|ta)\b/, "rcd_ta"],
  [/\b(auslösestrom|auslöse strom)\b/, "rcd_imess"],
  [/\b(berührungsspannung|u l|ul)\b/, "rcd_ul"],
];

function normBmk(s: string): string {
  return s.toLowerCase().replace(/^[-=+]+/, "").replace(/[\s.\-_]/g, "");
}

/** Zahlwörter → Ziffern („null komma vier zwei“ → „0,42“; „dreiundzwanzig“ → „23“). */
export function wordsToDigits(text: string): string {
  let t = ` ${text.toLowerCase()} `
    .replace(/(\d)\.(\d)/g, "$1,$2")
    .replace(/\bkomma\b/g, ",")
    .replace(/\bpunkt\b/g, ",")
    .replace(/(?<![\p{L}\d])(größer|groesser|über|mehr als)( als)?(?![\p{L}\d])/gu, ">")
    .replace(/(?<![\p{L}\d])(kleiner|unter|weniger als)( als)?(?![\p{L}\d])/gu, "<");
  // „dreiundzwanzig“
  t = t.replace(/\b(ein|zwei|drei|vier|fünf|sechs|sieben|acht|neun)und(zwanzig|dreißig|vierzig|fünfzig|sechzig|siebzig|achtzig|neunzig)\b/g,
    (_m, a, b) => String((UNITS[a] ?? 0) + (UNITS[b] ?? 0)));
  // „zweihundert“, „neunhundertneunundneunzig“ (einfach)
  t = t.replace(/\b(ein|zwei|drei|vier|fünf|sechs|sieben|acht|neun)?hundert(\d+|[a-zäöüß]+)?\b/g, (_m, a, rest) => {
    const h = (a ? UNITS[a] : 1) * 100;
    const r = rest ? (/^\d+$/.test(rest) ? Number(rest) : UNITS[rest] ?? 0) : 0;
    return String(h + r);
  });
  t = t.replace(/[a-zäöüß]+/g, (w) => (w in UNITS ? String(UNITS[w]) : w)); // ganze Wörter (maximale Buchstabenfolgen)
  // Ziffernfolgen nach Komma zusammenziehen: „0 , 4 2“ → „0,42“
  t = t.replace(/(\d)\s*,\s*((?:\d(?:\s(?=\d))?)+)/g, (_m, a, b) => `${a},${String(b).replace(/\s/g, "")}`);
  t = t.replace(/([<>])\s+(\d)/g, "$1$2");
  return t.replace(/\s+/g, " ").trim();
}

export function parseVoice(text: string, bmks: string[]): VoiceResult {
  const heard = text.trim();
  let t = wordsToDigits(heard);
  const out: VoiceResult = { bmk: null, values: {}, result: null, next: false, heard };

  if (/\b(weiter|nächster|nächste|next)\b/.test(t)) out.next = true;
  if (/\bnicht in ordnung\b|\bn i o\b|\bnio\b/.test(t)) out.result = "nio";
  else if (/\bin ordnung\b|\bi o\b|\bio\b|\bokay\b|\bok\b/.test(t)) out.result = "io";
  t = t.replace(/\bnicht in ordnung\b|\bin ordnung\b/g, " ");

  // Stromkreis: „F 3“, „minus F3“, „Q1“, „FI 1“ … nur wenn es den BMK gibt
  const byNorm = new Map(bmks.filter(Boolean).map((b) => [normBmk(b), b]));
  for (const bm of [/\b(?:minus\s*)?(\d{0,2}\s?[a-z]{1,3})\s?(\d{1,3})\b/g]) {
    let m: RegExpExecArray | null;
    while ((m = bm.exec(t))) {
      const cand = byNorm.get(normBmk(m[1] + m[2])) ?? byNorm.get(normBmk(m[1].replace(/^\d+\s?/, "") + m[2]));
      if (cand) {
        out.bmk = cand;
        t = t.slice(0, m.index) + " " + t.slice(m.index + m[0].length);
        break;
      }
    }
    if (out.bmk) break;
  }

  // Felder in Reihenfolge ihres Auftretens, Wert = erste Zahl danach
  const hits: { idx: number; end: number; key: string }[] = [];
  for (const [re, key] of FIELDS) {
    const g = new RegExp(re.source, "g");
    let h: RegExpExecArray | null;
    while ((h = g.exec(t))) {
      if (!hits.some((x) => h!.index < x.end && h!.index + h![0].length > x.idx)) {
        hits.push({ idx: h.index, end: h.index + h[0].length, key });
      }
    }
  }
  hits.sort((a, b) => a.idx - b.idx);
  hits.forEach((h, i) => {
    const seg = t.slice(h.end, i + 1 < hits.length ? hits[i + 1].idx : undefined);
    const n = /([<>]?\d+(?:,\d+)?)/.exec(seg);
    if (n && !(h.key in out.values)) out.values[h.key] = n[1];
  });
  return out;
}

type SpeechRecognitionLike = {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  continuous: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

export function speechSupported(): boolean {
  const w = window as unknown as Record<string, unknown>;
  return !!(w.SpeechRecognition || w.webkitSpeechRecognition);
}

export function createRecognizer(): SpeechRecognitionLike | null {
  const w = window as unknown as Record<string, new () => SpeechRecognitionLike>;
  const C = w.SpeechRecognition || w.webkitSpeechRecognition;
  if (!C) return null;
  const r = new C();
  r.lang = "de-DE";
  r.interimResults = false;
  r.maxAlternatives = 1;
  r.continuous = false;
  return r;
}
