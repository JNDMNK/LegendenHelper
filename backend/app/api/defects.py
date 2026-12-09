"""Mängelliste: automatisch aus Prüfprotokollen (Grenzwerte, Besichtigung, Freitext) und manuell; Status offen/behoben."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm
from ..db import get_db
from ..models import Company, Defect, Distribution, Inspection, Project, User
from ..services import pdf
from ..services import protocol as proto
from ..services.audit import audit
from ..services.mail import Attachment
from .deps import ProjectAccess, current_user, load_distribution

router = APIRouter(prefix="/api", tags=["maengel"])

_CHECK_LABELS = {sec["key"]: (sec["label"], dict(sec["items"])) for sec in proto.CHECKS}
_FIELD_LABELS = {**{k: (a, b) for k, (a, b) in proto.VALUE_FIELDS.items()},
                 **{k: (a, "") for k, (a, _b) in proto.CHOICE_FIELDS.items()}}


class DefectIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    location: str = Field("", max_length=300)
    inspection_id: uuid.UUID | None = None


class DefectPatch(BaseModel):
    status: str | None = Field(None, pattern="^(offen|behoben)$")
    note: str | None = Field(None, max_length=1000)
    text: str | None = Field(None, min_length=1, max_length=2000)  # nur manuelle Mängel
    location: str | None = Field(None, max_length=300)


# ---------------------------------------------------------------- Abgleich mit den Protokollen
def _measurement_text(row: dict) -> str:
    ev, values = row["evaluation"], {**row["derived"], **row["values"]}
    parts = []
    for key, r in ev.items():
        if key == "_row" or r["status"] != "fail":
            continue
        label, unit = _FIELD_LABELS.get(key, (key, ""))
        if r.get("msg"):
            parts.append(f"{label}: {r['msg']}")
        else:
            val = values.get(key, "")
            parts.append(f"{label} {val}{(' ' + unit) if unit and val else ''} (Grenzwert {r['limit']})".strip())
    if values.get("remark"):
        parts.append(f"Bemerkung: {values['remark']}")
    return "; ".join(parts)


def auto_defects(full: dict) -> dict[str, dict]:
    """source_key → {kind, location, text} aus einem Protokoll (Ausgabe von inspection_full)."""
    iid = full["id"]
    out: dict[str, dict] = {}
    for row in full["rows"]:
        if row["evaluation"]["_row"]["status"] != "fail":
            continue
        c = row["circuit"]
        loc = " ".join(x for x in (c.get("bmk", ""), c.get("description", "")) if x) or "Stromkreis"
        key = f"{iid}:m:{c.get('id') or loc}"
        out[key[:200]] = {"kind": "grenzwert", "location": loc[:300], "text": _measurement_text(row)[:2000]}
    checks = (full["header"] or {}).get("checks") or {}
    for sec, items in checks.items():
        sec_label, labels = _CHECK_LABELS.get(sec, (sec, {}))
        for item, val in items.items():
            if val == "nio":
                out[f"{iid}:c:{sec}:{item}"[:200]] = {
                    "kind": "besichtigung", "location": sec_label[:300],
                    "text": f"{labels.get(item, item)}: nicht in Ordnung"}
    h = full["header"] or {}
    if h.get("ergebnis") == "maengel" and (h.get("maengel") or "").strip():
        out[f"{iid}:h:maengel"] = {"kind": "freitext", "location": "Prüfergebnis", "text": h["maengel"].strip()[:2000]}
    return out


def sync_inspection(db: Session, insp: Inspection, d: Distribution, acc: ProjectAccess, user: User | None) -> None:
    """Automatische Mängel anlegen/aktualisieren; offene, die nicht mehr zutreffen, entfernen (behobene bleiben)."""
    from .protocol import inspection_full

    found = auto_defects(inspection_full(db, insp, d, acc))
    existing = {x.source_key: x for x in db.scalars(select(Defect).where(Defect.inspection_id == insp.id))}
    for key, val in found.items():
        cur = existing.get(key)
        if cur is None:
            db.add(Defect(company_id=d.company_id, distribution_id=d.id, inspection_id=insp.id, source_key=key,
                          created_by_email=user.email if user else "", **val))
        elif (cur.text, cur.location) != (val["text"], val["location"]):
            cur.text, cur.location = val["text"], val["location"]
    for key, cur in existing.items():
        if key not in found and not key.startswith("manual:") and cur.status == "offen":
            db.delete(cur)
    db.flush()


def sync_distribution(db: Session, d: Distribution, acc: ProjectAccess, user: User | None) -> None:
    for insp in db.scalars(select(Inspection).where(Inspection.distribution_id == d.id)):
        sync_inspection(db, insp, d, acc, user)


def defect_out(x: Defect, numbers: dict) -> dict:
    return {
        "id": str(x.id), "distribution_id": str(x.distribution_id),
        "inspection_id": str(x.inspection_id) if x.inspection_id else None,
        "inspection_number": numbers.get(x.inspection_id, ""), "kind": x.kind, "location": x.location,
        "text": x.text, "status": x.status, "note": x.note, "manual": x.source_key.startswith("manual:"),
        "fixed_at": x.fixed_at.isoformat() if x.fixed_at else None, "fixed_by": x.fixed_by_email,
        "created_at": x.created_at.isoformat() if x.created_at else None, "created_by": x.created_by_email,
    }


def _list(db: Session, dist_ids: list) -> list[Defect]:
    if not dist_ids:
        return []
    return list(db.scalars(select(Defect).where(Defect.distribution_id.in_(dist_ids))
                           .order_by(Defect.status.desc(), Defect.created_at)))  # „offen“ vor „behoben“


def _numbers(db: Session, items: list[Defect]) -> dict:
    ids = {x.inspection_id for x in items if x.inspection_id}
    return dict(db.execute(select(Inspection.id, Inspection.number).where(Inspection.id.in_(ids))).all()) if ids else {}


def _load_defect(db: Session, user: User, defect_id: uuid.UUID) -> tuple[Defect, Distribution, ProjectAccess]:
    x = db.get(Defect, defect_id)
    if not x:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mangel nicht gefunden.")
    d, acc = load_distribution(db, user, x.distribution_id)
    return x, d, acc


# ---------------------------------------------------------------- Endpunkte
@router.get("/distributions/{distribution_id}/defects")
def list_defects(distribution_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    sync_distribution(db, d, acc, user)
    db.commit()
    items = _list(db, [d.id])
    nums = _numbers(db, items)
    insps = db.execute(select(Inspection.id, Inspection.number).where(Inspection.distribution_id == d.id)
                       .order_by(Inspection.created_at.desc())).all()
    return {"items": [defect_out(x, nums) for x in items], "permissions": sorted(p.value for p in acc.perms),
            "inspections": [{"id": str(i), "number": n} for i, n in insps],
            "distribution": {"id": str(d.id), "name": d.name, "project_id": str(d.project_id),
                             "project_name": acc.project.name}}


@router.post("/distributions/{distribution_id}/defects", status_code=201)
def create_defect(distribution_id: uuid.UUID, data: DefectIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.MEASUREMENT_EDIT)
    if data.inspection_id:
        insp = db.get(Inspection, data.inspection_id)
        if not insp or insp.distribution_id != d.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Protokoll gehört nicht zu dieser Verteilung.")
    x = Defect(company_id=d.company_id, distribution_id=d.id, inspection_id=data.inspection_id,
               source_key=f"manual:{uuid.uuid4().hex}", kind="manuell", text=data.text.strip(),
               location=data.location.strip(), created_by_email=user.email)
    db.add(x)
    db.commit()
    return defect_out(x, _numbers(db, [x]))


@router.patch("/defects/{defect_id}")
def update_defect(defect_id: uuid.UUID, data: DefectPatch, user: User = Depends(current_user),
                  db: Session = Depends(get_db)) -> dict:
    x, d, acc = _load_defect(db, user, defect_id)
    acc.require(Perm.MEASUREMENT_EDIT)
    manual = x.source_key.startswith("manual:")
    if (data.text is not None or data.location is not None) and not manual:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Automatisch erkannte Mängel werden im Protokoll geändert.")
    if data.text is not None:
        x.text = data.text.strip()
    if data.location is not None:
        x.location = data.location.strip()
    if data.note is not None:
        x.note = data.note.strip()
    if data.status is not None and data.status != x.status:
        x.status = data.status
        x.fixed_at = datetime.now(timezone.utc) if data.status == "behoben" else None
        x.fixed_by_email = user.email if data.status == "behoben" else ""
        audit(db, "defect.status", user=user, company_id=d.company_id, entity_type="defect", entity_id=x.id,
              details={"status": x.status, "distribution": d.name, "text": x.text[:200]})
    db.commit()
    return defect_out(x, _numbers(db, [x]))


@router.delete("/defects/{defect_id}", status_code=204, response_class=Response, response_model=None)
def delete_defect(defect_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    x, d, acc = _load_defect(db, user, defect_id)
    acc.require(Perm.MEASUREMENT_EDIT)
    if not x.source_key.startswith("manual:"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Automatisch erkannte Mängel können nur als behoben markiert werden.")
    db.delete(x)
    db.commit()


# ---------------------------------------------------------------- PDF / E-Mail
def defects_document(db: Session, dists: list[Distribution], p: Project, open_only: bool) -> tuple[bytes, str, int]:
    from .export import _addr, _company_info, _filename

    items = _list(db, [d.id for d in dists])
    nums = _numbers(db, items)
    groups = []
    n = 0
    for d in dists:
        rows = []
        for x in items:
            if x.distribution_id != d.id or (open_only and x.status != "offen"):
                continue
            src = f"Prüfprotokoll {nums[x.inspection_id]}" if x.inspection_id in nums else "manuell erfasst"
            fixed = (f"am {x.fixed_at.astimezone().strftime('%d.%m.%Y')}" if x.status == "behoben" and x.fixed_at
                     else "")
            rows.append({"location": x.location or "–", "text": x.text, "status": x.status, "note": x.note,
                         "source": src, "fixed": fixed})
        n += len(rows)
        groups.append((d.name, rows))
    sub = [x for x in (" – ".join(y for y in (p.number, p.name) if y), ", ".join(_addr(p.street, p.zip_code, p.city)),
                       p.customer and f"Auftraggeber: {p.customer}") if x]
    title = "Mängelliste" + (" (offene Mängel)" if open_only else "")
    data = pdf.DefectListData(company=_company_info(db.get(Company, p.company_id)), title=title, subtitle=sub,
                              groups=groups, generated=date.today().strftime("%d.%m.%Y"))
    name = _filename("Maengelliste", p.number, dists[0].name if len(dists) == 1 else "")
    return pdf.render_defects(data), name, n


@router.get("/distributions/{distribution_id}/defects.pdf")
def defects_pdf(distribution_id: uuid.UUID, open_only: bool = False, download: bool = False,
                user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    from .export import _pdf_response

    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.PDF_EXPORT)
    sync_distribution(db, d, acc, user)
    db.commit()
    out, name, _ = defects_document(db, [d], acc.project, open_only)
    return _pdf_response(out, name, download)


@router.get("/distributions/{distribution_id}/defects/mail")
def defects_mail_defaults(distribution_id: uuid.UUID, user: User = Depends(current_user),
                          db: Session = Depends(get_db)) -> dict:
    from .export import _filename, _mail_defaults

    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.PDF_EXPORT)
    p = acc.project
    subject = " – ".join(x for x in (f"Mängelliste {d.name}", p.name) if x)
    out = _mail_defaults(db, user, p, db.get(Company, d.company_id), subject,
                         f"die Mängelliste der Unterverteilung „{d.name}“")
    out["attachments"] = [_filename("Maengelliste", p.number, d.name)]
    out["open_only_option"] = True
    return out


class DefectMailIn(BaseModel):
    to: list[str] = Field(min_length=1, max_length=10)
    cc: list[str] = Field(default_factory=list, max_length=10)
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field("", max_length=10000)
    copy_to_me: bool = False
    open_only: bool = False


@router.post("/distributions/{distribution_id}/defects/mail")
def defects_mail(distribution_id: uuid.UUID, data: DefectMailIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> dict:
    from .export import MailIn, _send

    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.PDF_EXPORT)
    mail = MailIn(to=data.to, cc=data.cc, subject=data.subject, message=data.message, copy_to_me=data.copy_to_me)
    sync_distribution(db, d, acc, user)
    db.commit()
    out, name, _ = defects_document(db, [d], acc.project, data.open_only)
    return _send(db, user, db.get(Company, d.company_id), mail, [Attachment(name, out)],
                 "export.defects_mail", "distribution", d.id)
