import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, COMPANY_ROLE_OPTIONS, Company, errorMessage, formatDateTime, ROLE_LABELS, UserAdmin } from "../../api";
import { useAuth } from "../../auth";
import { useCompanyContext } from "../../companyContext";
import CopyLink from "../../components/CopyLink";
import { ErrorBox, Field, SelectField } from "../../components/Form";
import Modal from "../../components/Modal";

function UserModal({
  user,
  query,
  onClose,
  onSaved,
}: {
  user: UserAdmin | null;
  query: string;
  onClose: () => void;
  onSaved: (link?: string | null) => void;
}) {
  const [email, setEmail] = useState(user?.email ?? "");
  const [name, setName] = useState(user?.name ?? "");
  const [role, setRole] = useState<string>(user?.role ?? "monteur");
  const [active, setActive] = useState(user?.active ?? true);
  const [sendInvite, setSendInvite] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (user) {
        await api(`/api/users/${user.id}`, { method: "PATCH", body: { name, role, active } });
        onSaved();
      } else {
        const r = await api<UserAdmin>(`/api/users${query ? "?" + query : ""}`, {
          method: "POST",
          body: { email, name, role, send_invite: sendInvite },
        });
        onSaved(r.setup_link);
      }
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Modal
      title={user ? "Nutzer bearbeiten" : "Nutzer anlegen"}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>
            Abbrechen
          </button>
          <button className="btn btn-primary" form="user-form" disabled={busy}>
            Speichern
          </button>
        </>
      }
    >
      <form id="user-form" onSubmit={submit}>
        <ErrorBox error={error} />
        <Field label="E-Mail" type="email" required disabled={!!user} value={email} onChange={(e) => setEmail(e.target.value)} />
        <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} />
        <SelectField label="Rolle" value={role} onChange={(e) => setRole(e.target.value)} options={COMPANY_ROLE_OPTIONS} />
        {user ? (
          <label className="checkbox">
            <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
            Konto aktiv (deaktivierte Nutzer werden sofort abgemeldet)
          </label>
        ) : (
          <label className="checkbox">
            <input type="checkbox" checked={sendInvite} onChange={(e) => setSendInvite(e.target.checked)} />
            Einladung per E-Mail senden (falls SMTP eingerichtet)
          </label>
        )}
        {!user && <p className="muted small">Der Nutzer vergibt sein Passwort selbst über einen Einladungslink.</p>}
      </form>
    </Modal>
  );
}

export default function UsersPage() {
  const { user: me } = useAuth();
  const { companyId, query } = useCompanyContext();
  const qc = useQueryClient();
  const [editing, setEditing] = useState<UserAdmin | null | "new">(null);
  const [link, setLink] = useState<{ title: string; link: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const company = useQuery({
    queryKey: ["company", companyId],
    queryFn: () => api<Company>(`/api/companies/${companyId}`),
    enabled: !!companyId,
  });
  const users = useQuery({
    queryKey: ["admin-users", companyId],
    queryFn: () => api<UserAdmin[]>(`/api/users${query ? "?" + query : ""}`),
    enabled: !!companyId,
  });

  if (me?.is_superadmin && !companyId) {
    return (
      <div className="empty">
        Bitte zuerst unter <Link to="/verwaltung/firmen">Firmen</Link> eine Firma wählen.
      </div>
    );
  }

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Nutzer</h1>
          {me?.is_superadmin && <span className="muted">{company.data?.name}</span>}
        </div>
        <button className="btn btn-primary" onClick={() => setEditing("new")}>
          + Nutzer anlegen
        </button>
      </div>
      <ErrorBox error={error} />
      {users.isLoading && <p>Lade …</p>}
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>E-Mail</th>
              <th>Rolle</th>
              <th>Status</th>
              <th>Letzter Login</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {users.data?.map((u) => (
              <tr key={u.id} className={u.active ? "" : "row-inactive"}>
                <td data-label="Name">
                  <strong>{u.name || "—"}</strong>
                </td>
                <td data-label="E-Mail">{u.email}</td>
                <td data-label="Rolle">{ROLE_LABELS[u.role]}</td>
                <td data-label="Status">
                  {u.active ? <span className="status status-abgeschlossen">aktiv</span> : <span className="status">deaktiviert</span>}
                  {u.totp_enabled && <span className="tag" title="Zwei-Faktor-Anmeldung aktiv"> 2FA</span>}
                </td>
                <td data-label="Letzter Login">{formatDateTime(u.last_login_at)}</td>
                <td className="td-actions">
                  <button className="btn btn-sm" onClick={() => setEditing(u)}>
                    Bearbeiten
                  </button>
                  <button
                    className="btn btn-sm"
                    title="Link zum Setzen eines neuen Passworts erzeugen"
                    onClick={async () => {
                      setError(null);
                      try {
                        const r = await api<{ link: string }>(`/api/users/${u.id}/reset-link`, { method: "POST" });
                        setLink({ title: `Passwort-Link für ${u.name || u.email}`, link: r.link });
                      } catch (e) {
                        setError(errorMessage(e));
                      }
                    }}
                  >
                    Passwort-Link
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {editing && (
        <UserModal
          user={editing === "new" ? null : editing}
          query={query}
          onClose={() => setEditing(null)}
          onSaved={async (setupLink) => {
            const created = editing === "new";
            setEditing(null);
            await qc.invalidateQueries({ queryKey: ["admin-users", companyId] });
            if (created && setupLink) setLink({ title: "Nutzer angelegt", link: setupLink });
          }}
        />
      )}
      {link && (
        <Modal title={link.title} onClose={() => setLink(null)}>
          <CopyLink
            link={link.link}
            label="Diesen Link an den Nutzer weitergeben. Er ist 2 Stunden gültig und kann nur einmal verwendet werden."
          />
        </Modal>
      )}
    </div>
  );
}
