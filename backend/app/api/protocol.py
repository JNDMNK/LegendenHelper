"""Messprotokoll (Prüfprotokoll nach DIN VDE 0100-600): Kopf, Besichtigen/Erproben, Messwerte, Unterschriften."""
from __future__ import annotations

import base64
import binascii
import io
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.permissions import Perm
from ..db import get_db
from ..models import Circuit, Company, Distribution, Inspection, Measurement, User
from ..services import protocol as proto
from ..services.audit import audit
from ..services.changelog import log_change
from .deps import ProjectAccess, current_user, load_distribution

router = APIRouter(prefix="/api", tags=["messprotokoll"])

MAX_SIGNATURE_BYTES = 300 * 1024


# ---------------------------------------------------------------- Schemas
class InspectionCreate(BaseModel):
    copy_from: uuid.UUID | None = None  # Kopfdaten eines früheren Protokolls übernehmen


class InspectionPatch(BaseModel):
    number: str | None = Field(None, max_length=50)
    header: dict | None = None
    base_version: int | None = None


class MeasurementIn(BaseModel):
    values: dict[str, str | None]
    base_version: int | None = None


class SignatureIn(BaseModel):
    role: str = Field(pattern="^(pruefer|auftraggeber)$")
    name: str = Field(min_length=1, max_length=200)
    place: str = Field("", max_length=200)
    date: str = Field("", max_length=20)
    image: str = Field(max_length=MAX_SIGNATURE_BYTES * 4 // 3 + 100)  # data:image/png;base64,...


# ---------------------------------------------------------------- Helfer
def _label(c: Circuit) -> str:
    return " ".join(x for x in (c.bmk, c.description) if x).strip()[:300]


def _load(db: Session, user: User, inspection_id: uuid.UUID) -> tuple[Inspection, Distribution, ProjectAccess]:
    insp = db.get(Inspection, inspection_id)
    if not insp:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Protokoll nicht gefunden.")
    d, acc = load_distribution(db, user, insp.distribution_id)
    return insp, d, acc


def _editable(insp: Inspection, acc: ProjectAccess) -> None:
    acc.require(Perm.MEASUREMENT_EDIT)
    if insp.status == "abgeschlossen":
        raise HTTPException(status.HTTP_409_CONFLICT, "Das Protokoll ist abgeschlossen. Zum Ändern bitte wieder öffnen.")


def _limits(db: Session, d: Distribution) -> dict:
    company = db.get(Company, d.company_id)
    return proto.limits_for(company.settings if company else {})


def _u0(insp: Inspection, limits: dict) -> float:
    return proto.u0_from((insp.header or {}).get("netz_u", ""), limits["u0"])


def _circuits(db: Session, d: Distribution) -> list[Circuit]:
    return list(db.scalars(select(Circuit).where(Circuit.distribution_id == d.id, Circuit.hidden.is_(False))
                           .order_by(Circuit.position, Circuit.created_at)))


def _circuit_brief(c: Circuit) -> dict:
    return {
        "id": str(c.id), "bmk": c.bmk, "rcd_ref": c.rcd_ref, "description": c.description,
        "device_type": c.device_type, "characteristic": c.characteristic, "rated_current": c.rated_current,
        "poles": c.poles, "rcd_residual_ma": c.rcd_residual_ma, "rcd_type": c.rcd_type, "cable_type": c.cable_type,
        "cable_cross_section": c.cable_cross_section, "rail_id": str(c.rail_id) if c.rail_id else None,
        "protocol_rated_current": c.protocol_rated_current, "protocol_characteristic": c.protocol_characteristic,
        "is_rcd": proto.is_rcd(c), "rcd_protected": proto.rcd_protected(c),
    }


class _Snap:
    """Stromkreis-Stand aus dem Abschluss-Schnappschuss (für abgeschlossene Protokolle)."""

    def __init__(self, data: dict):
        self.__dict__.update(data)


def measurement_out(m: Measurement | None, c, limits: dict, u0: float) -> dict:
    values = dict(m.values) if m else {}
    return {
        "id": str(m.id) if m else None,
        "values": values,
        "derived": proto.derive(values, u0),
        "evaluation": proto.evaluate(proto.protocol_view(c), values, limits, u0),
        "version": m.version if m else 0,
        "updated_by": m.updated_by_email if m else "",
        "updated_at": m.updated_at.isoformat() if m and m.updated_at else None,
    }


def inspection_brief(insp: Inspection) -> dict:
    h = insp.header or {}
    return {
        "id": str(insp.id), "number": insp.number, "status": insp.status, "version": insp.version,
        "pruefer": h.get("pruefer", ""), "beginn": h.get("beginn", ""), "anlass": h.get("anlass", ""),
        "ergebnis": h.get("ergebnis", ""), "signed": sorted(insp.signatures or {}),
        "created_at": insp.created_at.isoformat() if insp.created_at else None,
        "updated_at": insp.updated_at.isoformat() if insp.updated_at else None,
        "closed_at": insp.closed_at.isoformat() if insp.closed_at else None,
        "closed_by": insp.closed_by_email,
    }


def _signatures_out(sig: dict) -> dict:
    return {k: {kk: vv for kk, vv in v.items()} for k, v in (sig or {}).items()}


def previous_values(db: Session, insp: Inspection) -> tuple[dict | None, dict]:
    """Letztes abgeschlossenes Protokoll derselben Verteilung vor diesem: (Kurzinfo, {circuit_id: Messwerte})."""
    q = select(Inspection).where(Inspection.distribution_id == insp.distribution_id, Inspection.id != insp.id,
                                 Inspection.status == "abgeschlossen")
    if insp.status == "abgeschlossen" and insp.closed_at:
        q = q.where(Inspection.closed_at < insp.closed_at)
    prev = db.scalar(q.order_by(Inspection.closed_at.desc().nulls_last()).limit(1))
    if not prev:
        return None, {}
    vals = {str(m.circuit_id): {k: v for k, v in (m.values or {}).items() if k in proto.VALUE_FIELDS and v}
            for m in prev.measurements if m.circuit_id}
    info = {"id": str(prev.id), "number": prev.number,
            "date": (prev.header or {}).get("beginn", "") or (prev.closed_at.date().isoformat() if prev.closed_at
                                                              else "")}
    return info, {k: v for k, v in vals.items() if v}


def inspection_full(db: Session, insp: Inspection, d: Distribution, acc: ProjectAccess) -> dict:
    limits = _limits(db, d)
    u0 = _u0(insp, limits)
    by_circuit = {m.circuit_id: m for m in insp.measurements}
    rows = []
    if insp.status == "abgeschlossen" and insp.snapshot.get("circuits") is not None:
        for sc in insp.snapshot["circuits"]:
            c = _Snap(sc)
            m = by_circuit.get(uuid.UUID(sc["id"])) if sc.get("id") else None
            rows.append({"circuit": sc, **measurement_out(m, c, limits, u0)})
    else:
        seen = set()
        for c in _circuits(db, d):
            seen.add(c.id)
            rows.append({"circuit": _circuit_brief(c), **measurement_out(by_circuit.get(c.id), c, limits, u0)})
        # Messwerte zu inzwischen gelöschten oder ausgeblendeten Zeilen nicht verlieren
        for m in insp.measurements:
            if m.circuit_id not in seen and any(str(v).strip() for v in m.values.values()):
                c = db.get(Circuit, m.circuit_id) if m.circuit_id else None
                brief = _circuit_brief(c) if c else {"id": None, "bmk": "", "description": m.label, "device_type": "",
                                                      "characteristic": "", "rated_current": "", "rcd_ref": "",
                                                      "rcd_residual_ma": "", "is_rcd": False, "rcd_protected": False}
                brief["orphan"] = True
                rows.append({"circuit": brief, **measurement_out(m, c or _Snap(brief), limits, u0)})
    fails = sum(1 for r in rows if r["evaluation"]["_row"]["status"] == "fail")
    measured = sum(1 for r in rows if r["evaluation"]["_row"]["status"] != "empty")
    prev_info, prev_vals = previous_values(db, insp)
    for r in rows:
        cid = r["circuit"].get("id")
        r["previous"] = prev_vals.get(cid, {}) if cid else {}
    return {
        **inspection_brief(insp),
        "header": insp.header or {},
        "signatures": _signatures_out(insp.signatures),
        "distribution": {"id": str(d.id), "name": d.name, "project_id": str(d.project_id),
                         "project_name": acc.project.name, "net_form": d.net_form.value,
                         "company_id": str(d.company_id)},
        "rows": rows,
        "previous": prev_info,
        "summary": {"circuits": len(rows), "measured": measured, "fails": fails,
                    "problems": proto.header_problems(insp.header or {})},
        "limits": limits, "u0": u0,
        "defaults": project_defaults(db, d, acc),
        "permissions": sorted(p.value for p in acc.perms),
    }


def project_defaults(db: Session, d: Distribution, acc: ProjectAccess) -> dict:
    """Kopfdaten, die aus Projekt und Firma kommen (Vorbelegung und „Aus Projekt übernehmen“)."""
    p = acc.project
    addr = ", ".join(x for x in (p.street, " ".join(y for y in (p.zip_code, p.city) if y)) if x)
    cust_addr = ", ".join(x for x in (p.customer_street, " ".join(y for y in (p.customer_zip, p.customer_city) if y))
                          if x)
    company = db.get(Company, d.company_id)
    return {
        "kunden_nr": p.customer_number or "", "auftrag_nr": p.number or "", "auftraggeber": ", ".join(x for x in (p.customer, cust_addr) if x),
        "objekt": p.name or "", "objekt_adresse": addr, "beauftragter": company.name if company else "",
    }


def _default_header(db: Session, d: Distribution, acc: ProjectAccess, user: User) -> dict:
    from ..services.due import add_months, reminder_settings

    interval = reminder_settings(db.get(Company, d.company_id))["interval_months"]
    return {
        "naechster_termin": add_months(date.today(), interval),
        **project_defaults(db, d, acc),
        "anlage": " – ".join(x for x in (d.name, d.location, d.room) if x),
        "pruefung_nach": ["vde0100_600"], "anlass": "neuanlage", "beginn": date.today().isoformat(),
        "pruefer": user.name if getattr(user, "name", "") else "", "netz_u": "230/400", "netzform": d.net_form.value,
        "checks": {},
    }


def _next_number(db: Session, d: Distribution) -> str:
    n = db.scalar(select(func.count()).select_from(Inspection).where(Inspection.company_id == d.company_id)) or 0
    return f"{date.today().year}-{n + 1:04d}"


def _check_signature(image: str) -> str:
    prefix = "data:image/png;base64,"
    if not image.startswith(prefix):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unterschrift muss ein PNG-Bild sein.")
    try:
        raw = base64.b64decode(image[len(prefix):], validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unterschrift ist beschädigt.") from e
    if len(raw) > MAX_SIGNATURE_BYTES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unterschrift ist zu groß.")
    from PIL import Image

    try:
        img = Image.open(io.BytesIO(raw))
        img.verify()
        if img.format != "PNG" or img.width > 2000 or img.height > 1000:
            raise ValueError
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unterschrift ist kein gültiges PNG-Bild.") from e
    return image


def _mark_measured(db: Session, insp: Inspection) -> None:
    """Zeilen mit Messwerten vor dem Löschen beim Re-Import schützen."""
    ids = [m.circuit_id for m in insp.measurements if m.circuit_id and any(str(v).strip() for v in m.values.values())]
    if not ids:
        return
    for c in db.scalars(select(Circuit).where(Circuit.id.in_(ids))):
        if not (c.source_data or {}).get("has_measurements"):
            c.source_data = {**(c.source_data or {}), "has_measurements": True}


# ---------------------------------------------------------------- Endpunkte
@router.get("/protocol/definition")
def get_definition(user: User = Depends(current_user)) -> dict:
    return proto.definition()


@router.get("/distributions/{distribution_id}/inspections")
def list_inspections(distribution_id: uuid.UUID, user: User = Depends(current_user),
                     db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    items = db.scalars(select(Inspection).where(Inspection.distribution_id == d.id)
                       .order_by(Inspection.created_at.desc()))
    return {"items": [inspection_brief(i) for i in items], "permissions": sorted(p.value for p in acc.perms),
            "distribution": {"id": str(d.id), "name": d.name, "project_id": str(d.project_id),
                             "project_name": acc.project.name}}


@router.post("/distributions/{distribution_id}/inspections", status_code=201)
def create_inspection(distribution_id: uuid.UUID, data: InspectionCreate, user: User = Depends(current_user),
                      db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.MEASUREMENT_EDIT)
    header = _default_header(db, d, acc, user)
    if data.copy_from:
        src = db.get(Inspection, data.copy_from)
        if not src or src.distribution_id != d.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Vorlage-Protokoll gehört nicht zu dieser Verteilung.")
        keep = {k: v for k, v in (src.header or {}).items()
                if k not in ("beginn", "ende", "ergebnis", "plakette", "konform", "maengel", "checks",
                             "ag_uebernommen", "ag_zustandsbericht", "naechster_termin")}
        header = {**header, **keep, "anlass": "wiederholung", "beginn": date.today().isoformat()}
    insp = Inspection(company_id=d.company_id, distribution_id=d.id, number=_next_number(db, d), header=header,
                      signatures={}, snapshot={}, created_by_id=user.id)
    db.add(insp)
    db.flush()
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="inspection", entity_id=insp.id,
               action="create", user=user, label=f"Prüfprotokoll {insp.number}")
    db.commit()
    db.refresh(insp)
    return inspection_full(db, insp, d, acc)


@router.get("/inspections/{inspection_id}")
def get_inspection(inspection_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    insp, d, acc = _load(db, user, inspection_id)
    return inspection_full(db, insp, d, acc)


@router.patch("/inspections/{inspection_id}")
def update_inspection(inspection_id: uuid.UUID, data: InspectionPatch, user: User = Depends(current_user),
                      db: Session = Depends(get_db)) -> dict:
    insp, d, acc = _load(db, user, inspection_id)
    _editable(insp, acc)
    try:
        header = proto.clean_header(data.header or {})
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e
    new = proto.merge_header(insp.header, header)
    changes = {k: (insp.header.get(k, ""), v) for k, v in new.items() if insp.header.get(k) != v}
    if data.number is not None and data.number != insp.number:
        changes["number"] = (insp.number, data.number)
    if changes:
        insp.header = new
        if data.number is not None:
            insp.number = data.number.strip()
        insp.version += 1
        log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="inspection", entity_id=insp.id,
                   action="update", user=user, label=f"Prüfprotokoll {insp.number}",
                   changes={k: v for k, v in changes.items() if k != "checks"}
                   | ({"checks": ("", "geändert")} if "checks" in changes else {}))
        db.commit()
    return {**inspection_brief(insp), "header": insp.header,
            "summary_problems": proto.header_problems(insp.header), "u0": _u0(insp, _limits(db, d))}


@router.put("/inspections/{inspection_id}/measurements/{circuit_id}")
def save_measurement(inspection_id: uuid.UUID, circuit_id: uuid.UUID, data: MeasurementIn,
                     user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    insp, d, acc = _load(db, user, inspection_id)
    _editable(insp, acc)
    c = db.get(Circuit, circuit_id)
    if not c or c.distribution_id != d.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stromkreis nicht gefunden.")
    clean: dict[str, str] = {}
    for k, v in data.values.items():
        if k not in proto.ALL_VALUE_KEYS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unbekanntes Messfeld „{k}“.")
        try:
            clean[k] = proto.normalize_value(k, v)
        except ValueError as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e
    m = db.scalar(select(Measurement).where(Measurement.inspection_id == insp.id, Measurement.circuit_id == c.id))
    if m is None:
        m = Measurement(company_id=d.company_id, inspection_id=insp.id, circuit_id=c.id, label=_label(c), values={},
                        version=0)
        db.add(m)
    elif data.base_version is not None and data.base_version != m.version:
        conflicts = [k for k, v in clean.items() if m.values.get(k, "") not in ("", v)]
        if conflicts:
            limits = _limits(db, d)
            raise HTTPException(status.HTTP_409_CONFLICT, detail={
                "message": "Die Messwerte wurden zwischenzeitlich von jemand anderem geändert.",
                "current": measurement_out(m, c, limits, _u0(insp, limits))})
    old = dict(m.values or {})
    values = {**old, **clean}
    values = {k: v for k, v in values.items() if v != ""}
    changes = {k: (old.get(k, ""), values.get(k, "")) for k in set(old) | set(values) if old.get(k) != values.get(k)}
    if changes:
        m.values = values
        m.label = _label(c)
        m.version += 1
        m.updated_by_email = user.email
        m.updated_at = datetime.now(timezone.utc)
        db.flush()
        if values and not (c.source_data or {}).get("has_measurements"):
            c.source_data = {**(c.source_data or {}), "has_measurements": True}
        insp.updated_at = func.now()
        log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="measurement", entity_id=c.id,
                   action="update", user=user, label=f"Messung {_label(c)}", changes=changes)
        db.commit()
    limits = _limits(db, d)
    return {"circuit_id": str(c.id), **measurement_out(m, c, limits, _u0(insp, limits))}


@router.post("/inspections/{inspection_id}/sign")
def sign_inspection(inspection_id: uuid.UUID, data: SignatureIn, user: User = Depends(current_user),
                    db: Session = Depends(get_db)) -> dict:
    insp, d, acc = _load(db, user, inspection_id)
    _editable(insp, acc)
    acc.require(Perm.REPORT_SIGN)
    image = _check_signature(data.image)
    insp.signatures = {**(insp.signatures or {}), data.role: {
        "name": data.name.strip(), "place": data.place.strip(), "date": data.date or date.today().isoformat(),
        "image": image, "signed_at": datetime.now(timezone.utc).isoformat(), "user_email": user.email}}
    insp.version += 1
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="inspection", entity_id=insp.id,
               action="sign", user=user, label=f"Prüfprotokoll {insp.number}",
               changes={"unterschrift_" + data.role: ("", data.name.strip())})
    db.commit()
    return {**inspection_brief(insp), "signatures": _signatures_out(insp.signatures)}


@router.delete("/inspections/{inspection_id}/sign/{role}")
def remove_signature(inspection_id: uuid.UUID, role: str, user: User = Depends(current_user),
                     db: Session = Depends(get_db)) -> dict:
    insp, d, acc = _load(db, user, inspection_id)
    _editable(insp, acc)
    acc.require(Perm.REPORT_SIGN)
    if role in (insp.signatures or {}):
        insp.signatures = {k: v for k, v in insp.signatures.items() if k != role}
        insp.version += 1
        log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="inspection", entity_id=insp.id,
                   action="update", user=user, label=f"Prüfprotokoll {insp.number}",
                   changes={"unterschrift_" + role: ("vorhanden", "entfernt")})
        db.commit()
    return {**inspection_brief(insp), "signatures": _signatures_out(insp.signatures)}


