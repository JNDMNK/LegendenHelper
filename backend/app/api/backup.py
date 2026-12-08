"""Export und Import von Firmen und Projekten (ZIP-Archiv, siehe services/backup.py)."""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm, has_company_perm
from ..db import get_db
from ..models import Company, Project, ProjectMember, ProjectRole, User
from ..services import backup
from ..services.audit import audit
from .deps import client_ip, current_user, project_access, ProjectAccess, require_superadmin
from .export import _filename, content_disposition

router = APIRouter(prefix="/api", tags=["export-import"])


def _zip_response(data: bytes, filename: str) -> Response:
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": content_disposition(filename, True),
        "Cache-Control": "no-store",
    })


def _open(file: UploadFile) -> backup.Archive:
    head = file.file.read(4)
    file.file.seek(0)
    if head != b"PK\x03\x04":
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Bitte eine Export-Datei (.zip) auswählen.")
    try:
        return backup.open_archive(file.file)
    except backup.BackupError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e


@router.get("/companies/{company_id}/export")
def export_company(company_id: uuid.UUID, request: Request, user: User = Depends(current_user),
                   db: Session = Depends(get_db)) -> Response:
    if not user.is_superadmin and (user.company_id != company_id or not has_company_perm(user, Perm.COMPANY_EXPORT)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung.")
    c = db.get(Company, company_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    pids = list(db.scalars(select(Project.id).where(Project.company_id == c.id)))
    data = backup.build_archive(db, c, pids, "company", user.email)
    audit(db, "export.company", user=user, company_id=c.id, entity_type="company", entity_id=c.id,
          details={"projects": len(pids), "bytes": len(data)}, ip=client_ip(request))
    db.commit()
    return _zip_response(data, _filename("Export-Firma", c.name, date.today().isoformat(), ext=".zip"))


@router.get("/projects/{project_id}/export")
def export_project(request: Request, acc: ProjectAccess = Depends(project_access),
                   db: Session = Depends(get_db)) -> Response:
    acc.require(Perm.PROJECT_EDIT)
    p = acc.project
    c = db.get(Company, p.company_id)
    data = backup.build_archive(db, c, [p.id], "project", acc.user.email)
    audit(db, "export.project", user=acc.user, company_id=p.company_id, entity_type="project", entity_id=p.id,
          details={"name": p.name, "bytes": len(data)}, ip=client_ip(request))
    db.commit()
    name = _filename("Export-Projekt", p.number, p.name, date.today().isoformat(), ext=".zip")
    return _zip_response(data, name)


@router.post("/projects/import", status_code=201)
def import_project(request: Request, file: UploadFile = File(...), company_id: uuid.UUID | None = Form(None),
                   user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if user.is_superadmin:
        if not company_id or not db.get(Company, company_id):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bitte die Zielfirma angeben.")
        target = company_id
    else:
        if not has_company_perm(user, Perm.PROJECT_CREATE):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung, Projekte anzulegen.")
        target = user.company_id
    arc = _open(file)
    if not arc.data.get("projects"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Das Archiv enthält kein Projekt.")
    try:
        rep = backup.import_project_archive(db, arc, target)
    except backup.BackupError as e:
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    # gleichnamiges Projekt schon vorhanden (z. B. Kopie in derselben Firma): kenntlich machen
    for pid in rep.project_ids:
        p = db.get(Project, pid)
        twin = db.scalar(select(Project.id).where(Project.company_id == target, Project.id != pid,
                                                  Project.name == p.name, Project.number == p.number))
        if twin:
            p.name = f"{p.name} (Import {date.today().strftime('%d.%m.%Y')})"[:200]
    if not user.is_superadmin:  # wie beim Anlegen: Importierender wird Projektleiter
        for pid in rep.project_ids:
            exists = db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == pid,
                                                              ProjectMember.user_id == user.id))
            if not exists:
                db.add(ProjectMember(company_id=target, project_id=pid, user_id=user.id, role=ProjectRole.projektleiter))
    audit(db, "import.project", user=user, company_id=target, entity_type="project",
          entity_id=rep.project_ids[0] if rep.project_ids else "", details={"counts": rep.counts, "files": rep.files,
          "source_company": str(arc.manifest.get("company_name", ""))[:200]}, ip=client_ip(request))
    db.commit()
    return rep.out()


@router.post("/companies/import", status_code=201)
def import_company(request: Request, file: UploadFile = File(...), name: str | None = Form(None, max_length=200),
                   user: User = Depends(require_superadmin), db: Session = Depends(get_db)) -> dict:
    arc = _open(file)
    try:
        rep = backup.import_company_archive(db, arc, name.strip() if name else None)
    except backup.BackupError as e:
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    audit(db, "import.company", user=user, company_id=rep.company_id, entity_type="company",
          entity_id=rep.company_id, details={"counts": rep.counts, "users_created": len(rep.users_created),
          "users_skipped": len(rep.users_skipped)}, ip=client_ip(request))
    db.commit()
    return rep.out()
