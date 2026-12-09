"""PDF-Export: Legende einer Verteilung und Prüfprotokoll."""
from __future__ import annotations

import re
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm
from ..core.ratelimit import RateLimiter
from ..core.types import Email
from ..db import get_db
from ..models import Circuit, Company, Customer, Distribution, Inspection, Project, Rail, User
from ..services import pdf
from ..services.audit import audit
from ..services.mail import Attachment, MailError, mail_enabled, send_document_mail
from ..services.files import company_template_dir
from .deps import current_user, load_distribution
from .protocol import _load as load_inspection
from .protocol import inspection_full

router = APIRouter(prefix="/api", tags=["export"])


def _company_info(c: Company | None) -> pdf.CompanyInfo:
    if not c:
        return pdf.CompanyInfo(name="")
    logo = None
    if c.logo_path:
        p = company_template_dir(c.id) / "logo.png"
        if p.exists():
            logo = p.read_bytes()
    zip_city = " ".join(x for x in (c.zip_code, c.city) if x)
    return pdf.CompanyInfo(name=c.name, street=c.street, zip_city=zip_city, logo=logo)


def _addr(street: str, zip_code: str, city: str) -> list[str]:
    return [x for x in (street, " ".join(y for y in (zip_code, city) if y)) if x]


def _filename(*parts: str, ext: str = ".pdf") -> str:
    base = "_".join(re.sub(r"[^\w.\-]+", "-", p).strip("-") for p in parts if p) or "export"
    return base[:120] + ext


_TRANSLIT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def content_disposition(filename: str, download: bool) -> str:
    ascii_name = filename.translate(_TRANSLIT).encode("ascii", "ignore").decode() or "export"
    disp = "attachment" if download else "inline"
    return f"{disp}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _pdf_response(data: bytes, filename: str, download: bool) -> Response:
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": content_disposition(filename, download),
        "Cache-Control": "no-store",
    })


def _legend_rows(db: Session, d: Distribution) -> list[dict]:
    rails = {r.id: r.position for r in db.scalars(select(Rail).where(Rail.distribution_id == d.id))}
    circuits = list(db.scalars(select(Circuit).where(Circuit.distribution_id == d.id, Circuit.hidden.is_(False))))
    circuits.sort(key=lambda c: (rails.get(c.rail_id, 1_000_000), c.position))
    rows = []
    for c in circuits:
        bez = c.description + (f" ({c.room})" if c.room and c.room not in c.description else "")
        if c.device_type == "RCD":
            typ = " ".join(x for x in (c.rcd_type and f"Typ {c.rcd_type}", c.rcd_residual_ma and f"{c.rcd_residual_ma}mA") if x)
        elif c.device_type == "RCBO":
            typ = " ".join(x for x in (c.characteristic, c.rcd_residual_ma and f"{c.rcd_residual_ma}mA") if x)
        else:
            typ = c.characteristic
        rows.append({"fi": c.rcd_ref, "f": c.bmk, "bez": bez.strip(), "pol": c.poles, "typ": typ,
                     "max_a": (c.rated_current or "").removesuffix("A").strip()})
    return rows


def _legend_document(db: Session, d: Distribution, p: Project) -> tuple[bytes, str, int]:
    data = pdf.LegendData(
        company=_company_info(db.get(Company, d.company_id)),
        objekt=p.name, objekt_adresse=_addr(p.street, p.zip_code, p.city),
        ag=p.customer, ag_adresse=_addr(p.customer_street, p.customer_zip, p.customer_city),
        uv=d.name, proj_nr=p.number, zaehler_nr=d.meter_number, zaehlerstand=d.meter_reading,
        standort=d.location, raum=d.room, monteur=d.legend_installer, datum=pdf._ddmmyyyy(d.legend_date),
        bemerkung=d.notes or "", rows=_legend_rows(db, d),
    )
    return pdf.render_legend(data), _filename("Legende", p.number, d.name), len(data.rows)


@router.get("/distributions/{distribution_id}/legend.pdf")
def legend_pdf(distribution_id: uuid.UUID, download: bool = False, user: User = Depends(current_user),
               db: Session = Depends(get_db)) -> Response:
    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.PDF_EXPORT)
    out, filename, n = _legend_document(db, d, acc.project)
    audit(db, "export.legend_pdf", user=user, company_id=d.company_id, entity_type="distribution", entity_id=d.id,
          details={"rows": n})
    db.commit()
    return _pdf_response(out, filename, download)


def _art(c: dict) -> str:
    dev, ch = c.get("device_type", ""), c.get("characteristic", "")
    if dev not in ("LS", "RCBO", "NH", "D0") or ch.upper().startswith(dev.upper()):
        dev = ""  # „D02“ statt „D0 D02“
    return " ".join(x for x in (dev, ch) if x)


