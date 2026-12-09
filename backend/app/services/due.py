"""Prüffristen: nächster Prüftermin (Monat/Jahr) je Verteilung, Vorbelegung und monatliche Erinnerung."""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Company, Distribution, Inspection, Project

log = logging.getLogger("legendenhelper.due")

DEFAULT_INTERVAL = 48  # Monate (z. B. ortsfeste Anlagen nach DGUV V3: 4 Jahre)
_YM = re.compile(r"^(\d{4})-(\d{2})(?:-\d{2})?$")
_MY = re.compile(r"^(\d{1,2})\s*[./-]\s*(\d{4})$")


def normalize_month(v: str | None) -> str:
    """„2030-03“, „2030-03-15“, „03/2030“, „3.2030“ → „2030-03“; leer bleibt leer. Wirft ValueError."""
    v = str(v or "").strip()
    if not v:
        return ""
    m = _YM.match(v)
    y, mo = (int(m.group(1)), int(m.group(2))) if m else (None, None)
    if not m:
        m2 = _MY.match(v)
        if not m2:
            raise ValueError("Nächster Prüftermin: bitte Monat und Jahr angeben (z. B. 03/2030).")
        mo, y = int(m2.group(1)), int(m2.group(2))
    if not (1 <= mo <= 12 and 2000 <= y <= 2200):
        raise ValueError("Nächster Prüftermin: ungültiger Monat.")
    return f"{y:04d}-{mo:02d}"


def add_months(d: date, months: int) -> str:
    m = d.month - 1 + months
    return f"{d.year + m // 12:04d}-{m % 12 + 1:02d}"


def this_month(today: date | None = None) -> str:
    t = today or date.today()
    return f"{t.year:04d}-{t.month:02d}"


def reminder_settings(company: Company | None) -> dict:
    r = dict((company.settings or {}).get("reminders") or {}) if company else {}
    return {
        "interval_months": int(r.get("interval_months") or DEFAULT_INTERVAL),
        "enabled": bool(r.get("enabled")),
        "recipients": [x for x in (r.get("recipients") or []) if isinstance(x, str)],
        "lead_months": int(r.get("lead_months") if r.get("lead_months") is not None else 1),
    }


def next_due_map(db: Session, dist_ids: list) -> dict:
    """Verteilung → (nächster Termin „JJJJ-MM“, Protokoll-Nr.) aus dem zuletzt abgeschlossenen Protokoll."""
    if not dist_ids:
        return {}
    out: dict = {}
    rows = db.execute(select(Inspection.distribution_id, Inspection.header, Inspection.number, Inspection.closed_at)
                      .where(Inspection.distribution_id.in_(dist_ids), Inspection.status == "abgeschlossen")
                      .order_by(Inspection.closed_at))
    for did, header, number, _closed in rows:
        try:
            nd = normalize_month((header or {}).get("naechster_termin"))
        except ValueError:
            nd = ""
        out[did] = (nd, number)  # spätere überschreiben frühere
    return {k: v for k, v in out.items() if v[0]}


def due_items(db: Session, dists: list[Distribution], projects: dict, until: str) -> list[dict]:
    """Fällige oder bald fällige Prüfungen (Termin ≤ ``until``), überfällige zuerst."""
    m = next_due_map(db, [d.id for d in dists])
    now = this_month()
    out = []
    for d in dists:
        if d.id not in m:
            continue
        due, number = m[d.id]
        if due > until:
            continue
        p = projects.get(d.project_id)
        out.append({"distribution_id": str(d.id), "distribution": d.name, "project_id": str(d.project_id),
                    "project": p.name if p else "", "due": due, "overdue": due < now, "last_number": number})
    out.sort(key=lambda x: (x["due"], x["project"], x["distribution"]))
    return out


# ---------------------------------------------------------------- Erinnerung per E-Mail
def send_due_reminders(db: Session, today: date | None = None) -> int:
    """Einmal im Monat je Firma: Liste der fälligen Prüfungen an die eingestellten Empfänger. Liefert Anzahl Mails."""
    from ..config import get_settings
    from .mail import mail_enabled, send_mail
    from .pdf import month_year

    if not mail_enabled():
        return 0
    month = this_month(today)
    sent = 0
    for company in db.scalars(select(Company).where(Company.active.is_(True))):
        cfg = reminder_settings(company)
        if not cfg["enabled"] or not cfg["recipients"] or (company.settings or {}).get("reminders_sent") == month:
            continue
        t = today or date.today()
        until = add_months(date(t.year, t.month, 1), cfg["lead_months"])
        projects = {p.id: p for p in db.scalars(select(Project).where(Project.company_id == company.id))}
        dists = list(db.scalars(select(Distribution).where(Distribution.company_id == company.id)))
        items = due_items(db, dists, projects, until)
        if items:
            base = get_settings().public_base_url.rstrip("/")
            lines = [f"- {month_year(i['due'])}{' (überfällig)' if i['overdue'] else ''}: {i['project']} – "
                     f"{i['distribution']}\n  {base}/verteilungen/{i['distribution_id']}" for i in items]
            body = ("Guten Tag,\n\nfolgende Prüfungen sind fällig oder werden in Kürze fällig:\n\n" + "\n".join(lines)
                    + "\n\nDiese Erinnerung kommt einmal im Monat. Einstellbar unter Verwaltung → Firmendaten → "
                      "Prüffristen.\n\nLegendenHelper\n")
            if not send_mail(", ".join(cfg["recipients"]), f"Fällige Prüfungen ({len(items)}) – {company.name}", body):
                continue  # beim nächsten Durchlauf erneut versuchen
            sent += 1
        company.settings = {**(company.settings or {}), "reminders_sent": month}
        db.commit()
    return sent


def start_reminder_thread() -> None:
    """Prüft alle 6 Stunden, ob die monatliche Erinnerung fällig ist (nach Neustart sofort)."""
    from ..db import SessionLocal, set_tenant

    def loop() -> None:
        time.sleep(60)
        while True:
            try:
                with SessionLocal() as db:
                    set_tenant(db, None, bypass=True)
                    send_due_reminders(db)
            except Exception:  # noqa: BLE001
                log.exception("Prüffristen-Erinnerung fehlgeschlagen")
            time.sleep(6 * 3600)

    threading.Thread(target=loop, name="due-reminders", daemon=True).start()
