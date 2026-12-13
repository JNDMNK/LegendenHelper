"""Kalender-Abo (ICS): fällige Prüfungen als ganztägige Termine für Outlook, Google, Apple usw.

Kalender-Apps können sich nicht anmelden. Darum bekommt jede Person einen eigenen, geheimen Link; gespeichert wird
nur dessen Hash. Der Link zeigt dieselben Verteilungen wie die Startseite und lässt sich jederzeit neu erzeugen
(alter Link ungültig) oder abschalten.
"""
from __future__ import annotations

import secrets
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.security import token_hash
from ..db import get_db, set_tenant
from ..models import Distribution, User
from ..services.audit import audit
from .deps import client_ip, current_user
from .overview import _accessible_projects

router = APIRouter(prefix="/api", tags=["kalender"])


def _url(token: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/api/calendar/{token}.ics"


@router.get("/account/calendar")
def calendar_status(user: User = Depends(current_user)) -> dict:
    return {"active": bool(user.calendar_token_hash)}


@router.post("/account/calendar")
def calendar_create(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Neuen Abo-Link erzeugen; ein bisheriger Link wird damit ungültig. Der Link wird nur jetzt angezeigt."""
    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nur für Nutzer einer Firma.")
    token = secrets.token_urlsafe(32)
    user.calendar_token_hash = token_hash(token)
    audit(db, "account.calendar_link", user=user, company_id=user.company_id, entity_type="user", entity_id=user.id,
          ip=client_ip(request))
    db.commit()
    return {"active": True, "url": _url(token)}


@router.delete("/account/calendar")
def calendar_revoke(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    user.calendar_token_hash = None
    audit(db, "account.calendar_revoked", user=user, company_id=user.company_id, entity_type="user",
          entity_id=user.id, ip=client_ip(request))
    db.commit()
    return {"active": False}


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """ICS-Zeilen höchstens 75 Byte; Fortsetzung mit führendem Leerzeichen."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode()
        if len(cur) + len(b) > 73:
            out.append(cur.decode())
            cur = b" "
        cur += b
    out.append(cur.decode())
    return "\r\n".join(out)


def build_ics(items: list[dict], base_url: str, stamp: datetime) -> str:
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LegendenHelper//Prueftermine//DE", "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH", "X-WR-CALNAME:Prüftermine (LegendenHelper)", "X-PUBLISHED-TTL:PT6H",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
    ]
    ts = stamp.strftime("%Y%m%dT%H%M%SZ")
    for it in items:
        y, m = (int(x) for x in it["due"].split("-")[:2])
        start = date(y, m, 1)
        end = date(y, m, 2)  # ganztägig am Monatsersten
        link = f"{base_url}/verteilungen/{it['distribution_id']}"
        desc = f"Wiederholungsprüfung fällig im {m:02d}/{y}\nProjekt: {it['project']}\nVerteilung: {it['distribution']}"
        if it.get("last_number"):
            desc += f"\nLetztes Protokoll: {it['last_number']}"
        desc += f"\n{link}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{it['distribution_id']}-{it['due']}@legendenhelper",
            f"DTSTAMP:{ts}",
            f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
            f"DTEND;VALUE=DATE:{end:%Y%m%d}",
            f"SUMMARY:{_esc('Prüfung fällig: ' + it['distribution'] + ' – ' + it['project'])}",
            f"DESCRIPTION:{_esc(desc)}",
            f"URL:{link}",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"


@router.get("/calendar/{token}.ics", include_in_schema=False)
def calendar_feed(token: str, db: Session = Depends(get_db)) -> Response:
    from ..services.due import due_items

    set_tenant(db, None, bypass=True)
    user = db.scalar(select(User).where(User.calendar_token_hash == token_hash(token))) if len(token) < 100 else None
    if not user or not user.active or not user.company_id or (user.company and not user.company.active):
        set_tenant(db, None, bypass=False)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kalender nicht gefunden.")
    set_tenant(db, user.company_id, bypass=False)
    projects = {p.id: p for p in _accessible_projects(db, user)}
    dists = list(db.scalars(select(Distribution).where(Distribution.project_id.in_(projects)))) if projects else []
    items = due_items(db, dists, projects, "9999-12")
    body = build_ics(items, get_settings().public_base_url.rstrip("/"), datetime.now(UTC))
    return Response(body, media_type="text/calendar; charset=utf-8", headers={
        "Content-Disposition": 'inline; filename="prueftermine.ics"', "Cache-Control": "no-store",
    })