def _v(row: dict, key: str) -> str:
    return row["values"].get(key) or row["derived"].get(key) or ""


def _protocol_document(db: Session, insp: Inspection, d: Distribution, acc) -> tuple[bytes, str]:
    full = inspection_full(db, insp, d, acc)
    rows = []
    for i, r in enumerate(full["rows"], start=1):
        c = r["circuit"]
        is_rcd = c.get("device_type") in ("RCD", "RCBO")
        # abweichende Absicherung fürs Protokoll (z. B. Vorsicherung vor dem Hauptschalter); nicht für reine RCDs
        override = "" if c.get("device_type") == "RCD" else (c.get("protocol_rated_current") or "").strip()
        rows.append({
            "nr": str(i),
            "ziel": " ".join(x for x in (c.get("bmk", ""), c.get("description", "")) if x),
            "typ": c.get("cable_type", ""),
            "leiter": c.get("cable_cross_section", ""),
            "art": _art(c) if not override else (c.get("protocol_characteristic") or "gG"),
            "in": ((override or c.get("rated_current") or "").upper().removesuffix("A").strip()),
            "ik_lpe": _v(r, "ik_lpe"), "ik_ln": _v(r, "ik_ln"),
            "riso_wo": _v(r, "riso_wo"), "riso_w": _v(r, "riso_w"),
            "rcd_inart": "/".join(x for x in ((c.get("rated_current") or "").removesuffix("A").strip(), c.get("rcd_type", ""))
                                  if x) if is_rcd else "",
            "rcd_in": r["values"].get("rcd_in") or ((c.get("rcd_residual_ma") or "").lower().removesuffix("ma").strip() if is_rcd else ""),
            "rcd_imess": _v(r, "rcd_imess"), "rcd_ta": _v(r, "rcd_ta"), "rcd_ul": _v(r, "rcd_ul"),
            "fehler": "",
        })
    company = db.get(Company, d.company_id)
    data = pdf.ProtocolData(company=_company_info(company), number=insp.number, header=full["header"], uv=d.name,
                            rows=rows, signatures=insp.signatures or {}, closed=insp.status == "abgeschlossen",
                            photos=_report_photos(db, d))
    return pdf.render_protocol(data), _filename("Pruefprotokoll", insp.number, d.name)


def _report_photos(db: Session, d: Distribution) -> list[tuple[bytes, str]]:
    """Fotos der Verteilung, die ins Protokoll sollen (Anlage „Fotodokumentation“)."""
    from ..services.photos import read_photo
    from .photos import circuit_labels, photos_for

    items = photos_for(db, d.id, report_only=True)
    labels = circuit_labels(db, [p.circuit_id for p in items])
    out = []
    for p in items:
        data = read_photo(p.company_id, p.stored_name)
        if data:
            cap = " – ".join(x for x in (labels.get(p.circuit_id, ""), p.caption) if x) or f"Foto {len(out) + 1}"
            out.append((data, cap))
    return out


