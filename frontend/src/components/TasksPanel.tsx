import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, formatDateTime, monthYear } from "../api";
import { LIVE } from "../live";

interface Dashboard {
  drafts: { id: string; number: string; distribution: string; distribution_id: string; project: string;
    updated_at: string | null; pruefer: string }[];
  defects: { distribution_id: string; distribution: string; project: string; project_id: string; open: number }[];
  due: { distribution_id: string; distribution: string; project_id: string; project: string; due: string;
    overdue: boolean; last_number: string }[];
  due_until: string;
}

const LIMIT = 5;

/** Startseite: offene Aufgaben (Protokoll-Entwürfe, offene Mängel, fällige Prüfungen). */
export default function TasksPanel() {
  const { data } = useQuery({ queryKey: ["dashboard"], queryFn: () => api<Dashboard>("/api/dashboard"), ...LIVE });
  if (!data || (!data.drafts.length && !data.defects.length && !data.due.length)) return null;
  const overdue = data.due.filter((x) => x.overdue).length;
  return (
    <section className="tasks">
      <TaskBox title="Protokoll-Entwürfe" count={data.drafts.length}
        items={data.drafts.map((x) => ({
          key: x.id, to: `/protokolle/${x.id}`, main: `${x.distribution} · ${x.number}`,
          sub: [x.project, formatDateTime(x.updated_at), x.pruefer].filter(Boolean).join(" · "),
        }))} />
      <TaskBox title="Offene Mängel" count={data.defects.reduce((n, x) => n + x.open, 0)} warn
        items={data.defects.map((x) => ({
          key: x.distribution_id, to: `/verteilungen/${x.distribution_id}/maengel`, main: x.distribution,
          sub: x.project, badge: String(x.open), badgeClass: "tag tag-warn",
        }))} />
      <TaskBox title={`Fällige Prüfungen bis ${monthYear(data.due_until)}`} count={data.due.length}
        danger={overdue > 0} note={overdue ? `${overdue} überfällig` : undefined}
        items={data.due.map((x) => ({
          key: x.distribution_id, to: `/verteilungen/${x.distribution_id}/protokolle`, main: x.distribution,
          sub: [x.project, x.last_number && `zuletzt ${x.last_number}`].filter(Boolean).join(" · "),
          badge: monthYear(x.due), badgeClass: x.overdue ? "tag tag-danger" : "tag",
        }))} />
    </section>
  );
}

function TaskBox({ title, count, items, warn, danger, note }: {
  title: string;
  count: number;
  warn?: boolean;
  danger?: boolean;
  note?: string;
  items: { key: string; to: string; main: string; sub: string; badge?: string; badgeClass?: string }[];
}) {
  const [all, setAll] = useState(false);
  if (!items.length) return null;
  const shown = all ? items : items.slice(0, LIMIT);
  return (
    <div className={`panel task-box${danger ? " task-danger" : warn ? " task-warn" : ""}`}>
      <h2>
        {title} <span className="task-count">{count}</span>
        {note && <span className="tag tag-danger small"> {note}</span>}
      </h2>
      <ul className="plain-list task-list">
        {shown.map((x) => (
          <li key={x.key}>
            <Link to={x.to} className="task-link">
              <span>
                <strong>{x.main}</strong>
                <span className="muted small"> {x.sub}</span>
              </span>
              {x.badge && <span className={x.badgeClass}>{x.badge}</span>}
            </Link>
          </li>
        ))}
      </ul>
      {items.length > LIMIT && (
        <button className="btn btn-ghost small" onClick={() => setAll(!all)}>
          {all ? "Weniger anzeigen" : `Alle ${items.length} anzeigen`}
        </button>
      )}
    </div>
  );
}
