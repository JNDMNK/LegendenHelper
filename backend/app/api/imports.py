"""Import von Verteilerplänen: Upload (versioniert), Verteilerauswahl, Vorschau/Diff, Übernahme."""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm
from ..db import get_db
from ..importers import ImportError_, find_adapter
from ..importers.base import CATEGORY_LABELS, DEFAULT_IMPORTED, DEFAULT_VISIBLE
from ..models import Distribution, ImportApplication, ImportFile, User
from ..services import importing as svc
from ..services.audit import audit
from ..services.files import read_checked
from .deps import ProjectAccess, client_ip, current_user, load_distribution, load_project_access, project_access

router = APIRouter(prefix="/api", tags=["import"])


class PreviewIn(BaseModel):
    board_key: str
    distribution_id: uuid.UUID | None = None
    options: dict | None = None


class ApplyBoard(BaseModel):
    board_key: str
    distribution_id: uuid.UUID | None = None  # None: neue UV anlegen
    name: str | None = Field(None, max_length=100)  # Name der neuen UV
    options: dict | None = None
    delete_removed: bool = True
    take_import: list[str] = []  # Zeilen, bei denen Konflikte mit dem Importwert überschrieben werden


class ApplyIn(BaseModel):
    boards: list[ApplyBoard] = Field(min_length=1)


# ---------------------------------------------------------------- Helfer
def import_out(imp: ImportFile, dists: list[Distribution] | None = None) -> dict:
    boards = []
    for b in imp.meta.get("boards", []):
        match = None
        if dists is not None:
            key = f"{imp.kind}:{b['key']}"
            match = next((d for d in dists if d.source_key == key), None) or next(
                (d for d in dists if d.name.strip().lower() == b["name"].strip().lower()), None)
        boards.append({**b, "distribution_id": str(match.id) if match else None,
                       "distribution_name": match.name if match else None})
    return {
        "id": str(imp.id), "project_id": str(imp.project_id), "kind": imp.kind, "filename": imp.filename,
        "size": imp.size, "sha256": imp.sha256, "uploaded_by": imp.uploaded_by_email,
        "created_at": imp.created_at.isoformat() if imp.created_at else None,
        "project": imp.meta.get("project", {}), "warnings": imp.meta.get("warnings", []), "boards": boards,
    }


def _load_import(db: Session, user: User, import_id: uuid.UUID) -> tuple[ImportFile, ProjectAccess]:
    imp = db.get(ImportFile, import_id)
    if not imp:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Import nicht gefunden.")
    return imp, load_project_access(db, user, imp.project_id)


def _project_dists(db: Session, project_id: uuid.UUID) -> list[Distribution]:
    return list(db.scalars(select(Distribution).where(Distribution.project_id == project_id).order_by(Distribution.name)))


def _parse(imp: ImportFile):
    try:
        return svc.load_result(imp)
    except (ImportError_, FileNotFoundError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e) or "Die Importdatei ist nicht lesbar.")


# ---------------------------------------------------------------- Endpunkte
@router.get("/import/options")
def import_options() -> dict:
    return {
        "categories": [{"key": k, "label": v} for k, v in CATEGORY_LABELS.items()],
        "default_import": sorted(DEFAULT_IMPORTED),
        "default_visible": sorted(DEFAULT_VISIBLE),
    }


@router.post("/projects/{project_id}/imports", status_code=201)
async def upload_import(
    request: Request,
    file: UploadFile = File(...),
    acc: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
) -> dict:
    acc.require(Perm.IMPORT_RUN)
    up = await read_checked(file, {"zip"})
    try:
        adapter = find_adapter(up.filename, up.data)
        result = adapter.parse(up.data)
    except ImportError_ as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    except Exception:  # unerwartete Struktur: verständlich melden, nicht 500
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Die Datei konnte nicht gelesen werden. Ist es ein StriePlan-Projekt (.e-design)?")
    meta = {
        "project": result.project,
        "warnings": result.warnings,
        "boards": [{"key": b.key, "name": b.name, "rows": len(b.rows),
                    "visible_rows": sum(1 for r in b.rows if r.category in DEFAULT_VISIBLE),
                    "rails": b.rails, "warnings": b.warnings, "meta": b.meta} for b in result.boards],
    }
    p = acc.project
    sha = svc.hashlib.sha256(up.data).hexdigest()
    existing = db.scalar(select(ImportFile).where(ImportFile.project_id == p.id, ImportFile.sha256 == sha))
    if existing:  # gleiche Datei schon vorhanden: keine zweite Kopie ablegen
        return import_out(existing, _project_dists(db, p.id)) | {"duplicate": True}
    stored, sha = svc.store_file(p.company_id, up.data, Path(up.filename).suffix.lower()[:20])
    imp = ImportFile(company_id=p.company_id, project_id=p.id, kind=adapter.kind, filename=up.filename,
                     stored_name=stored, size=len(up.data), sha256=sha, meta=meta, uploaded_by_id=acc.user.id,
                     uploaded_by_email=acc.user.email)
    db.add(imp)
    db.flush()
    audit(db, "import.uploaded", user=acc.user, company_id=p.company_id, entity_type="import", entity_id=imp.id,
          details={"filename": up.filename, "kind": adapter.kind, "boards": len(result.boards)}, ip=client_ip(request))
    db.commit()
    return import_out(imp, _project_dists(db, p.id))


