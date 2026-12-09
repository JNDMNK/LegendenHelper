"""Startseite (offene Aufgaben), Prüffristen-Einstellungen, QR-Aufkleber und Sammel-Export eines Projekts."""
from __future__ import annotations

import io
import uuid
import zipfile
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.permissions import Perm, effective_project_role, sees_all_company_projects
from ..core.types import Email
from ..db import get_db
from ..models import Company, Defect, Distribution, Inspection, Project, ProjectMember, User
from ..services import pdf
from ..services.audit import audit
from ..services.due import add_months, due_items, reminder_settings
from .deps import ProjectAccess, current_user, load_distribution, project_access, require_company_perm

router = APIRouter(prefix="/api", tags=["uebersicht"])


def _accessible_projects(db: Session, user: User) -> list[Project]:
    if sees_all_company_projects(user):
        q = select(Project)
        if not user.is_superadmin:
            q = q.where(Project.company_id == user.company_id)
        return list(db.scalars(q))
    return list(db.scalars(select(Project).join(ProjectMember, ProjectMember.project_id == Project.id)
                           .where(ProjectMember.user_id == user.id)))


# ---------------------------------------------------------------- Startseite
@router.get("/dashboard")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    projects = {p.id: p for p in _accessible_projects(db, user)}
    if user.is_superadmin:  # Superadmin hat keine eigene Firma: keine Aufgabenliste
        return {"drafts": [], "defects": [], "due": [], "due_until": ""}
    dists = list(db.scalars(select(Distribution).where(Distribution.project_id.in_(projects)))) if projects else []
    dmap = {d.id: d for d in dists}

    drafts = []
    if dists:
        for i in db.scalars(select(Inspection).where(Inspection.distribution_id.in_(dmap),
                                                     Inspection.status == "entwurf")
                            .order_by(Inspection.updated_at.desc()).limit(50)):
            d = dmap[i.distribution_id]
            drafts.append({"id": str(i.id), "number": i.number, "distribution": d.name,
                           "distribution_id": str(d.id), "project": projects[d.project_id].name,
                           "updated_at": i.updated_at.isoformat() if i.updated_at else None,
                           "pruefer": (i.header or {}).get("pruefer", "")})

    defects = []
    if dists:
        rows = db.execute(select(Defect.distribution_id, func.count()).where(
            Defect.distribution_id.in_(dmap), Defect.status == "offen").group_by(Defect.distribution_id)).all()
        for did, n in rows:
            d = dmap[did]
            defects.append({"distribution_id": str(d.id), "distribution": d.name, "project": projects[d.project_id].name,
                            "project_id": str(d.project_id), "open": n})
        defects.sort(key=lambda x: (-x["open"], x["project"], x["distribution"]))

    company = db.get(Company, user.company_id) if user.company_id else None
    lead = max(reminder_settings(company)["lead_months"], 2)
    t = date.today()
    until = add_months(date(t.year, t.month, 1), lead)
    return {"drafts": drafts, "defects": defects, "due": due_items(db, dists, projects, until), "due_until": until}


# ---------------------------------------------------------------- Prüffristen-Einstellungen
class RemindersIn(BaseModel):
    interval_months: int = Field(48, ge=1, le=240)
    enabled: bool = False
    recipients: list[Email] = Field(default_factory=list, max_length=10)
    lead_months: int = Field(1, ge=0, le=12)


