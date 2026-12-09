"""Fotos zu Verteilungen und Stromkreisen."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm
from ..db import get_db
from ..models import Circuit, Photo, User
from ..services.audit import audit
from ..services.files import read_checked
from ..services.photos import delete_photo_files, read_photo, store_photo
from .deps import ProjectAccess, current_user, load_distribution

router = APIRouter(prefix="/api", tags=["fotos"])

MAX_PHOTOS_PER_DISTRIBUTION = 300


class PhotoPatch(BaseModel):
    caption: str | None = Field(None, max_length=300)
    in_report: bool | None = None
    circuit_id: uuid.UUID | None = None
    clear_circuit: bool = False


def _can_edit(acc: ProjectAccess) -> None:
    if Perm.LEGEND_EDIT not in acc.perms and Perm.MEASUREMENT_EDIT not in acc.perms:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung für diese Aktion.")


def photo_out(p: Photo, labels: dict) -> dict:
    return {
        "id": str(p.id), "distribution_id": str(p.distribution_id),
        "circuit_id": str(p.circuit_id) if p.circuit_id else None, "circuit_label": labels.get(p.circuit_id, ""),
        "caption": p.caption, "width": p.width, "height": p.height, "size": p.size, "in_report": p.in_report,
        "created_by": p.created_by_email, "created_at": p.created_at.isoformat() if p.created_at else None,
        "url": f"/api/photos/{p.id}/file", "thumb_url": f"/api/photos/{p.id}/file?thumb=true",
    }


def circuit_labels(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {c.id: " ".join(x for x in (c.bmk, c.description) if x)
            for c in db.scalars(select(Circuit).where(Circuit.id.in_(ids)))}


def photos_for(db: Session, distribution_id: uuid.UUID, report_only: bool = False) -> list[Photo]:
    q = select(Photo).where(Photo.distribution_id == distribution_id)
    if report_only:
        q = q.where(Photo.in_report.is_(True))
    return list(db.scalars(q.order_by(Photo.created_at)))


def _load(db: Session, user: User, photo_id: uuid.UUID) -> tuple[Photo, ProjectAccess]:
    p = db.get(Photo, photo_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Foto nicht gefunden.")
    _d, acc = load_distribution(db, user, p.distribution_id)
    return p, acc


@router.get("/distributions/{distribution_id}/photos")
def list_photos(distribution_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    items = photos_for(db, d.id)
    labels = circuit_labels(db, [p.circuit_id for p in items])
    return {"items": [photo_out(p, labels) for p in items], "permissions": sorted(x.value for x in acc.perms)}


@router.post("/distributions/{distribution_id}/photos", status_code=201)
async def upload_photo(distribution_id: uuid.UUID, file: UploadFile = File(...), caption: str = Form(""),
                       circuit_id: str = Form(""), user: User = Depends(current_user),
                       db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    _can_edit(acc)
    if len(photos_for(db, d.id)) >= MAX_PHOTOS_PER_DISTRIBUTION:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Zu viele Fotos für diese Verteilung.")
    cid = None
    if circuit_id:
        try:
            cid = uuid.UUID(circuit_id)
        except ValueError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ungültiger Stromkreis.") from e
        c = db.get(Circuit, cid)
        if not c or c.distribution_id != d.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Stromkreis gehört nicht zu dieser Verteilung.")
    up = await read_checked(file, {"jpeg", "png", "webp"})
    name, w, h, size = store_photo(d.company_id, up.data)
    p = Photo(company_id=d.company_id, distribution_id=d.id, circuit_id=cid, stored_name=name,
              caption=caption.strip()[:300], width=w, height=h, size=size, in_report=True,
              created_by_email=user.email)
    db.add(p)
    audit(db, "photo.upload", user=user, company_id=d.company_id, entity_type="distribution", entity_id=d.id,
          details={"size": size})
    db.commit()
    return photo_out(p, circuit_labels(db, [cid]))


@router.get("/photos/{photo_id}/file")
def photo_file(photo_id: uuid.UUID, thumb: bool = False, user: User = Depends(current_user),
               db: Session = Depends(get_db)) -> Response:
    p, _acc = _load(db, user, photo_id)
    data = read_photo(p.company_id, p.stored_name, thumb)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bilddatei fehlt.")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.patch("/photos/{photo_id}")
def update_photo(photo_id: uuid.UUID, data: PhotoPatch, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> dict:
    p, acc = _load(db, user, photo_id)
    _can_edit(acc)
    if data.caption is not None:
        p.caption = data.caption.strip()
    if data.in_report is not None:
        p.in_report = data.in_report
    if data.clear_circuit:
        p.circuit_id = None
    elif data.circuit_id:
        c = db.get(Circuit, data.circuit_id)
        if not c or c.distribution_id != p.distribution_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Stromkreis gehört nicht zu dieser Verteilung.")
        p.circuit_id = c.id
    db.commit()
    return photo_out(p, circuit_labels(db, [p.circuit_id]))


@router.delete("/photos/{photo_id}", status_code=204, response_class=Response, response_model=None)
def delete_photo(photo_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    p, acc = _load(db, user, photo_id)
    _can_edit(acc)
    company_id, name = p.company_id, p.stored_name
    audit(db, "photo.delete", user=user, company_id=company_id, entity_type="distribution",
          entity_id=p.distribution_id, details={"caption": p.caption})
    db.delete(p)
    db.commit()
    delete_photo_files(company_id, name)
