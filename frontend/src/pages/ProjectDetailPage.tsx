import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  api,
  Distribution,
  errorMessage,
  isOverdue,
  monthYear,
  Member,
  Project,
  PROJECT_ROLE_OPTIONS,
  ROLE_LABELS,
  STATUS_LABELS,
  UserAdmin,
} from "../api";
import DistributionFormModal, { EMPTY_DISTRIBUTION } from "../components/DistributionForm";
import { ErrorBox, SelectField } from "../components/Form";
import Modal, { ConfirmModal } from "../components/Modal";
import ProjectFormModal from "../components/ProjectForm";
import { LIVE } from "../live";
import { LabelButton } from "../components/LabelButton";

function MembersSection({ project }: { project: Project }) {
  const qc = useQueryClient();
  const canManage = project.permissions.includes("project.members");
  const members = useQuery({
    queryKey: ["members", project.id],
    queryFn: () => api<Member[]>(`/api/projects/${project.id}/members`),
  });
  const users = useQuery({
    queryKey: ["assignable", project.id],
    queryFn: () => api<UserAdmin[]>(`/api/projects/${project.id}/assignable-users`),
    enabled: canManage,
  });
  const [adding, setAdding] = useState(false);
  const [userId, setUserId] = useState("");
  const [role, setRole] = useState("monteur");
  const [error, setError] = useState<string | null>(null);

  const reload = () => qc.invalidateQueries({ queryKey: ["members", project.id] });
  const memberIds = new Set(members.data?.map((m) => m.user_id));
  const candidates = (users.data ?? []).filter((u) => !memberIds.has(u.id) && u.active !== false);

  async function setMemberRole(uid: string, r: string) {
    setError(null);
    try {
      await api(`/api/projects/${project.id}/members`, { method: "PUT", body: { user_id: uid, role: r } });
      await reload();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Projektmitglieder</h2>
        {canManage && candidates.length > 0 && (
          <button
            className="btn"
            onClick={() => {
              setUserId(candidates[0]?.id ?? "");
              setAdding(true);
            }}
          >
            + Mitglied
          </button>
        )}
      </div>
      <p className="muted small">
        Firmen-Admins und Projektleiter sehen alle Projekte der Firma. Monteure und Leser nur Projekte, denen sie hier
        zugewiesen sind.
      </p>
      <ErrorBox error={error} />
      {members.data?.length === 0 && <p className="muted">Keine Mitglieder zugewiesen.</p>}
      <ul className="list">
        {members.data?.map((m) => (
          <li key={m.user_id} className="list-row">
            <div className="list-main">
              <strong>{m.name || m.email}</strong>
              <span className="muted small">
                {m.email} · Firmenrolle: {ROLE_LABELS[m.company_role]}
              </span>
            </div>
            {canManage ? (
              <div className="list-actions">
                <select value={m.role} onChange={(e) => setMemberRole(m.user_id, e.target.value)} aria-label="Projektrolle">
                  {PROJECT_ROLE_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
                <button
                  className="btn btn-ghost"
                  aria-label="Entfernen"
                  onClick={async () => {
                    try {
                      await api(`/api/projects/${project.id}/members/${m.user_id}`, { method: "DELETE" });
                      await reload();
                    } catch (e) {
                      setError(errorMessage(e));
                    }
                  }}
                >
                  Entfernen
                </button>
              </div>
            ) : (
              <span className="tag">{ROLE_LABELS[m.role]}</span>
            )}
          </li>
        ))}
      </ul>
      {adding && (
        <Modal
          title="Mitglied hinzufügen"
          onClose={() => setAdding(false)}
          footer={
            <>
              <button className="btn" onClick={() => setAdding(false)}>
                Abbrechen
              </button>
              <button
                className="btn btn-primary"
                disabled={!userId}
                onClick={async () => {
                  await setMemberRole(userId, role);
                  setAdding(false);
                }}
              >
                Hinzufügen
              </button>
            </>
          }
        >
          <SelectField
            label="Nutzer"
            value={userId}
            onChange={(e) => setUserId(e.target.value)}
            options={candidates.map((u) => ({ value: u.id, label: `${u.name || u.email} (${ROLE_LABELS[u.role]})` }))}
          />
          <SelectField label="Rolle im Projekt" value={role} onChange={(e) => setRole(e.target.value)} options={PROJECT_ROLE_OPTIONS} />
        </Modal>
      )}
    </section>
  );
}

export default function ProjectDetailPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [creatingUv, setCreatingUv] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const { data: p, isLoading, error } = useQuery({
    queryKey: ["project", id],
    queryFn: () => api<Project>(`/api/projects/${id}`),
    ...LIVE,
  });

  if (isLoading) return <p>Lade …</p>;
  if (error || !p) return <div className="alert alert-error">{(error as Error)?.message ?? "Nicht gefunden"}</div>;

  const can = (perm: string) => p.permissions.includes(perm);
  const reload = async () => {
    await qc.invalidateQueries({ queryKey: ["project", id] });
    await qc.invalidateQueries({ queryKey: ["projects"] });
  };
  const addr = (s: string, z: string, c: string) => [s, [z, c].filter(Boolean).join(" ")].filter(Boolean).join(", ");

  return (
    <div>
      <nav className="breadcrumb">
        <Link to="/">Projekte</Link> <span>›</span> <span>{p.name}</span>
      </nav>
      <div className="page-head">
        <div>
          <h1>
            {p.number && <span className="tag tag-lg">{p.number}</span>} {p.name}
          </h1>
          <span className={`status status-${p.status}`}>{STATUS_LABELS[p.status]}</span>{" "}
          <span className="muted small">Deine Rolle: {ROLE_LABELS[p.my_role]}</span>
        </div>
        <div className="btn-row">
          {can("pdf.export") && p.distributions.length > 0 && (
            <DocumentsButton projectId={p.id} />
          )}
          {can("project.edit") && (
            <a className="btn" href={`/api/projects/${p.id}/export`} download
              title="Projekt mit allen Verteilungen, Legenden, Protokollen und Plandateien als ZIP sichern">
              Exportieren
            </a>
          )}
          {can("project.edit") && (
            <button className="btn" onClick={() => setEditing(true)}>
              Bearbeiten
            </button>
          )}
          {can("project.delete") && (
            <button className="btn btn-danger-outline" onClick={() => setDeleting(true)}>
              Löschen
            </button>
          )}
        </div>
      </div>

      <section className="panel">
        <dl className="kv">
          <dt>Kunde</dt>
          <dd>
            {p.customer || "—"}
            {p.customer_number && <span className="muted"> · Kunden-Nr. {p.customer_number}</span>}
            {addr(p.customer_street, p.customer_zip, p.customer_city) && (
              <div className="muted small">{addr(p.customer_street, p.customer_zip, p.customer_city)}</div>
            )}
          </dd>
          <dt>Objekt</dt>
          <dd>{addr(p.street, p.zip_code, p.city) || "—"}</dd>
          {p.notes && (
            <>
              <dt>Notizen</dt>
              <dd className="pre">{p.notes}</dd>
            </>
          )}
        </dl>
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Verteilungen</h2>
          <div className="btn-row">
            {can("pdf.export") && p.distributions.length > 0 && (
              <LabelButton projectId={p.id} label="QR-Aufkleber (alle)" />
            )}
            {can("import.run") && (
              <Link className="btn" to={`/projekte/${p.id}/import`}>
                Verteilerplan importieren
              </Link>
            )}
            {can("distribution.edit") && (
              <button className="btn btn-primary" onClick={() => setCreatingUv(true)}>
                + Neue Verteilung
              </button>
            )}
          </div>
        </div>
        {p.distributions.length === 0 && (
          <div className="empty">Noch keine Verteilung angelegt – manuell oder per StriePlan-Import.</div>
        )}
        <div className="card-list">
          {p.distributions.map((d) => (
            <Link key={d.id} to={`/verteilungen/${d.id}`} className="card card-link">
              <div className="card-title">{d.name}</div>
              <div className="card-meta">{[d.location, d.room].filter(Boolean).join(" · ") || "—"}</div>
              <div className="card-foot">
                <span className="tag">{d.net_form}</span>
                {d.feed && <span className="muted">Einspeisung: {d.feed}</span>}
                {d.next_due && (
                  <span className={isOverdue(d.next_due) ? "tag tag-danger" : "tag"} title="Nächste Prüfung">
                    Prüfung {monthYear(d.next_due)}
                  </span>
                )}
                {!!d.open_defects && <span className="tag tag-warn">{d.open_defects} Mängel</span>}
              </div>
            </Link>
          ))}
        </div>
      </section>

      <MembersSection project={p} />

      {editing && (
        <ProjectFormModal
          title="Projekt bearbeiten"
          companyId={p.company_id}
          initial={{
            name: p.name,
            number: p.number,
            customer_id: p.customer_id,
            customer_number: p.customer_number,
            customer: p.customer,
            customer_street: p.customer_street,
            customer_zip: p.customer_zip,
            customer_city: p.customer_city,
            street: p.street,
            zip_code: p.zip_code,
            city: p.city,
            status: p.status,
            notes: p.notes,
          }}
          onClose={() => setEditing(false)}
          onSubmit={async (v) => {
            await api(`/api/projects/${p.id}`, { method: "PATCH", body: v });
            await reload();
            setEditing(false);
          }}
        />
      )}
      {creatingUv && (
        <DistributionFormModal
          title="Neue Verteilung"
          initial={EMPTY_DISTRIBUTION}
          onClose={() => setCreatingUv(false)}
          onSubmit={async (v) => {
            const d = await api<Distribution>(`/api/projects/${p.id}/distributions`, { method: "POST", body: v });
            await reload();
            navigate(`/verteilungen/${d.id}`);
          }}
        />
      )}
      {deleting && (
        <ConfirmModal
          title="Projekt löschen?"
          text={`„${p.name}“ mit allen Verteilungen, Legenden und Messprotokollen wird endgültig gelöscht.`}
          error={deleteError}
          onClose={() => setDeleting(false)}
          onConfirm={async () => {
            try {
              await api(`/api/projects/${p.id}`, { method: "DELETE" });
              await qc.invalidateQueries({ queryKey: ["projects"] });
              navigate("/");
            } catch (e) {
              setDeleteError(errorMessage(e));
            }
          }}
        />
      )}
    </div>
  );
}

/** Sammel-Export: alle Legenden und Protokolle des Projekts als ZIP oder ein PDF. */
function DocumentsButton({ projectId }: { projectId: string }) {
  const [open, setOpen] = useState(false);
  const [format, setFormat] = useState("zip");
  const [protocols, setProtocols] = useState("latest");
  const [defects, setDefects] = useState(true);
  const href = `/api/projects/${projectId}/documents?${new URLSearchParams({ format, protocols, defects: String(defects) })}`;
  return (
    <>
      <button className="btn" onClick={() => setOpen(true)} title="Alle Legenden und Protokolle auf einmal herunterladen">
        Dokumente
      </button>
      {open && (
        <Modal title="Alle Dokumente herunterladen" onClose={() => setOpen(false)}
          footer={
            <>
              <button className="btn btn-ghost" onClick={() => setOpen(false)}>Schließen</button>
              <a className="btn btn-primary" href={href} {...(format === "pdf" ? { target: "_blank", rel: "noopener" } : { download: true })}>
                {format === "zip" ? "ZIP herunterladen" : "PDF öffnen"}
              </a>
            </>
          }>
          <SelectField label="Format" value={format} onChange={(e) => setFormat(e.target.value)}
            options={[
              { value: "zip", label: "ZIP – je Verteilung ein Ordner mit einzelnen PDFs" },
              { value: "pdf", label: "Ein PDF mit allen Dokumenten" },
            ]} />
          <SelectField label="Prüfprotokolle" value={protocols} onChange={(e) => setProtocols(e.target.value)}
            options={[
              { value: "latest", label: "Jeweils das zuletzt abgeschlossene" },
              { value: "all", label: "Alle abgeschlossenen" },
              { value: "none", label: "Keine (nur Legenden)" },
            ]} />
          <label className="checkbox">
            <input type="checkbox" checked={defects} onChange={(e) => setDefects(e.target.checked)} />
            Mängellisten beilegen (nur Verteilungen mit Mängeln)
          </label>
          <p className="muted small">Bei vielen Verteilungen kann die Erstellung einige Sekunden dauern.</p>
        </Modal>
      )}
    </>
  );
}
