"""Import von Verteilerplänen: Upload (versioniert), Verteilerauswahl, Vorschau/Diff, Übernahme."""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm
from ..db import get_db
from ..importers import ImportError_, find_adapter
from ..importers.base import (
    CATEGORY_LABELS,
    DEFAULT_IMPORTED,
    DEFAULT_VISIBLE,
    DEVICE_TYPES,
    IMPORT_FIELDS,
    POLES,
    RCD_TYPES,
    ImportedRow,
    unique_keys,
)
from ..models import Company, Distribution, ImportApplication, ImportFile, User
from ..services import analysis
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


class AnalyzeIn(BaseModel):
    method: str = Field("auto", pattern="^(auto|text|ocr|ai)$")


class RowIn(BaseModel):
    source_key: str = Field("", max_length=120)
    rail: str = Field("Einspeisung", max_length=100)
    category: str = "schutz"
    bmk: str = Field("", max_length=50)
    rcd_ref: str = Field("", max_length=50)
    description: str = Field("", max_length=200)
    device_type: str = "LS"
    characteristic: str = Field("", max_length=20)
    rated_current: str = Field("", max_length=20)
    poles: str = ""
    rcd_residual_ma: str = Field("", max_length=20)
    rcd_type: str = ""
    cable_cross_section: str = Field("", max_length=30)
    raw: dict = {}


class BoardEditIn(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    rows: list[RowIn] = Field(max_length=2000)


_RAW_KEYS = {"seite", "bbox", "kennung", "bemessung", "ziel", "str_nr", "quelle", "konfidenz", "bearbeitet"}


# ---------------------------------------------------------------- Helfer
def import_out(imp: ImportFile, dists: list[Distribution] | None = None) -> dict:
    boards = []
    for b in imp.meta.get("boards", []):
        match = None
        if dists is not None:
            key = f"{svc.source_family(imp.kind)}:{b['key']}"
            match = next((d for d in dists if d.source_key == key), None) or next(
                (d for d in dists if d.name.strip().lower() == b["name"].strip().lower()), None)
        boards.append({**b, "distribution_id": str(match.id) if match else None,
                       "distribution_name": match.name if match else None})
    m = imp.meta or {}
    return {
        "id": str(imp.id), "project_id": str(imp.project_id), "kind": imp.kind,
        "kind_label": svc.KIND_LABELS.get(imp.kind, imp.kind), "filename": imp.filename,
        "size": imp.size, "sha256": imp.sha256, "uploaded_by": imp.uploaded_by_email,
        "created_at": imp.created_at.isoformat() if imp.created_at else None,
        "project": m.get("project", {}), "warnings": m.get("warnings", []), "boards": boards,
        "status": m.get("status", "ready"), "error": m.get("error", ""), "progress": m.get("progress", ""),
        "file_type": m.get("file_type", "zip"), "pages": m.get("pages", 0), "method": m.get("method", ""),
        "edited": bool(m.get("edited")), "document": imp.kind in svc.DOCUMENT_KINDS,
    }


def _load_import(db: Session, user: User, import_id: uuid.UUID) -> tuple[ImportFile, ProjectAccess]:
    imp = db.get(ImportFile, import_id)
    if not imp:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Import nicht gefunden.")
    return imp, load_project_access(db, user, imp.project_id)


def _project_dists(db: Session, project_id: uuid.UUID) -> list[Distribution]:
    return list(db.scalars(select(Distribution).where(Distribution.project_id == project_id).order_by(Distribution.name)))


def _require_ready(imp: ImportFile) -> None:
    st = (imp.meta or {}).get("status", "ready")
    if st == "processing":
        raise HTTPException(status.HTTP_409_CONFLICT, "Die Auswertung läuft noch.")
    if st == "error":
        raise HTTPException(status.HTTP_409_CONFLICT, (imp.meta or {}).get("error") or "Die Auswertung ist fehlgeschlagen.")


def _parse(imp: ImportFile):
    try:
        return svc.load_result(imp)
    except (ImportError_, FileNotFoundError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e) or "Die Importdatei ist nicht lesbar.")


