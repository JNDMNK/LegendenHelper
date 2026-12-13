export interface Rail {
  id: string;
  name: string;
  position: number;
}

export interface Circuit {
  id: string;
  rail_id: string | null;
  position: number;
  version: number;
  bmk: string;
  rcd_ref: string;
  description: string;
  room: string;
  device_type: string;
  characteristic: string;
  rated_current: string;
  poles: string;
  rcd_residual_ma: string;
  rcd_type: string;
  cable_type: string;
  cable_cross_section: string;
  cable_suggested: boolean;
  protocol_rated_current: string;
  protocol_characteristic: string;
  notes: string;
  hidden: boolean;
  phase: string;
  modules: string;
  source_key: string | null;
  updated_at: string | null;
}

export type CircuitField = Exclude<keyof Circuit, "id" | "rail_id" | "position" | "version" | "source_key" | "updated_at">;

export interface LegendHeader {
  legend_installer: string;
  legend_date: string;
  meter_number: string;
  meter_reading: string;
  notes: string;
}

export interface LegendData {
  distribution: { id: string; name: string; location: string; room: string; project_id: string; project_name: string };
  header: LegendHeader;
  rails: Rail[];
  circuits: Circuit[];
  permissions: string[];
  options: { device_types: string[]; poles: string[]; rcd_types: string[]; phases?: string[] };
}

export const PHASES = ["", "L1", "L2", "L3", "L1-L3"];
const POLE_MODULES: Record<string, number> = { "": 1, "1": 1, "1+N": 2, "2": 2, "3": 3, "3+N": 4, "4": 4 };

/** Breite in Teilungseinheiten (Vorgabe aus der Polzahl, sonst eingetragener Wert). */
export function modulesOf(c: Pick<Circuit, "modules" | "poles">): number {
  const v = parseFloat((c.modules || "").replace(",", "."));
  return v >= 0.5 && v <= 24 ? v : POLE_MODULES[c.poles || ""] ?? 1;
}
export const defaultModules = (poles: string) => POLE_MODULES[poles || ""] ?? 1;

export interface HistoryEntry {
  id: number;
  entity_type: string;
  entity_id: string;
  entity_label: string;
  action: string;
  changes: Record<string, [unknown, unknown]>;
  user_email: string;
  created_at: string;
}

export const FIELD_LABELS: Record<string, string> = {
  bmk: "F (BMK)",
  rcd_ref: "FI",
  description: "Bezeichnung",
  room: "Raum",
  device_type: "Gerätetyp",
  characteristic: "Charakteristik",
  rated_current: "Nennstrom",
  poles: "Pole",
  rcd_residual_ma: "IΔn (mA)",
  rcd_type: "RCD-Typ",
  cable_type: "Leitungstyp",
  cable_cross_section: "Querschnitt",
  cable_suggested: "Leitung vorgeschlagen",
  protocol_rated_current: "Absicherung Protokoll (A)",
  protocol_characteristic: "Art Protokoll",
  notes: "Notiz",
  hidden: "Ausgeblendet",
  name: "Name",
  reihe: "Reihe",
  reihen: "Reihenfolge",
  kopie_von: "Kopie von",
  zeilen_verschoben: "Zeilen verschoben",
  legend_installer: "Monteur",
  legend_date: "Datum",
  meter_number: "Zähler-Nr.",
  meter_reading: "Zählerstand",
  added: "neu",
  updated: "geändert",
  removed: "entfernt",
  unchanged: "unverändert",
  conflicts_kept: "Konflikte (App-Wert behalten)",
  conflicts_taken: "Konflikte (Planwert übernommen)",
  kept_removed: "nicht mehr im Plan, behalten",
};

export const ACTION_LABELS: Record<string, string> = {
  create: "angelegt",
  update: "geändert",
  delete: "gelöscht",
  move: "verschoben",
  duplicate: "dupliziert",
  import: "importiert",
};

export const ENTITY_LABELS: Record<string, string> = {
  circuit: "Zeile",
  rail: "Reihe",
  legend_header: "Legendenkopf",
  import: "Import",
};

export const CHARACTERISTICS = ["B", "C", "D", "K", "Z", "gG", "gL", "aM"];
export const CURRENTS = ["6", "10", "13", "16", "20", "25", "32", "35", "40", "50", "63", "80", "100", "125", "160"];
export const CROSS_SECTIONS = ["3x1,5", "3x2,5", "5x1,5", "5x2,5", "5x4", "5x6", "5x10", "5x16", "3x4", "3x6"];
export const CABLE_TYPES = ["NYM-J", "NYY-J", "H07RN-F", "N2XH-J", "NHXH-J E30", "J-Y(St)Y"];

/** Geräte, bei denen FI-spezifische Felder sinnvoll sind. */
export function isRcd(c: Pick<Circuit, "device_type">): boolean {
  return c.device_type === "RCD" || c.device_type === "RCBO";
}

/** Nächste BMK vorschlagen: „-F12“ → „-F13“, „1F3“ → „1F4“. */
export function nextBmk(prev: string): string {
  const m = prev.match(/^(.*?)(\d+)$/);
  if (!m) return "";
  const n = String(Number(m[2]) + 1).padStart(m[2].length, "0");
  return m[1] + n;
}

export function newId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    try {
      return crypto.randomUUID();
    } catch {
      /* unsicherer Kontext (http): Fallback */
    }
  }
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
