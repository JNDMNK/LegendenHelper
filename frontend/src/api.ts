// Dünner Wrapper um fetch: JSON, Cookies, CSRF-Header, deutsche Fehlermeldungen.

export class ApiError extends Error {
  status: number;
  data: unknown;
  constructor(status: number, message: string, data: unknown = null) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

function getCookie(name: string): string | null {
  const m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
  return m ? decodeURIComponent(m[1]) : null;
}

async function ensureCsrf(): Promise<string> {
  let token = getCookie("lh_csrf");
  if (!token) {
    await fetch("/api/auth/csrf", { credentials: "same-origin" });
    token = getCookie("lh_csrf");
  }
  return token ?? "";
}

function messageFrom(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (d && typeof d === "object" && "message" in d) return String((d as { message: unknown }).message);
    if (Array.isArray(d) && d.length) {
      return d
        .map((e: { msg?: string; loc?: string[] }) => {
          const field = e.loc?.slice(-1)[0];
          return field ? `${field}: ${e.msg}` : e.msg;
        })
        .join("; ");
    }
  }
  if (status === 413) return "Die Datei ist zu groß.";
  if (status >= 500) return "Serverfehler. Bitte später erneut versuchen.";
  return `Fehler ${status}`;
}

export async function api<T = unknown>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {};
  let body: BodyInit | undefined;
  if (options.body instanceof FormData) {
    body = options.body;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  if (method !== "GET") headers["X-CSRF-Token"] = await ensureCsrf();

  let res: Response;
  try {
    res = await fetch(path, { method, headers, body, credentials: "same-origin" });
  } catch {
    throw new ApiError(0, "Keine Verbindung zum Server.");
  }
  if (res.status === 204) return undefined as T;
  const data = res.headers.get("content-type")?.includes("application/json") ? await res.json() : null;
  if (!res.ok) {
    if (res.status === 403 && typeof data?.detail === "string" && data.detail.startsWith("CSRF")) {
      // CSRF-Token erneuern und einmal wiederholen
      await fetch("/api/auth/csrf", { credentials: "same-origin" });
      if (!(options as { _retry?: boolean })._retry) return api<T>(path, { ...options, _retry: true } as typeof options);
    }
    throw new ApiError(res.status, messageFrom(data, res.status), data);
  }
  return data as T;
}

// ---------------------------------------------------------------- Typen
export type CompanyRole = "admin" | "projektleiter" | "monteur" | "leser";

export interface Me {
  id: string;
  email: string;
  name: string;
  role: CompanyRole;
  is_superadmin: boolean;
  company_id: string | null;
  company_name: string | null;
  totp_enabled: boolean;
  permissions: string[];
}

export interface ProjectSummary {
  id: string;
  name: string;
  number: string;
  customer: string;
  city: string;
  status: string;
  my_role: string;
  distribution_count: number;
  updated_at: string | null;
}

export const ROLE_LABELS: Record<string, string> = {
  admin: "Firmen-Admin",
  projektleiter: "Projektleiter",
  monteur: "Monteur/Prüfer",
  leser: "Leser",
};

export const STATUS_LABELS: Record<string, string> = {
  angebot: "Angebot",
  in_arbeit: "In Arbeit",
  abgeschlossen: "Abgeschlossen",
  archiviert: "Archiviert",
};

export interface Distribution {
  id: string;
  project_id: string;
  name: string;
  location: string;
  room: string;
  feed: string;
  net_form: string;
  meter_number: string;
  meter_reading: string;
  notes: string;
  updated_at: string | null;
  project_name?: string;
  permissions?: string[];
  next_due?: string;
  open_defects?: number;
  photos?: number;
}

export interface Project extends ProjectSummary {
  company_id: string;
  customer_id: string | null;
  customer_number: string;
  customer_street: string;
  customer_zip: string;
  customer_city: string;
  street: string;
  zip_code: string;
  notes: string;
  permissions: string[];
  distributions: Distribution[];
}

export interface Member {
  user_id: string;
  email: string;
  name: string;
  role: string;
  company_role: string;
}

export interface UserAdmin {
  id: string;
  email: string;
  name: string;
  role: CompanyRole;
  active?: boolean;
  totp_enabled?: boolean;
  last_login_at?: string | null;
  setup_link?: string | null;
}

export interface Company {
  id: string;
  name: string;
  street: string;
  zip_code: string;
  city: string;
  phone: string;
  fax: string;
  email: string;
  website: string;
  active: boolean;
  has_logo: boolean;
  user_count?: number;
  project_count?: number;
  admin_setup_link?: string | null;
}

export interface AuditEntry {
  id: number;
  created_at: string;
  user_email: string;
  action: string;
  entity_type: string;
  entity_id: string;
  details: Record<string, unknown>;
  ip: string;
}

export const NET_FORMS = ["TN-C", "TN-S", "TN-C-S", "TT", "IT"];

export const PROJECT_ROLE_OPTIONS = [
  { value: "leser", label: "Leser" },
  { value: "monteur", label: "Monteur/Prüfer" },
  { value: "projektleiter", label: "Projektleiter" },
];

export const COMPANY_ROLE_OPTIONS = [
  { value: "leser", label: "Leser" },
  { value: "monteur", label: "Monteur/Prüfer" },
  { value: "projektleiter", label: "Projektleiter" },
  { value: "admin", label: "Firmen-Admin" },
];

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : "Unbekannter Fehler";
}

/** "2030-03" → "03/2030" (Prüftermine nur mit Monat und Jahr). */
export function monthYear(v: string | null | undefined): string {
  if (!v) return "";
  const m = /^(\d{4})-(\d{2})/.exec(v);
  return m ? `${m[2]}/${m[1]}` : v;
}

/** Liegt der Monat "YYYY-MM" vor dem aktuellen Monat? */
export function isOverdue(v: string | null | undefined): boolean {
  if (!v) return false;
  const now = new Date();
  const cur = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  return v.slice(0, 7) < cur;
}

export interface Photo {
  id: string;
  distribution_id: string;
  circuit_id: string | null;
  circuit_label: string;
  caption: string;
  width: number;
  height: number;
  size: number;
  in_report: boolean;
  created_by: string;
  created_at: string | null;
  url: string;
  thumb_url: string;
}

export interface Defect {
  id: string;
  distribution_id: string;
  inspection_id: string | null;
  inspection_number: string;
  kind: string;
  location: string;
  text: string;
  status: "offen" | "behoben";
  note: string;
  manual: boolean;
  fixed_at: string | null;
  fixed_by: string | null;
  created_at: string | null;
  created_by: string | null;
}