def _company(db: Session, user: User, company_id: uuid.UUID) -> Company:
    if not user.is_superadmin and company_id != user.company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    c = db.get(Company, company_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    return c


@router.get("/companies/{company_id}/reminders")
def get_reminders(company_id: uuid.UUID, user: User = Depends(require_company_perm(Perm.COMPANY_SETTINGS)),
                  db: Session = Depends(get_db)) -> dict:
    from ..services.mail import mail_enabled

    c = _company(db, user, company_id)
    return {**reminder_settings(c), "mail_enabled": mail_enabled(),
            "last_sent": (c.settings or {}).get("reminders_sent", "")}


@router.put("/companies/{company_id}/reminders")
def put_reminders(company_id: uuid.UUID, data: RemindersIn,
                  user: User = Depends(require_company_perm(Perm.COMPANY_SETTINGS)),
                  db: Session = Depends(get_db)) -> dict:
    c = _company(db, user, company_id)
    c.settings = {**(c.settings or {}), "reminders": data.model_dump()}
    audit(db, "company.reminders", user=user, company_id=c.id, entity_type="company", entity_id=c.id,
          details=data.model_dump())
    db.commit()
    return get_reminders(company_id, user, db)


# ---------------------------------------------------------------- QR-Aufkleber
def _label(d: Distribution, p: Project, company: Company | None) -> pdf.LabelData:
    base = get_settings().public_base_url.rstrip("/")
    place = " · ".join(x for x in (d.location, d.room) if x)
    return pdf.LabelData(url=f"{base}/verteilungen/{d.id}", uv=d.name, project=p.name, place=place,
                         company=company.name if company else "")


def _fmt(fmt: str) -> str:
    if fmt not in pdf.LABEL_FORMATS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unbekanntes Etikettenformat.")
    return fmt


@router.get("/distributions/{distribution_id}/label.pdf")
def distribution_label(distribution_id: uuid.UUID, fmt: str = "a4", skip: int = 0, count: int = 1,
                       user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    from .export import _filename, _pdf_response

    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.PDF_EXPORT)
    lab = _label(d, acc.project, db.get(Company, d.company_id))
    out = pdf.render_labels([lab] * max(1, min(count, 48)), _fmt(fmt), max(0, min(skip, 47)))
    return _pdf_response(out, _filename("QR-Aufkleber", d.name), False)


@router.get("/projects/{project_id}/labels.pdf")
def project_labels(fmt: str = "a4", skip: int = 0, acc: ProjectAccess = Depends(project_access),
                   db: Session = Depends(get_db)) -> Response:
    from .export import _filename, _pdf_response

    acc.require(Perm.PDF_EXPORT)
    p = acc.project
    company = db.get(Company, p.company_id)
    labels = [_label(d, p, company) for d in sorted(p.distributions, key=lambda x: x.name.lower())]
    if not labels:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Das Projekt hat noch keine Verteilungen.")
    out = pdf.render_labels(labels, _fmt(fmt), max(0, min(skip, 47)))
    return _pdf_response(out, _filename("QR-Aufkleber", p.number, p.name), False)


# ---------------------------------------------------------------- Sammel-Export
@router.get("/projects/{project_id}/documents")
def project_documents(format: str = "zip", protocols: str = "latest", defects: bool = True,
                      acc: ProjectAccess = Depends(project_access), user: User = Depends(current_user),
                      db: Session = Depends(get_db)) -> Response:
    """Alle Legenden + Prüfprotokolle (zuletzt abgeschlossene oder alle) + Mängelliste als ZIP oder ein PDF."""
    from .defects import defects_document, sync_distribution
    from .export import _filename, _legend_document, _pdf_response, _protocol_document, content_disposition

    acc.require(Perm.PDF_EXPORT)
    if format not in ("zip", "pdf") or protocols not in ("latest", "all", "none"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ungültige Auswahl.")
    p = acc.project
    dists = sorted(p.distributions, key=lambda x: x.name.lower())
    if not dists:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Das Projekt hat noch keine Verteilungen.")
    docs: list[tuple[str, str, bytes]] = []  # (Ordner, Dateiname, PDF)
    for d in dists:
        folder = _filename(d.name, ext="")
        leg, leg_name, _ = _legend_document(db, d, p)
        docs.append((folder, leg_name, leg))
        if protocols != "none":
            q = select(Inspection).where(Inspection.distribution_id == d.id)
            if protocols == "latest":
                q = q.where(Inspection.status == "abgeschlossen").order_by(Inspection.closed_at.desc()).limit(1)
            else:
                q = q.order_by(Inspection.created_at)
            for insp in db.scalars(q):
                out, name = _protocol_document(db, insp, d, acc)
                docs.append((folder, name, out))
    if defects:
        for d in dists:
            sync_distribution(db, d, acc, user)
        db.commit()
        out, name, n = defects_document(db, dists, p, open_only=False)
        if n:
            docs.append(("", name, out))
    audit(db, "export.project_documents", user=user, company_id=p.company_id, entity_type="project", entity_id=p.id,
          details={"format": format, "protocols": protocols, "files": len(docs)})
    db.commit()
    base = _filename("Dokumentation", p.number, p.name, ext="")
    if format == "pdf":
        return _pdf_response(_merge_pdfs([x[2] for x in docs]), base + ".pdf", True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        used: set[str] = set()
        for folder, name, data in docs:
            path = f"{folder}/{name}" if folder else name
            while path in used:
                path = path.removesuffix(".pdf") + "_2.pdf"
            used.add(path)
            z.writestr(path, data)
    return Response(buf.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": content_disposition(base + ".zip", True), "Cache-Control": "no-store"})


def _merge_pdfs(parts: list[bytes]) -> bytes:
    import pypdfium2 as pdfium

    out = pdfium.PdfDocument.new()
    for data in parts:
        src = pdfium.PdfDocument(data)
        out.import_pages(src)
        src.close()
    buf = io.BytesIO()
    out.save(buf)
    out.close()
    return buf.getvalue()
