export type EvalStatus = "ok" | "fail" | "info" | "empty";
export interface EvalResult {
  status: EvalStatus;
  limit: string;
  msg: string;
}

export interface ProtoCircuit {
  id: string | null;
  bmk: string;
  rcd_ref: string;
  description: string;
  device_type: string;
  characteristic: string;
  rated_current: string;
  poles?: string;
  rcd_residual_ma: string;
  rcd_type?: string;
  cable_type?: string;
  cable_cross_section?: string;
  protocol_rated_current?: string;
  protocol_characteristic?: string;
  is_rcd: boolean;
  rcd_protected: boolean;
  orphan?: boolean;
}

export interface ProtoRow {
  circuit: ProtoCircuit;
  id: string | null;
  values: Record<string, string>;
  derived: Record<string, string>;
  evaluation: Record<string, EvalResult>;
  version: number;
  updated_by: string;
  updated_at: string | null;
  /** Messwerte desselben Stromkreises im letzten abgeschlossenen Protokoll */
  previous?: Record<string, string>;
}

export interface Signature {
  name: string;
  place: string;
  date: string;
  image: string;
  signed_at: string;
  user_email: string;
}

export type Header = Record<string, unknown> & {
  checks?: Record<string, Record<string, string>>;
  pruefung_nach?: string[];
};

export interface InspectionBrief {
  id: string;
  number: string;
  status: "entwurf" | "abgeschlossen";
  version: number;
  pruefer: string;
  beginn: string;
  anlass: string;
  ergebnis: string;
  signed: string[];
  created_at: string;
  updated_at: string;
  closed_at: string | null;
  closed_by: string;
}

export interface Inspection extends InspectionBrief {
  header: Header;
  signatures: Record<string, Signature>;
  distribution: { id: string; name: string; project_id: string; project_name: string; net_form: string; company_id: string };
  rows: ProtoRow[];
  summary: { circuits: number; measured: number; fails: number; problems: string[] };
  limits: Record<string, unknown>;
  u0: number;
  defaults?: Record<string, string>;
  permissions: string[];
  previous?: { id: string; number: string; date: string } | null;
}

export interface Definition {
  values: Record<string, { label: string; unit: string }>;
  choices: Record<string, { label: string; options: string[] }>;
  checks: { key: string; label: string; kind: "io" | "check"; items: { key: string; label: string }[] }[];
  standards: { key: string; label: string }[];
  reasons: { key: string; label: string }[];
}

/** Spalten der Messwerttabelle (Reihenfolge wie im Protokoll). */
export interface MeasureCol {
  key: string;
  short: string;
  unit: string;
  group: string;
  rcdOnly?: boolean;
  lineOnly?: boolean;
  /** Messung gehört zu dieser Netzform (TN: Schleife L-PE, TT: Netz L-N) */
  net?: "TN" | "TT";
}
export const MEASURE_COLS: MeasureCol[] = [
  { key: "riso_wo", short: "ohne", unit: "MΩ", group: "Riso", lineOnly: true },
  { key: "riso_w", short: "mit", unit: "MΩ", group: "Riso", lineOnly: true },
  { key: "rpe", short: "RPE", unit: "Ω", group: "Schutzleiter", lineOnly: true },
  { key: "zs", short: "Zs", unit: "Ω", group: "L-PE", lineOnly: true, net: "TN" },
  { key: "ik_lpe", short: "Ik", unit: "A", group: "L-PE", lineOnly: true, net: "TN" },
  { key: "zn", short: "Zi", unit: "Ω", group: "L-N", lineOnly: true, net: "TT" },
  { key: "ik_ln", short: "Ik", unit: "A", group: "L-N", lineOnly: true, net: "TT" },
  { key: "rcd_in", short: "IΔn", unit: "mA", group: "RCD", rcdOnly: true },
  { key: "rcd_imess", short: "Imess", unit: "mA", group: "RCD", rcdOnly: true },
  { key: "rcd_ta", short: "tA", unit: "ms", group: "RCD", rcdOnly: true },
  { key: "rcd_ul", short: "UL", unit: "V", group: "RCD", rcdOnly: true },
];

/** Überschriften der Spaltengruppen in der Messwerttabelle */
export const GROUP_LABELS: Record<string, string> = {
  Riso: "Riso (MΩ)", Schutzleiter: "PE", "L-PE": "Schleife L-PE · TN-Netz", "L-N": "Netz L-N · TT-Netz",
  RCD: "Fehlerstrom-Schutzeinrichtung",
};

/**
 * Spalten je nach Netzform: TN-Netze messen die Schleife L-PE, TT-Netze Netz L-N; bei IT oder ohne Angabe
 * beides. Spalten mit bereits erfassten Werten bleiben immer sichtbar.
 */
