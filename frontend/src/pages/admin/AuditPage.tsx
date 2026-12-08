import { useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { api, AuditEntry, formatDateTime } from "../../api";
import { useCompanyContext } from "../../companyContext";

const PAGE = 100;

const ACTION_LABELS: Record<string, string> = {
  "auth.login": "Anmeldung",
  "auth.login_failed": "Anmeldung fehlgeschlagen",
  "auth.logout": "Abmeldung",
  "auth.mfa_failed": "2FA-Code falsch",
  "auth.mfa_enabled": "2FA aktiviert",
  "auth.mfa_disabled": "2FA deaktiviert",
  "auth.password_changed": "Passwort geändert",
  "auth.password_reset": "Passwort zurückgesetzt",
  "auth.password_reset_requested": "Passwort-Reset angefordert",
  "company.created": "Firma angelegt",
  "company.updated": "Firmendaten geändert",
  "company.logo_uploaded": "Logo hochgeladen",
  "company.logo_deleted": "Logo entfernt",
  "user.created": "Nutzer angelegt",
  "user.updated": "Nutzer geändert",
  "user.reset_link_created": "Passwort-Link erzeugt",
  "project.created": "Projekt angelegt",
  "project.updated": "Projekt geändert",
  "project.deleted": "Projekt gelöscht",
  "project.member_set": "Projektrolle gesetzt",
  "project.member_removed": "Projektmitglied entfernt",
  "distribution.created": "Verteilung angelegt",
  "distribution.updated": "Verteilung geändert",
  "distribution.deleted": "Verteilung gelöscht",
};

export default function AuditPage() {
  const { query } = useCompanyContext();
  const [filter, setFilter] = useState("");
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: ["audit", query],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      api<AuditEntry[]>(`/api/audit?limit=${PAGE}&offset=${pageParam}${query ? "&" + query : ""}`),
    getNextPageParam: (last, all) => (last.length === PAGE ? all.length * PAGE : undefined),
  });
  const rows = (data?.pages.flat() ?? []).filter((a) => {
    const q = filter.toLowerCase();
    return !q || [a.action, ACTION_LABELS[a.action], a.user_email, JSON.stringify(a.details)].some((s) => s?.toLowerCase().includes(q));
  });

  return (
    <div>
      <div className="page-head">
        <h1>Audit-Log</h1>
      </div>
      <div className="toolbar">
        <input type="search" placeholder="Filtern (Aktion, Nutzer, Details) …" value={filter} onChange={(e) => setFilter(e.target.value)} />
      </div>
      <div className="table-wrap">
        <table className="table table-compact">
          <thead>
            <tr>
              <th>Zeit</th>
              <th>Nutzer</th>
              <th>Aktion</th>
              <th>Details</th>
              <th>IP</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((a) => (
              <tr key={a.id} className={a.action.endsWith("failed") ? "row-warn" : ""}>
                <td data-label="Zeit">{formatDateTime(a.created_at)}</td>
                <td data-label="Nutzer">{a.user_email || "—"}</td>
                <td data-label="Aktion">{ACTION_LABELS[a.action] ?? a.action}</td>
                <td data-label="Details" className="small">
                  {Object.entries(a.details)
                    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`)
                    .join(", ")}
                </td>
                <td data-label="IP" className="small">{a.ip}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {hasNextPage && (
        <button className="btn" disabled={isFetchingNextPage} onClick={() => fetchNextPage()}>
          Ältere Einträge laden
        </button>
      )}
    </div>
  );
}