@router.post("/inspections/{inspection_id}/close")
def close_inspection(inspection_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    insp, d, acc = _load(db, user, inspection_id)
    _editable(insp, acc)
    acc.require(Perm.REPORT_SIGN)
    h = insp.header or {}
    missing = []
    if not h.get("ergebnis"):
        missing.append("Prüfergebnis")
    if not h.get("konform"):
        missing.append("Erklärung der Prüfperson (entspricht / entspricht nicht den Regeln)")
    if "pruefer" not in (insp.signatures or {}):
        missing.append("Unterschrift der Prüfperson")
    if missing:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Zum Abschließen fehlt: " + ", ".join(missing) + ".")
    circuits = _circuits(db, d)
    snap = [_circuit_brief(c) for c in circuits]
    for m in insp.measurements:  # gelöschte/ausgeblendete Zeilen mit Messwerten behalten
        if m.circuit_id not in {c.id for c in circuits} and m.values:
            snap.append({"id": str(m.circuit_id) if m.circuit_id else None, "bmk": "", "description": m.label,
                         "device_type": "", "characteristic": "", "rated_current": "", "rcd_ref": "",
                         "rcd_residual_ma": "", "poles": "", "rcd_type": "", "cable_type": "",
                         "cable_cross_section": "", "is_rcd": False, "rcd_protected": False, "orphan": True})
    insp.snapshot = {"circuits": snap, "taken_at": datetime.now(timezone.utc).isoformat()}
    _mark_measured(db, insp)
    insp.status = "abgeschlossen"
    insp.closed_at = datetime.now(timezone.utc)
    insp.closed_by_email = user.email
    insp.version += 1
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="inspection", entity_id=insp.id,
               action="close", user=user, label=f"Prüfprotokoll {insp.number}")
    audit(db, "inspection.close", user=user, company_id=d.company_id, entity_type="inspection", entity_id=insp.id,
          details={"number": insp.number, "distribution": d.name})
    from .defects import sync_inspection

    db.flush()
    sync_inspection(db, insp, d, acc, user)  # Mängelliste aus dem abgeschlossenen Stand
    db.commit()
    return inspection_full(db, insp, d, acc)


