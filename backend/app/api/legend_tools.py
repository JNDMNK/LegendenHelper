"""Legende: Beschriftungsstreifen (PDF), Vorlagen speichern/anwenden, Legende aus anderer Verteilung kopieren."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm
from ..db import get_db
from ..models import Circuit, CompanyRole, Distribution, LegendTemplate, Rail, User
from ..services import pdf
from ..services.changelog import log_change
from .deps import current_user, load_distribution
from .legend import CIRCUIT_FIELDS, _circuits, _load_edit, _rails, _touch

router = APIRouter(prefix="/api", tags=["legende"])

MAX_TEMPLATE_CIRCUITS = 500


# ---------------------------------------------------------------- Beschriftungsstreifen
def rating_text(c: Circuit) -> str:
    """Kurzangabe für den Streifen: „B16“, „40A 30mA A“, „C16 30mA“ …"""
    inn = (c.rated_current or "").strip()
    idn = (c.rcd_residual_ma or "").strip()
    if c.device_type == "RCD":
        return " ".join(x for x in (inn and f"{inn}A", idn and f"{idn}mA", c.rcd_type) if x)
    if c.device_type in ("LS", "RCBO"):
        base = f"{c.characteristic}{inn}" if inn else c.characteristic
        return " ".join(x for x in (base, c.device_type == "RCBO" and idn and f"{idn}mA") if x)
    return f"{inn}A" if inn else ""


def strip_cell(c: Circuit) -> pdf.StripCell:
    te = pdf.parse_modules(c.modules) or pdf.default_modules(c.device_type, c.poles)
    if c.hidden:
        return pdf.StripCell(modules=te, blank=True)
    return pdf.StripCell(modules=te, bmk=c.bmk, text=c.description, rating=rating_text(c))


@router.get("/distributions/{distribution_id}/strips.pdf")
def label_strips(distribution_id: uuid.UUID, pitch: float = 18.0, height: float = 12.0, rating: bool = True,
                 download: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    from .export import _filename, _pdf_response

    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.PDF_EXPORT)
    if pitch not in (17.5, 18.0) or not 6 <= height <= 30:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ungültiges Streifenformat.")
    rails = _rails(db, d)
    circuits = _circuits(db, d)
    by_rail: dict = {r.id: [] for r in rails}
    loose = []
    for c in circuits:
        (by_rail[c.rail_id] if c.rail_id in by_rail else loose).append(c)
    out = [pdf.StripRail(name=r.name or f"Reihe {i + 1}", cells=[strip_cell(c) for c in by_rail[r.id]])
           for i, r in enumerate(rails) if by_rail[r.id]]
    if loose:
        out.append(pdf.StripRail(name="Ohne Reihe", cells=[strip_cell(c) for c in loose]))
    data = pdf.render_strips(f"{acc.project.name} – {d.name}", out, pitch=pitch, height=height, show_rating=rating)
    return _pdf_response(data, _filename("Beschriftungsstreifen", d.name), download)


# ---------------------------------------------------------------- Vorlagen
def legend_snapshot(db: Session, d: Distribution) -> dict:
    """Reihen + Zeilen einer Verteilung als portable Struktur (ohne IDs und Importbezug)."""
    rails = _rails(db, d)
    circuits = _circuits(db, d)
    by_rail: dict = {r.id: [] for r in rails}
    loose = []
    for c in circuits:
        row = {f: getattr(c, f) for f in CIRCUIT_FIELDS}
        (by_rail[c.rail_id] if c.rail_id in by_rail else loose).append(row)
    out = [{"name": r.name, "circuits": by_rail[r.id]} for r in rails]
    if loose:
        out.append({"name": "Ohne Reihe", "circuits": loose})
    return {"rails": out}


def _count(data: dict) -> int:
    return sum(len(r.get("circuits") or []) for r in data.get("rails") or [])


def template_out(t: LegendTemplate) -> dict:
    return {
        "id": str(t.id), "name": t.name, "description": t.description, "circuit_count": t.circuit_count,
        "rails": [r.get("name", "") for r in (t.data or {}).get("rails", [])],
        "created_by": t.created_by_email, "created_at": t.created_at.isoformat() if t.created_at else None,
        "created_by_id": str(t.created_by_id) if t.created_by_id else None,
    }


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=1000)


class ApplyIn(BaseModel):
    template_id: uuid.UUID | None = None
    source_distribution_id: uuid.UUID | None = None


@router.get("/legend-templates")
def list_templates(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    if not user.company_id:
        return []
    rows = db.scalars(select(LegendTemplate).where(LegendTemplate.company_id == user.company_id)
                      .order_by(LegendTemplate.name))
    return [template_out(t) for t in rows]


@router.post("/distributions/{distribution_id}/legend-templates", status_code=201)
def save_template(distribution_id: uuid.UUID, data: TemplateIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)) -> dict:
    d, _ = _load_edit(db, user, distribution_id)
    snap = legend_snapshot(db, d)
    n = _count(snap)
    if not n:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Die Legende ist leer.")
    t = LegendTemplate(company_id=d.company_id, name=data.name.strip(), description=data.description.strip(),
                       data=snap, circuit_count=n, created_by_id=user.id, created_by_email=user.email)
    db.add(t)
    db.commit()
    return template_out(t)


@router.delete("/legend-templates/{template_id}", status_code=204, response_class=Response, response_model=None)
def delete_template(template_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    t = db.get(LegendTemplate, template_id)
    if not t or (t.company_id != user.company_id and not user.is_superadmin):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vorlage nicht gefunden.")
    if t.created_by_id != user.id and user.role not in (CompanyRole.admin, CompanyRole.projektleiter):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Nur die Person, die die Vorlage angelegt hat, oder "
                            "Projektleitung/Admin können sie löschen.")
    db.delete(t)
    db.commit()


@router.post("/distributions/{distribution_id}/legend/apply")
def apply_legend(distribution_id: uuid.UUID, data: ApplyIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> dict:
    """Reihen und Zeilen aus einer Vorlage oder einer anderen Verteilung anhängen (bestehende bleiben erhalten)."""
    d, _ = _load_edit(db, user, distribution_id)
    if (data.template_id is None) == (data.source_distribution_id is None):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bitte eine Vorlage oder eine Verteilung wählen.")
    if data.template_id is not None:
        t = db.get(LegendTemplate, data.template_id)
        if not t or t.company_id != d.company_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Vorlage nicht gefunden.")
        snap, source = t.data or {}, f"Vorlage „{t.name}“"
    else:
        src, _ = load_distribution(db, user, data.source_distribution_id)
        if src.id == d.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Quelle und Ziel sind dieselbe Verteilung.")
        if src.company_id != d.company_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Verteilung nicht gefunden.")
        snap, source = legend_snapshot(db, src), f"Verteilung „{src.name}“"
    n = _count(snap)
    if not n:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Die Quelle enthält keine Zeilen.")
    if n + len(_circuits(db, d)) > MAX_TEMPLATE_CIRCUITS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Zu viele Zeilen für eine Verteilung.")

    from ..importers.base import DEVICE_TYPES, POLES, RCD_TYPES
    from .legend import PHASES

    rails = _rails(db, d)
    pos_rail = len(rails)
    pos_circuit = len(_circuits(db, d))
    added_rails = 0
    for r in snap.get("rails") or []:
        rows = r.get("circuits") or []
        if not rows:
            continue
        rail = Rail(company_id=d.company_id, distribution_id=d.id, name=str(r.get("name") or "")[:100]
                    or f"Reihe {pos_rail + 1}", position=pos_rail)
        db.add(rail)
        db.flush()
        pos_rail += 1
        added_rails += 1
        for row in rows:
            vals = {}
            for f in CIRCUIT_FIELDS:
                if f not in row:
                    continue
                col = Circuit.__table__.columns[f]
                v = row[f]
                if isinstance(v, bool) or col.type.python_type is bool:
                    vals[f] = bool(v)
                else:
                    v = "" if v is None else str(v)
                    length = getattr(col.type, "length", None)
                    vals[f] = v[:length] if length else v
            if vals.get("device_type") not in DEVICE_TYPES:
                vals["device_type"] = "Sonstiges"
            if vals.get("poles", "") not in POLES:
                vals["poles"] = ""
            if vals.get("rcd_type", "") not in RCD_TYPES:
                vals["rcd_type"] = ""
            if vals.get("phase", "") not in PHASES:
                vals["phase"] = ""
            db.add(Circuit(company_id=d.company_id, distribution_id=d.id, rail_id=rail.id, position=pos_circuit,
                           **vals))
            pos_circuit += 1
    db.flush()
    log_change(db, company_id=d.company_id, distribution_id=d.id, entity_type="legend_header", entity_id=d.id,
               action="create", user=user, label=f"{n} Zeilen aus {source} übernommen")
    _touch(d)
    db.commit()
    return {"rails": added_rails, "circuits": n}