@router.get("/projects/{project_id}/imports")
def list_imports(acc: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(ImportFile).where(ImportFile.project_id == acc.project.id)
                      .order_by(ImportFile.created_at.desc()))
    dists = _project_dists(db, acc.project.id)
    return [import_out(i, dists) for i in rows]


@router.get("/imports/{import_id}")
def get_import(import_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    imp, acc = _load_import(db, user, import_id)
    return import_out(imp, _project_dists(db, imp.project_id)) | {
        "permissions": sorted(p.value for p in acc.perms), "project_name": acc.project.name,
        "distributions": [{"id": str(d.id), "name": d.name} for d in _project_dists(db, imp.project_id)],
    }


@router.get("/imports/{import_id}/download")
def download_import(import_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    imp, _ = _load_import(db, user, import_id)
    path = svc.file_path(imp)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Die Originaldatei ist nicht mehr vorhanden.")
    return FileResponse(path, filename=imp.filename, media_type="application/octet-stream")


@router.post("/imports/{import_id}/preview")
def preview(import_id: uuid.UUID, data: PreviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    imp, acc = _load_import(db, user, import_id)
    acc.require(Perm.IMPORT_RUN)
    board = svc.find_board(_parse(imp), data.board_key)
    if board is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Verteiler nicht in der Datei gefunden.")
    dist = None
    if data.distribution_id:
        dist, _ = load_distribution(db, user, data.distribution_id)
        if dist.project_id != imp.project_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Die UV gehört zu einem anderen Projekt.")
    opts = svc.ImportOptions.from_dict(data.options)
    return {"board": {"key": board.key, "name": board.name, "meta": board.meta},
            "options": opts.to_dict(), **svc.compute_diff(db, board, dist, opts, imp.kind)}


@router.post("/imports/{import_id}/apply")
def apply(
    import_id: uuid.UUID, data: ApplyIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    imp, acc = _load_import(db, user, import_id)
    acc.require(Perm.IMPORT_RUN)
    result = _parse(imp)
    results = []
    for b in data.boards:
        board = svc.find_board(result, b.board_key)
        if board is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Verteiler „{b.board_key}“ nicht in der Datei gefunden.")
        if b.distribution_id:
            dist, dacc = load_distribution(db, user, b.distribution_id)
            if dist.project_id != imp.project_id:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Die UV gehört zu einem anderen Projekt.")
            dacc.require(Perm.LEGEND_EDIT)
            created = False
        else:
            acc.require(Perm.DISTRIBUTION_EDIT)  # neue UV anlegen
            dist = Distribution(company_id=imp.company_id, project_id=imp.project_id,
                                name=(b.name or board.name).strip()[:100] or board.name,
                                location=board.meta.get("place", "") or "")
            db.add(dist)
            db.flush()
            created = True
        summary = svc.apply_board(db, imp=imp, board=board, dist=dist, opts=svc.ImportOptions.from_dict(b.options),
                                  user=user, delete_removed=b.delete_removed, take_import=set(b.take_import))
        results.append({"board_key": board.key, "distribution_id": str(dist.id), "distribution_name": dist.name,
                        "created": created, **summary})
    audit(db, "import.applied", user=user, company_id=imp.company_id, entity_type="import", entity_id=imp.id,
          details={"filename": imp.filename, "boards": [{k: r[k] for k in ("board_key", "distribution_name", "added",
                                                                             "updated", "removed")} for r in results]},
          ip=client_ip(request))
    db.commit()
    return {"results": results}


@router.get("/distributions/{distribution_id}/imports")
def distribution_imports(distribution_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Versionen der Legende aus Importen, jeweils mit Originaldatei."""
    dist, _ = load_distribution(db, user, distribution_id)
    rows = db.scalars(select(ImportApplication).where(ImportApplication.distribution_id == dist.id)
                      .order_by(ImportApplication.version.desc()))
    return [{
        "id": str(a.id), "version": a.version, "board_key": a.board_key, "summary": a.summary,
        "applied_by": a.applied_by_email, "created_at": a.created_at.isoformat() if a.created_at else None,
        "import_id": str(a.import_file_id), "filename": a.import_file.filename, "kind": a.import_file.kind,
        "size": a.import_file.size,
    } for a in rows]