export function colsForNet(netzform: string, rows: ProtoRow[]): MeasureCol[] {
  const nf = (netzform || "").toUpperCase().replace("_", "-");
  const hide: string | null = nf.startsWith("TN") ? "TT" : nf === "TT" ? "TN" : null;
  if (!hide) return MEASURE_COLS;
  return MEASURE_COLS.filter((c) => c.net !== hide || rows.some((r) => r.values[c.key]));
}

export const IO_LABEL: Record<string, string> = { io: "i. O.", nio: "n. i. O.", rechts: "rechts", links: "links" };

/** Abweichende Absicherung fürs Messprotokoll (z. B. Vorsicherung vor dem Hauptschalter), sonst null. */
export function protocolProtection(c: ProtoCircuit): string | null {
  const rated = (c.protocol_rated_current || "").trim();
  if (!rated || c.device_type === "RCD") return null;
  const ch = (c.protocol_characteristic || "").trim() || "gG";
  const a = rated.replace(/\s*A$/i, "");
  return ch.length === 1 ? `${ch}${a}` : `${ch} ${a} A`;
}

export function protectionLabel(c: ProtoCircuit): string {
  const prot = protocolProtection(c);
  if (prot) return prot;
  return legendProtection(c);
}

export function legendProtection(c: ProtoCircuit): string {
  if (c.is_rcd && c.device_type === "RCD") {
    return [c.rated_current && `${c.rated_current} A`, c.rcd_residual_ma && `${c.rcd_residual_ma} mA`, c.rcd_type]
      .filter(Boolean)
      .join(" / ");
  }
  const ch = c.characteristic || "";
  const base = ch.length > 1 ? [ch, c.rated_current && `${c.rated_current.replace(/A$/i, "")} A`].filter(Boolean).join(" ")
    : `${ch}${c.rated_current || ""}`;
  return [base, c.device_type === "RCBO" && c.rcd_residual_ma ? `${c.rcd_residual_ma} mA` : ""].filter(Boolean).join(" / ");
}

/** Messwerte, die für den Stromkreis sinnvoll sind (RCD: Auslöseprüfung; RCBO: beides). */
export function relevantCols(c: ProtoCircuit) {
  if (c.device_type === "RCD") return MEASURE_COLS.filter((m) => m.rcdOnly);
  if (c.device_type === "RCBO") return MEASURE_COLS;
  return MEASURE_COLS.filter((m) => !m.rcdOnly);
}

const FIELD_LABELS: Record<string, string> = {
  riso_wo: "Riso ohne", riso_w: "Riso mit", rpe: "RPE", zs: "Zs", ik_lpe: "Ik L-PE", zn: "Zi", ik_ln: "Ik L-N",
  rcd_in: "IΔn", rcd_imess: "RCD-Auslösestrom", rcd_ta: "Auslösezeit", rcd_ul: "UL", rcd_test: "RCD-Test",
  rotary: "Drehfeld", result: "Bewertung",
};
export const fieldLabels = (msg: string) => msg.split(", ").filter(Boolean).map((k) => FIELD_LABELS[k] ?? k).join(", ");

export function summarize(rows: ProtoRow[]) {
  const st = (r: ProtoRow) => r.evaluation._row?.status ?? "empty";
  return { circuits: rows.length, measured: rows.filter((r) => st(r) !== "empty").length,
    fails: rows.filter((r) => st(r) === "fail").length };
}

/** Felder, die aus Projekt bzw. Firma vorbelegt werden. */
export const PROJECT_FIELDS = ["kunden_nr", "auftrag_nr", "auftraggeber", "objekt", "objekt_adresse", "beauftragter"] as const;

/**
 * Leere Kopffelder aus den Projekt-/Firmendaten ergänzen. Ältere Protokolle hatten Objekt und Adresse in einem
 * Feld („Name, Straße, PLZ Ort“) – das wird dabei aufgeteilt.
 */
export function fillFromDefaults(h: Header, def: Record<string, string> | undefined): Header {
  const patch: Header = {};
  if (!def) return patch;
  const val = (k: string) => String(h[k] ?? "").trim();
  for (const k of ["kunden_nr", "auftrag_nr", "auftraggeber", "beauftragter", "objekt"]) if (!val(k) && def[k]) patch[k] = def[k];
  if (!val("objekt_adresse") && def.objekt_adresse) {
    const obj = val("objekt");
    if (obj && obj === [def.objekt, def.objekt_adresse].filter(Boolean).join(", ")) {
      patch.objekt = def.objekt;
      patch.objekt_adresse = def.objekt_adresse;
    } else if (!obj.includes(def.objekt_adresse)) {
      patch.objekt_adresse = def.objekt_adresse;
    }
  }
  return patch;
}