# ---------------------------------------------------------------- Endpunkte
@router.get("/import/options")
def import_options(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    company = db.get(Company, user.company_id) if user.company_id else None
    avail = analysis.available_methods(company)
    return {
        "categories": [{"key": k, "label": v} for k, v in CATEGORY_LABELS.items()],
        "default_import": sorted(DEFAULT_IMPORTED),
        "default_visible": sorted(DEFAULT_VISIBLE),
        "methods": [{"key": k, "label": v, "available": avail[k]} for k, v in analysis.METHODS.items()],
        "device_types": DEVICE_TYPES, "poles": POLES, "rcd_types": RCD_TYPES,
    }


@router.post("/projects/{project_id}/imports", status_code=201)
async def upload_import(
    request: Request,
    file: UploadFile = File(...),
    method: str = Form("auto", pattern="^(auto|text|ocr|ai)$"),
    acc: ProjectAccess = Depends(project_access),
    db: Session = Depends(get_db),
) -> dict:
    """StriePlan-Projekte werden sofort gelesen; PDFs und Fotos im Hintergrund ausgewertet."""
    acc.require(Perm.IMPORT_RUN)
    up = await read_checked(file, {"zip", "pdf", "png", "jpeg"})
    p = acc.project
    sha = svc.hashlib.sha256(up.data).hexdigest()
    existing = db.scalar(select(ImportFile).where(ImportFile.project_id == p.id, ImportFile.sha256 == sha))
    if up.kind != "zip":
        return _upload_document(request, up, method, acc, db, existing)
    try:
        adapter = find_adapter(up.filename, up.data)
        result = adapter.parse(up.data)
    except ImportError_ as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    except Exception:  # unerwartete Struktur: verständlich melden, nicht 500
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Die Datei konnte nicht gelesen werden. Ist es ein StriePlan-Projekt (.e-design)?")
    meta = {"project": result.project, "warnings": result.warnings, "boards": svc.board_summaries(result),
            "file_type": "zip", "status": "ready"}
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


def _upload_document(request: Request, up, method: str, acc: ProjectAccess, db: Session,
                     existing: ImportFile | None) -> dict:
    p = acc.project
    company = db.get(Company, p.company_id)
    if method == "ai" and not analysis.ai_ready(company):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Die KI-Auswertung ist nicht eingeschaltet (Firmeneinstellungen → Import & KI).")
    if existing:
        return import_out(existing, _project_dists(db, p.id)) | {"duplicate": True}
    from ..importers import document as doc

    try:
        pages = doc.pdf_page_count(up.data) if up.kind == "pdf" else _check_image(up.data)
    except ImportError_ as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    if pages < 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Das PDF enthält keine Seiten.")
    stored, sha = svc.store_file(p.company_id, up.data, "." + ("jpg" if up.kind == "jpeg" else up.kind))
    imp = ImportFile(company_id=p.company_id, project_id=p.id, kind="document", filename=up.filename,
                     stored_name=stored, size=len(up.data), sha256=sha, uploaded_by_id=acc.user.id,
                     uploaded_by_email=acc.user.email,
                     meta={"file_type": up.kind, "status": "processing", "method": method, "pages": pages,
                           "progress": "Auswertung startet …", "boards": []})
    db.add(imp)
    db.flush()
    audit(db, "import.uploaded", user=acc.user, company_id=p.company_id, entity_type="import", entity_id=imp.id,
          details={"filename": up.filename, "kind": up.kind, "method": method, "pages": pages}, ip=client_ip(request))
    db.commit()
    analysis.submit(imp.id, p.company_id, method)
    db.refresh(imp)
    return import_out(imp, _project_dists(db, p.id))


def _check_image(data: bytes) -> int:
    import io

    from PIL import Image, UnidentifiedImageError

    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise ImportError_("Das Bild ist beschädigt oder zu groß.") from e
    return 1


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


@router.post("/imports/{import_id}/analyze")
def reanalyze(import_id: uuid.UUID, data: AnalyzeIn, request: Request, user: User = Depends(current_user),
              db: Session = Depends(get_db)) -> dict:
    """PDF/Foto (erneut) auswerten, z. B. mit OCR oder KI statt der Textebene. Korrekturen gehen verloren."""
    imp, acc = _load_import(db, user, import_id)
    acc.require(Perm.IMPORT_RUN)
    if imp.kind not in svc.DOCUMENT_KINDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "StriePlan-Projekte werden direkt gelesen.")
    if (imp.meta or {}).get("status") == "processing":
        raise HTTPException(status.HTTP_409_CONFLICT, "Die Auswertung läuft bereits.")
    if data.method == "ai" and not analysis.ai_ready(db.get(Company, imp.company_id)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Die KI-Auswertung ist nicht eingeschaltet.")
    imp.meta = {**(imp.meta or {}), "status": "processing", "method": data.method, "error": "",
                "progress": "Auswertung startet …"}
    audit(db, "import.analyze", user=user, company_id=imp.company_id, entity_type="import", entity_id=imp.id,
          details={"filename": imp.filename, "method": data.method}, ip=client_ip(request))
    db.commit()
    analysis.submit(imp.id, imp.company_id, data.method)
    db.refresh(imp)
    return import_out(imp, _project_dists(db, imp.project_id))


@router.get("/imports/{import_id}/pages/{number}")
def import_page(import_id: uuid.UUID, number: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    imp, _ = _load_import(db, user, import_id)
    if imp.kind not in svc.DOCUMENT_KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Für diese Datei gibt es keine Seitenbilder.")
    try:
        path = svc.render_page(imp, number)
    except ImportError_ as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/imports/{import_id}/result")
def import_result(import_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Vollständiges Auswertungsergebnis (alle Zeilen mit Seite/Position) für die Prüfansicht."""
    imp, _ = _load_import(db, user, import_id)
    _require_ready(imp)
    res = _parse(imp)
    return {"project": res.project, "warnings": res.warnings, "boards": [
        {"key": b.key, "name": b.name, "rails": b.rails, "meta": b.meta, "warnings": b.warnings,
         "rows": [r.to_dict() for r in b.rows]} for b in res.boards]}


@router.put("/imports/{import_id}/boards/{board_key}")
def edit_board(import_id: uuid.UUID, board_key: str, data: BoardEditIn, request: Request,
               user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Korrekturen aus der Prüfansicht speichern (nur PDF/OCR/KI – StriePlan-Dateien sind maßgeblich)."""
    imp, acc = _load_import(db, user, import_id)
    acc.require(Perm.IMPORT_RUN)
    if imp.kind not in svc.DOCUMENT_KINDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "StriePlan-Importe können hier nicht bearbeitet werden.")
    _require_ready(imp)
    res = _parse(imp)
    board = svc.find_board(res, board_key)
    if board is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Verteiler nicht gefunden.")
    rows = []
    for r in data.rows:
        if r.category not in CATEGORY_LABELS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unbekannte Kategorie: {r.category}")
        if r.device_type not in DEVICE_TYPES or r.poles not in POLES or r.rcd_type not in RCD_TYPES:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Ungültiger Gerätetyp, Polzahl oder RCD-Typ.")
        raw = {k: v for k, v in (r.raw or {}).items() if k in _RAW_KEYS and isinstance(v, (str, int, float, list, type(None)))}
        rows.append(ImportedRow(source_key=r.source_key.strip(), rail=r.rail.strip() or "Einspeisung",
                                category=r.category, raw=raw,
                                **{k: str(getattr(r, k)).strip() for k in IMPORT_FIELDS}))
    unique_keys(rows)
    board.rows = rows
    board.rails = list(dict.fromkeys(r.rail for r in rows))
    if data.name:
        board.name = data.name.strip()
    svc.save_result(imp, res)
    imp.meta = {**imp.meta, "edited": True, "boards": svc.board_summaries(res)}
    audit(db, "import.corrected", user=user, company_id=imp.company_id, entity_type="import", entity_id=imp.id,
          details={"filename": imp.filename, "board": board_key, "rows": len(rows)}, ip=client_ip(request))
    db.commit()
    return import_out(imp, _project_dists(db, imp.project_id))


@router.post("/imports/{import_id}/preview")
def preview(import_id: uuid.UUID, data: PreviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    imp, acc = _load_import(db, user, import_id)
    acc.require(Perm.IMPORT_RUN)
    _require_ready(imp)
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
    _require_ready(imp)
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
