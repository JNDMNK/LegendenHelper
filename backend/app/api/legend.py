"""Legenden-Editor: Reihen (Hutschienen), Zeilen (Schutzorgane/Stromkreise), Reihenfolge, Kopf, Verlauf."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.permissions import Perm
from ..db import get_db
from ..models import ChangeLog, Circuit, Distribution, Rail, User
from ..services.changelog import log_change
from .deps import ProjectAccess, current_user, load_distribution

from ..importers.base import DEVICE_TYPES, POLES, RCD_TYPES  # noqa: E402

router = APIRouter(prefix="/api", tags=["legende"])

CIRCUIT_FIELDS = [
    "bmk", "rcd_ref", "description", "room", "device_type", "characteristic", "rated_current", "poles",
    "rcd_residual_ma", "rcd_type", "cable_type", "cable_cross_section", "cable_suggested", "notes", "hidden",
    "protocol_rated_current", "protocol_characteristic", "phase", "modules",
]
PHASES = ["", "L1", "L2", "L3", "L1-L3"]


# ---------------------------------------------------------------- Schemas
class CircuitFields(BaseModel):
    bmk: str | None = Field(None, max_length=50)
    rcd_ref: str | None = Field(None, max_length=50)
    description: str | None = Field(None, max_length=300)
    room: str | None = Field(None, max_length=200)
    device_type: str | None = None
    characteristic: str | None = Field(None, max_length=20)
    rated_current: str | None = Field(None, max_length=20)
    poles: str | None = None
    rcd_residual_ma: str | None = Field(None, max_length=20)
    rcd_type: str | None = None
    cable_type: str | None = Field(None, max_length=50)
    cable_cross_section: str | None = Field(None, max_length=30)
    cable_suggested: bool | None = None
    notes: str | None = Field(None, max_length=5000)
    hidden: bool | None = None
    protocol_rated_current: str | None = Field(None, max_length=20)
    protocol_characteristic: str | None = Field(None, max_length=20)
    phase: str | None = None
    modules: str | None = Field(None, max_length=10)

    @field_validator("phase")
    @classmethod
    def _phase(cls, v):
        if v is not None and v not in PHASES:
            raise ValueError("Ungültige Phase.")
        return v

    @field_validator("modules")
    @classmethod
    def _modules(cls, v):
        from ..services.pdf import parse_modules

        if v is not None and v.strip() and parse_modules(v) is None:
            raise ValueError("Breite in TE zwischen 0,5 und 24.")
        return v.strip() if v is not None else v

    @field_validator("device_type")
    @classmethod
    def _dt(cls, v):
        if v is not None and v not in DEVICE_TYPES:
            raise ValueError("Unbekannter Gerätetyp.")
        return v

    @field_validator("poles")
    @classmethod
    def _poles(cls, v):
        if v is not None and v not in POLES:
            raise ValueError("Ungültige Polzahl.")
        return v

    @field_validator("rcd_type")
    @classmethod
    def _rcd(cls, v):
        if v is not None and v not in RCD_TYPES:
            raise ValueError("Ungültiger RCD-Typ.")
        return v


class CircuitCreate(CircuitFields):
    id: uuid.UUID | None = None  # clientseitig vergebbar (Offline-Erfassung, idempotent)
    rail_id: uuid.UUID | None = None
    after_id: uuid.UUID | None = None  # direkt hinter dieser Zeile einfügen


class CircuitUpdate(CircuitFields):
    base_version: int | None = None  # optimistische Sperre: Version, auf der die Änderung beruht


class RailIn(BaseModel):
    name: str = Field("", max_length=100)


class OrderItem(BaseModel):
    id: uuid.UUID
    rail_id: uuid.UUID | None = None


class CircuitOrder(BaseModel):
    items: list[OrderItem]


class RailOrder(BaseModel):
    ids: list[uuid.UUID]


class LegendHeader(BaseModel):
    legend_installer: str | None = Field(None, max_length=200)
    legend_date: str | None = Field(None, max_length=20, pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    meter_number: str | None = Field(None, max_length=100)
    meter_reading: str | None = Field(None, max_length=100)
    notes: str | None = Field(None, max_length=5000)


# ---------------------------------------------------------------- Ausgabe
def circuit_out(c: Circuit) -> dict:
    out = {f: getattr(c, f) for f in CIRCUIT_FIELDS}
    out.update(
        id=str(c.id),
        rail_id=str(c.rail_id) if c.rail_id else None,
        position=c.position,
        version=c.version,
        source_key=c.source_key,
        updated_at=c.updated_at.isoformat() if c.updated_at else None,
    )
    return out


def rail_out(r: Rail) -> dict:
    return {"id": str(r.id), "name": r.name, "position": r.position}


def header_out(d: Distribution) -> dict:
    return {
        "legend_installer": d.legend_installer,
        "legend_date": d.legend_date,
        "meter_number": d.meter_number,
        "meter_reading": d.meter_reading,
        "notes": d.notes,
    }


def _circuit_label(c: Circuit) -> str:
    return " ".join(x for x in (c.bmk, c.description) if x).strip() or "(ohne Bezeichnung)"


# ---------------------------------------------------------------- Helfer
def _load_edit(db: Session, user: User, distribution_id: uuid.UUID) -> tuple[Distribution, ProjectAccess]:
    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.LEGEND_EDIT)
    return d, acc


def _load_circuit(db: Session, user: User, circuit_id: uuid.UUID) -> tuple[Circuit, Distribution]:
    c = db.get(Circuit, circuit_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Zeile nicht gefunden.")
    d, _ = _load_edit(db, user, c.distribution_id)
    return c, d


def _load_rail(db: Session, user: User, rail_id: uuid.UUID) -> tuple[Rail, Distribution]:
    r = db.get(Rail, rail_id)
    if not r:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reihe nicht gefunden.")
    d, _ = _load_edit(db, user, r.distribution_id)
    return r, d


def _rails(db: Session, d: Distribution) -> list[Rail]:
    return list(db.scalars(select(Rail).where(Rail.distribution_id == d.id).order_by(Rail.position, Rail.created_at)))


def _circuits(db: Session, d: Distribution) -> list[Circuit]:
    return list(
        db.scalars(select(Circuit).where(Circuit.distribution_id == d.id).order_by(Circuit.position, Circuit.created_at))
    )


def _ensure_rail(db: Session, d: Distribution, user: User) -> Rail:
    rails = _rails(db, d)
    if rails:
        return rails[-1]
    r = Rail(company_id=d.company_id, distribution_id=d.id, name="Reihe 1", position=0)
    db.add(r)
    db.flush()
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="rail", entity_id=r.id,
               action="create", user=user, label=r.name)
    return r


def _renumber(circuits: list[Circuit]) -> None:
    for i, c in enumerate(circuits):
        if c.position != i:
            c.position = i


def _check_rail(db: Session, d: Distribution, rail_id: uuid.UUID | None) -> None:
    if rail_id is None:
        return
    r = db.get(Rail, rail_id)
    if not r or r.distribution_id != d.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Reihe gehört nicht zu dieser Verteilung.")


def _touch(d: Distribution) -> None:
    d.updated_at = func.now()


# ---------------------------------------------------------------- Lesen
@router.get("/distributions/{distribution_id}/legend")
def get_legend(distribution_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    return {
        "distribution": {
            "id": str(d.id), "name": d.name, "location": d.location, "room": d.room,
            "project_id": str(d.project_id), "project_name": acc.project.name,
        },
        "header": header_out(d),
        "rails": [rail_out(r) for r in _rails(db, d)],
        "circuits": [circuit_out(c) for c in _circuits(db, d)],
        "permissions": sorted(p.value for p in acc.perms),
        "options": {"device_types": DEVICE_TYPES, "poles": POLES, "rcd_types": RCD_TYPES, "phases": PHASES},
    }


@router.get("/distributions/{distribution_id}/history")
def get_history(
    distribution_id: uuid.UUID,
    limit: int = 100,
    offset: int = 0,
    entity_id: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    d, _ = load_distribution(db, user, distribution_id)
    q = select(ChangeLog).where(ChangeLog.distribution_id == d.id)
    if entity_id:
        q = q.where(ChangeLog.entity_id == entity_id)
    rows = db.scalars(q.order_by(ChangeLog.id.desc()).limit(min(max(limit, 1), 500)).offset(max(offset, 0)))
    return [
        {
            "id": r.id, "entity_type": r.entity_type, "entity_id": r.entity_id, "entity_label": r.entity_label,
            "action": r.action, "changes": r.changes, "user_email": r.user_email,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


# ---------------------------------------------------------------- Kopf
@router.patch("/distributions/{distribution_id}/legend-header")
def update_header(
    distribution_id: uuid.UUID, data: LegendHeader, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    d, _ = _load_edit(db, user, distribution_id)
    changes = {}
    for k, v in data.model_dump(exclude_unset=True).items():
        if v is None or getattr(d, k) == v:
            continue
        changes[k] = (getattr(d, k), v)
        setattr(d, k, v)
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="legend_header", entity_id=d.id,
               action="update", user=user, label="Legendenkopf", changes=changes)
    db.commit()
    return header_out(d)


# ---------------------------------------------------------------- Reihen
@router.post("/distributions/{distribution_id}/rails", status_code=201)
def create_rail(
    distribution_id: uuid.UUID, data: RailIn, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    d, _ = _load_edit(db, user, distribution_id)
    rails = _rails(db, d)
    r = Rail(company_id=d.company_id, distribution_id=d.id, name=data.name.strip() or f"Reihe {len(rails) + 1}",
             position=len(rails))
    db.add(r)
    db.flush()
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="rail", entity_id=r.id,
               action="create", user=user, label=r.name)
    _touch(d)
    db.commit()
    return rail_out(r)


@router.patch("/rails/{rail_id}")
def update_rail(rail_id: uuid.UUID, data: RailIn, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    r, d = _load_rail(db, user, rail_id)
    name = data.name.strip()
    if name and name != r.name:
        log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="rail", entity_id=r.id,
                   action="update", user=user, label=name, changes={"name": (r.name, name)})
        r.name = name
        _touch(d)
        db.commit()
    return rail_out(r)


@router.delete("/rails/{rail_id}", status_code=204, response_class=Response, response_model=None)
def delete_rail(rail_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    """Löscht eine Reihe. Ihre Zeilen wandern an das Ende der vorherigen (bzw. nächsten) Reihe."""
    r, d = _load_rail(db, user, rail_id)
    rails = _rails(db, d)
    others = [x for x in rails if x.id != r.id]
    idx = next(i for i, x in enumerate(rails) if x.id == r.id)
    target = others[idx - 1] if idx > 0 and others else (others[0] if others else None)
    moved = [c for c in _circuits(db, d) if c.rail_id == r.id]
    for c in moved:
        c.rail_id = target.id if target else None
    db.flush()
    db.delete(r)
    for i, x in enumerate(others):
        x.position = i
    # Reihenfolge der Zeilen: verschobene ans Ende der Zielreihe
    circuits = _circuits(db, d)
    keep = [c for c in circuits if c not in moved]
    if target:
        last_idx = max((i for i, c in enumerate(keep) if c.rail_id == target.id), default=len(keep) - 1)
        keep[last_idx + 1:last_idx + 1] = moved
    else:
        keep += moved
    _renumber(keep)
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="rail", entity_id=r.id,
               action="delete", user=user, label=r.name,
               changes={"zeilen_verschoben": (len(moved), target.name if target else "")} if moved else None)
    _touch(d)
    db.commit()


@router.put("/distributions/{distribution_id}/rails/order")
def order_rails(
    distribution_id: uuid.UUID, data: RailOrder, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> list[dict]:
    d, _ = _load_edit(db, user, distribution_id)
    rails = {r.id: r for r in _rails(db, d)}
    if set(data.ids) != set(rails) or len(data.ids) != len(rails):
        raise HTTPException(status.HTTP_409_CONFLICT, "Die Reihen wurden zwischenzeitlich geändert. Bitte neu laden.")
    before = [rails[i].name for i in sorted(rails, key=lambda i: rails[i].position)]
    for pos, rid in enumerate(data.ids):
        rails[rid].position = pos
    after = [rails[i].name for i in data.ids]
    if before != after:
        log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="rail", entity_id="",
                   action="move", user=user, label="Reihenfolge der Reihen", changes={"reihen": (before, after)})
        _touch(d)
    db.commit()
    return [rail_out(rails[i]) for i in data.ids]


# ---------------------------------------------------------------- Zeilen
@router.post("/distributions/{distribution_id}/circuits", status_code=201)
def create_circuit(
    distribution_id: uuid.UUID, data: CircuitCreate, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    d, _ = _load_edit(db, user, distribution_id)
    if data.id is not None:
        existing = db.get(Circuit, data.id)
        if existing is not None:
            if existing.distribution_id != d.id:
                raise HTTPException(status.HTTP_409_CONFLICT, "Diese ID ist bereits vergeben.")
            return circuit_out(existing)  # idempotent (z. B. doppelt gesendete Offline-Änderung)
    circuits = _circuits(db, d)
    rail_id = data.rail_id
    after = None
    if data.after_id is not None:
        after = next((c for c in circuits if c.id == data.after_id), None)
        if after is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bezugszeile nicht gefunden.")
        rail_id = after.rail_id
    elif rail_id is None:
        rail_id = _ensure_rail(db, d, user).id
    _check_rail(db, d, rail_id)

    values = {k: v for k, v in data.model_dump(include=set(CIRCUIT_FIELDS)).items() if v is not None}
    values.setdefault("device_type", "LS")
    c = Circuit(company_id=d.company_id, distribution_id=d.id, rail_id=rail_id, **values)
    if data.id is not None:
        c.id = data.id
    if after is not None:
        idx = circuits.index(after) + 1
    else:
        same = [i for i, x in enumerate(circuits) if x.rail_id == rail_id]
        idx = (same[-1] + 1) if same else len(circuits)
    circuits.insert(idx, c)
    db.add(c)
    _renumber(circuits)
    try:
        db.flush()
    except IntegrityError:  # Primärschlüssel kollidiert mit einer (für uns unsichtbaren) fremden Zeile
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Diese ID ist bereits vergeben.")
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="circuit", entity_id=c.id,
               action="create", user=user, label=_circuit_label(c),
               changes={k: ("", v) for k, v in values.items() if v not in ("", False, "LS")})
    _touch(d)
    db.commit()
    return circuit_out(c)


@router.patch("/circuits/{circuit_id}")
def update_circuit(
    circuit_id: uuid.UUID, data: CircuitUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    c, d = _load_circuit(db, user, circuit_id)
    payload = data.model_dump(exclude_unset=True, include=set(CIRCUIT_FIELDS))
    payload = {k: v for k, v in payload.items() if v is not None}
    changes = {k: (getattr(c, k), v) for k, v in payload.items() if getattr(c, k) != v}
    if data.base_version is not None and data.base_version != c.version and changes:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"message": "Die Zeile wurde zwischenzeitlich von jemand anderem geändert.", "current": circuit_out(c)},
        )
    if changes:
        for k, (_, v) in changes.items():
            setattr(c, k, v)
        c.version += 1
        log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="circuit", entity_id=c.id,
                   action="update", user=user, label=_circuit_label(c), changes=changes)
        _touch(d)
        db.commit()
    return circuit_out(c)


@router.delete("/circuits/{circuit_id}", status_code=204, response_class=Response, response_model=None)
def delete_circuit(circuit_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    c, d = _load_circuit(db, user, circuit_id)
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="circuit", entity_id=c.id,
               action="delete", user=user, label=_circuit_label(c),
               changes={k: (getattr(c, k), "") for k in CIRCUIT_FIELDS if getattr(c, k) not in ("", False, None)})
    db.delete(c)
    db.flush()
    _renumber(_circuits(db, d))
    _touch(d)
    db.commit()


@router.post("/circuits/{circuit_id}/duplicate", status_code=201)
def duplicate_circuit(circuit_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    c, d = _load_circuit(db, user, circuit_id)
    circuits = _circuits(db, d)
    copy = Circuit(
        company_id=d.company_id, distribution_id=d.id, rail_id=c.rail_id,
        **{k: getattr(c, k) for k in CIRCUIT_FIELDS},
    )
    circuits.insert(circuits.index(c) + 1, copy)
    db.add(copy)
    _renumber(circuits)
    db.flush()
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="circuit", entity_id=copy.id,
               action="duplicate", user=user, label=_circuit_label(copy), changes={"kopie_von": ("", _circuit_label(c))})
    _touch(d)
    db.commit()
    return circuit_out(copy)


@router.put("/distributions/{distribution_id}/circuits/order")
def order_circuits(
    distribution_id: uuid.UUID, data: CircuitOrder, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> list[dict]:
    """Setzt Reihenfolge und Reihenzuordnung aller Zeilen auf einmal (Ergebnis von Drag & Drop)."""
    d, _ = _load_edit(db, user, distribution_id)
    circuits = {c.id: c for c in _circuits(db, d)}
    before_ids = list(circuits)
    ids = [i.id for i in data.items]
    if set(ids) != set(circuits) or len(ids) != len(circuits):
        raise HTTPException(status.HTTP_409_CONFLICT, "Die Legende wurde zwischenzeitlich geändert. Bitte neu laden.")
    rail_ids = {r.id: r.name for r in _rails(db, d)}
    moved = []
    for pos, item in enumerate(data.items):
        if item.rail_id is not None and item.rail_id not in rail_ids:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Reihe gehört nicht zu dieser Verteilung.")
        c = circuits[item.id]
        if c.rail_id != item.rail_id:
            moved.append((c, c.rail_id, item.rail_id))
            c.rail_id = item.rail_id
        c.position = pos
    changed = bool(moved) or before_ids != ids
    for c, old, new in moved:
        log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="circuit", entity_id=c.id,
                   action="move", user=user, label=_circuit_label(c),
                   changes={"reihe": (rail_ids.get(old, ""), rail_ids.get(new, ""))})
    if changed and not moved:
        log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="circuit", entity_id="",
                   action="move", user=user, label="Reihenfolge geändert")
    if changed:
        _touch(d)
    db.commit()
    return [circuit_out(circuits[i]) for i in ids]