@router.post("/inspections/{inspection_id}/reopen")
def reopen_inspection(inspection_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    insp, d, acc = _load(db, user, inspection_id)
    acc.require(Perm.PROJECT_EDIT)
    if insp.status != "abgeschlossen":
        raise HTTPException(status.HTTP_409_CONFLICT, "Das Protokoll ist nicht abgeschlossen.")
    insp.status = "entwurf"
    insp.signatures = {}  # Unterschriften gelten nur für den abgeschlossenen Stand
    insp.snapshot = {}
    insp.closed_at = None
    insp.closed_by_email = ""
    insp.version += 1
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="inspection", entity_id=insp.id,
               action="reopen", user=user, label=f"Prüfprotokoll {insp.number}")
    audit(db, "inspection.reopen", user=user, company_id=d.company_id, entity_type="inspection", entity_id=insp.id,
          details={"number": insp.number, "distribution": d.name})
    db.commit()
    return inspection_full(db, insp, d, acc)


@router.delete("/inspections/{inspection_id}", status_code=204, response_class=Response, response_model=None)
def delete_inspection(inspection_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    insp, d, acc = _load(db, user, inspection_id)
    if insp.status == "abgeschlossen":
        acc.require(Perm.PROJECT_DELETE)
    else:
        acc.require(Perm.MEASUREMENT_EDIT)
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="inspection", entity_id=insp.id,
               action="delete", user=user, label=f"Prüfprotokoll {insp.number}")
    audit(db, "inspection.delete", user=user, company_id=d.company_id, entity_type="inspection", entity_id=insp.id,
          details={"number": insp.number, "distribution": d.name, "status": insp.status})
    db.delete(insp)
    db.commit()