@router.get("/inspections/{inspection_id}/protocol.pdf")
def protocol_pdf(inspection_id: uuid.UUID, download: bool = False, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> Response:
    insp, d, acc = load_inspection(db, user, inspection_id)
    acc.require(Perm.PDF_EXPORT)
    out, filename = _protocol_document(db, insp, d, acc)
    audit(db, "export.protocol_pdf", user=user, company_id=d.company_id, entity_type="inspection", entity_id=insp.id,
          details={"number": insp.number})
    db.commit()
    return _pdf_response(out, filename, download)


# ---------------------------------------------------------------- E-Mail-Versand

mail_limiter = RateLimiter(30, 3600)  # je Nutzer und Stunde


class MailIn(BaseModel):
    to: list[Email] = Field(min_length=1, max_length=10)
    cc: list[Email] = Field(default_factory=list, max_length=10)
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field("", max_length=10000)
    copy_to_me: bool = False
    attach_legend: bool = False  # nur beim Prüfprotokoll: Legende zusätzlich anhängen


def _signature(user: User, company: Company | None) -> str:
    lines = [user.name or user.email]
    if company:
        lines.append(company.name)
        addr = ", ".join(x for x in (company.street, " ".join(y for y in (company.zip_code, company.city) if y)) if x)
        lines += [x for x in (addr, company.phone and f"Tel. {company.phone}", company.email, company.website) if x]
    return "\n".join(lines)


def _salutation(db: Session, p: Project) -> tuple[str, str]:
    """(Empfänger-Vorschlag, Anrede) aus dem verknüpften Kunden."""
    cust = db.get(Customer, p.customer_id) if p.customer_id else None
    if cust and cust.company_id == p.company_id:
        return cust.email, f"Guten Tag {cust.contact}," if cust.contact else "Sehr geehrte Damen und Herren,"
    return "", "Sehr geehrte Damen und Herren,"


def _mail_defaults(db: Session, user: User, p: Project, company: Company | None, subject: str, what: str) -> dict:
    to, hello = _salutation(db, p)
    objekt = f" für das Objekt „{p.name}“" if p.name else ""
    body = f"{hello}\n\nanbei erhalten Sie {what}{objekt}.\n\nMit freundlichen Grüßen\n{_signature(user, company)}\n"
    return {"enabled": mail_enabled(), "to": [to] if to else [], "subject": subject, "message": body,
            "reply_to": user.email, "from_name": company.name if company else ""}


def _send(db: Session, user: User, company: Company | None, data: MailIn, attachments: list[Attachment],
          action: str, entity_type: str, entity_id: uuid.UUID) -> dict:
    key = str(user.id)
    if mail_limiter.is_blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Zu viele E-Mails. Bitte in {mail_limiter.retry_after(key) // 60 + 1} Minuten erneut versuchen.")
    cc = [x for x in dict.fromkeys(data.cc + ([user.email] if data.copy_to_me else [])) if x not in data.to]
    try:
        send_document_mail(to=list(dict.fromkeys(data.to)), cc=cc, subject=data.subject.strip(), body=data.message,
                           attachments=attachments, sender_name=company.name if company else "", reply_to=user.email)
    except MailError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE if not mail_enabled() else status.HTTP_502_BAD_GATEWAY,
                            str(e)) from e
    mail_limiter.hit(key)
    audit(db, action, user=user, company_id=company.id if company else None, entity_type=entity_type,
          entity_id=entity_id, details={"to": data.to, "cc": cc, "subject": data.subject,
                                        "attachments": [a.filename for a in attachments]})
    db.commit()
    return {"sent": True, "to": data.to, "cc": cc, "attachments": [a.filename for a in attachments]}


@router.get("/distributions/{distribution_id}/legend/mail")
def legend_mail_defaults(distribution_id: uuid.UUID, user: User = Depends(current_user),
                         db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.PDF_EXPORT)
    p: Project = acc.project
    subject = " – ".join(x for x in (f"Legende {d.name}", p.name) if x)
    out = _mail_defaults(db, user, p, db.get(Company, d.company_id), subject,
                         f"die Legende der Unterverteilung „{d.name}“")
    out["attachments"] = [_filename("Legende", p.number, d.name)]
    return out


@router.post("/distributions/{distribution_id}/legend/mail")
def legend_mail(distribution_id: uuid.UUID, data: MailIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.PDF_EXPORT)
    out, filename, _ = _legend_document(db, d, acc.project)
    return _send(db, user, db.get(Company, d.company_id), data, [Attachment(filename, out)],
                 "export.legend_mail", "distribution", d.id)


@router.get("/inspections/{inspection_id}/protocol/mail")
def protocol_mail_defaults(inspection_id: uuid.UUID, user: User = Depends(current_user),
                           db: Session = Depends(get_db)) -> dict:
    insp, d, acc = load_inspection(db, user, inspection_id)
    acc.require(Perm.PDF_EXPORT)
    p: Project = acc.project
    subject = " – ".join(x for x in (f"Prüfprotokoll {insp.number}", d.name, p.name) if x)
    what = f"das Prüfprotokoll Nr. {insp.number} der Unterverteilung „{d.name}“"
    out = _mail_defaults(db, user, p, db.get(Company, d.company_id), subject, what)
    out["attachments"] = [_filename("Pruefprotokoll", insp.number, d.name)]
    out["legend_attachment"] = _filename("Legende", p.number, d.name)
    out["closed"] = insp.status == "abgeschlossen"
    return out


@router.post("/inspections/{inspection_id}/protocol/mail")
def protocol_mail(inspection_id: uuid.UUID, data: MailIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)) -> dict:
    insp, d, acc = load_inspection(db, user, inspection_id)
    acc.require(Perm.PDF_EXPORT)
    out, filename = _protocol_document(db, insp, d, acc)
    attachments = [Attachment(filename, out)]
    if data.attach_legend:
        leg, leg_name, _ = _legend_document(db, d, acc.project)
        attachments.append(Attachment(leg_name, leg))
    return _send(db, user, db.get(Company, d.company_id), data, attachments,
                 "export.protocol_mail", "inspection", insp.id)
