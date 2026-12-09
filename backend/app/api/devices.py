"""Messgeräte der Firma (Auswahl im Prüfprotokoll unter „Verwendete Messgeräte“)."""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm, has_company_perm
from ..db import get_db
from ..models import Company, MeasuringDevice, User
from ..services.audit import audit
from .deps import client_ip, current_user

router = APIRouter(prefix="/api", tags=["messgeraete"])


class DeviceIn(BaseModel):
    manufacturer: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=100)
    serial_number: str = Field("", max_length=100)
    calibrated_until: date | None = None
    note: str = Field("", max_length=500)
    active: bool = True

    @field_validator("manufacturer", "model", "serial_number", "note")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class DeviceUpdate(BaseModel):
    manufacturer: str | None = Field(None, min_length=1, max_length=100)
    model: str | None = Field(None, min_length=1, max_length=100)
    serial_number: str | None = Field(None, max_length=100)
    calibrated_until: date | None = None
    note: str | None = Field(None, max_length=500)
    active: bool | None = None

    @field_validator("manufacturer", "model", "serial_number", "note")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v


def device_out(d: MeasuringDevice) -> dict:
    return {
        "id": str(d.id), "manufacturer": d.manufacturer, "model": d.model, "serial_number": d.serial_number,
        "calibrated_until": d.calibrated_until.isoformat() if d.calibrated_until else None,
        "calibration_due": bool(d.calibrated_until and d.calibrated_until < date.today()),
        "note": d.note, "active": d.active,
    }


def _company(db: Session, user: User, company_id: uuid.UUID) -> Company:
    """Lesen dürfen alle aktiven Nutzer der Firma (Monteure brauchen die Auswahl im Protokoll)."""
    if not user.is_superadmin and (not user.active or user.company_id != company_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    c = db.get(Company, company_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    return c


def _require_edit(user: User) -> None:
    if not has_company_perm(user, Perm.DEVICES_EDIT):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung, Messgeräte zu verwalten.")


def _get(db: Session, c: Company, device_id: uuid.UUID) -> MeasuringDevice:
    d = db.get(MeasuringDevice, device_id)
    if not d or d.company_id != c.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Messgerät nicht gefunden.")
    return d


@router.get("/companies/{company_id}/devices")
def list_devices(company_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    c = _company(db, user, company_id)
    items = db.scalars(select(MeasuringDevice).where(MeasuringDevice.company_id == c.id)
                       .order_by(MeasuringDevice.manufacturer, MeasuringDevice.model, MeasuringDevice.serial_number))
    return {"items": [device_out(d) for d in items], "can_edit": has_company_perm(user, Perm.DEVICES_EDIT)}


@router.post("/companies/{company_id}/devices", status_code=201)
def create_device(company_id: uuid.UUID, data: DeviceIn, request: Request, user: User = Depends(current_user),
                  db: Session = Depends(get_db)) -> dict:
    _require_edit(user)
    c = _company(db, user, company_id)
    d = MeasuringDevice(company_id=c.id, **data.model_dump())
    db.add(d)
    db.flush()
    audit(db, "device.created", user=user, company_id=c.id, entity_type="device", entity_id=d.id,
          details={"manufacturer": d.manufacturer, "model": d.model, "serial_number": d.serial_number},
          ip=client_ip(request))
    db.commit()
    return device_out(d)


@router.patch("/companies/{company_id}/devices/{device_id}")
def update_device(company_id: uuid.UUID, device_id: uuid.UUID, data: DeviceUpdate, request: Request,
                  user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    _require_edit(user)
    c = _company(db, user, company_id)
    d = _get(db, c, device_id)
    changes = data.model_dump(exclude_unset=True)
    for k in ("manufacturer", "model", "active"):
        if k in changes and changes[k] is None:
            del changes[k]
    for k in ("serial_number", "note"):
        if k in changes and changes[k] is None:
            changes[k] = ""
    for k, v in changes.items():
        setattr(d, k, v)
    audit(db, "device.updated", user=user, company_id=c.id, entity_type="device", entity_id=d.id,
          details={k: (v.isoformat() if isinstance(v, date) else v) for k, v in changes.items()},
          ip=client_ip(request))
    db.commit()
    return device_out(d)


@router.delete("/companies/{company_id}/devices/{device_id}", status_code=204, response_class=Response,
               response_model=None)
def delete_device(company_id: uuid.UUID, device_id: uuid.UUID, request: Request, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """Löschen ändert keine Protokolle: dort stehen Fabrikat und Typ als Text."""
    _require_edit(user)
    c = _company(db, user, company_id)
    d = _get(db, c, device_id)
    audit(db, "device.deleted", user=user, company_id=c.id, entity_type="device", entity_id=d.id,
          details={"manufacturer": d.manufacturer, "model": d.model, "serial_number": d.serial_number},
          ip=client_ip(request))
    db.delete(d)
    db.commit()
    return Response(status_code=204)
