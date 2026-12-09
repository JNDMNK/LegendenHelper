"""PDF-Export: Legende einer Verteilung und Prüfprotokoll."""
from __future__ import annotations

import re
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm
from ..db import get_db
from ..models import Circuit, Company, Distribution, Project, Rail, User
from ..services import pdf
from ..services.audit import audit
from ..services.files import company_template_dir
from .deps import current_user, load_distribution
from .protocol import _load as load_inspection
from .protocol import inspection_full

router = APIRouter(prefix="/api", tags=["export"])


def _company_info(c: Company | None) -> pdf.CompanyInfo:
    if not c:
        return pdf.CompanyInfo(name="")
    logo = None
    if c.logo_path:
        p = company_template_dir(c.id) / "logo.png"
        if p.exists():
            logo = p.read_bytes()
    zip_city = " ".join(x for x in (c.zip_code, c.city) if x)
    return pdf.CompanyInfo(name=c.name, street=c.street, zip_city=zip_city, logo=logo)


def _addr(street: str, zip_code: str, city: str) -> list[str]:
    return [x for x in (street, " ".join(y for y in (zip_code, city) if y)) if x]


def _filename(*parts: str, ext: str = ".pdf") -> str:
    base = "_".join(re.sub(r"[^\w.\-]+", "-", p).strip("-") for p in parts if p) or "export"
    return base[:120] + ext


_TRANSLIT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def content_disposition(filename: str, download: bool) -> str:
    ascii_name = filename.translate(_TRANSLIT).encode("ascii", "ignore").decode() or "export"
    disp = "attachment" if download else "inline"
    return f"{disp}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _pdf_response(data: bytes, filename: str, download: bool) -> Response:
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": content_disposition(filename, download),
        "Cache-Control": "no-store",
    })


def _legend_rows(db: Session, d: Distribution) -> list[dict]:
    rails = {r.id: r.position for r in db.scalars(select(Rail).where(Rail.distribution_id == d.id))}
    circuits = list(db.scalars(select(Circuit).where(Circuit.distribution_id == d.id, Circuit.hidden.is_(False))))
    circuits.sort(key=lambda c: (rails.get(c.rail_id, 1_000_000), c.position))
    rows = []
    for c in circuits:
        bez = c.description + (f" ({c.room})" if c.room and c.room not in c.description else "")
        if c.device_type == "RCD":
            typ = " ".join(x for x in (c.rcd_type and f"Typ {c.rcd_type}", c.rcd_residual_ma and f"{c.rcd_residual_ma}mA") if x)
        elif c.device_type == "RCBO":
            typ = " ".join(x for x in (c.characteristic, c.rcd_residual_ma and f"{c.rcd_residual_ma}mA") if x)
        else:
            typ = c.characteristic
        rows.append({"fi": c.rcd_ref, "f": c.bmk, "bez": bez.strip(), "pol": c.poles, "typ": typ,
                     "max_a": (c.rated_current or "").removesuffix("A").strip()})
    return rows


@router.get("/distributions/{distribution_id}/legend.pdf")
def legend_pdf(distribution_id: uuid.UUID, download: bool = False, user: User = Depends(current_user),
               db: Session = Depends(get_db)) -> Response:
    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.PDF_EXPORT)
    p: Project = acc.project
    data = pdf.LegendData(
        company=_company_info(db.get(Company, d.company_id)),
        objekt=p.name, objekt_adresse=_addr(p.street, p.zip_code, p.city),
        ag=p.customer, ag_adresse=_addr(p.customer_street, p.customer_zip, p.customer_city),
        uv=d.name, proj_nr=p.number, zaehler_nr=d.meter_number, zaehlerstand=d.meter_reading,
        standort=d.location, raum=d.room, monteur=d.legend_installer, datum=pdf._ddmmyyyy(d.legend_date),
        bemerkung=d.notes or "", rows=_legend_rows(db, d),
    )
    out = pdf.render_legend(data)
    audit(db, "export.legend_pdf", user=user, company_id=d.company_id, entity_type="distribution", entity_id=d.id,
          details={"rows": len(data.rows)})
    db.commit()
    return _pdf_response(out, _filename("Legende", p.number, d.name), download)


def _art(c: dict) -> str:
    dev, ch = c.get("device_type", ""), c.get("characteristic", "")
    if dev not in ("LS", "RCBO", "NH", "D0") or ch.upper().startswith(dev.upper()):
        dev = ""  # „D02“ statt „D0 D02“
    return " ".join(x for x in (dev, ch) if x)


def _v(row: dict, key: str) -> str:
    return row["values"].get(key) or row["derived"].get(key) or ""


@router.get("/inspections/{inspection_id}/protocol.pdf")
def protocol_pdf(inspection_id: uuid.UUID, download: bool = False, user: User = Depends(current_user),
                 db: Session = Depends(get_db)) -> Response:
    insp, d, acc = load_inspection(db, user, inspection_id)
    acc.require(Perm.PDF_EXPORT)
    full = inspection_full(db, insp, d, acc)
    rows = []
    for i, r in enumerate(full["rows"], start=1):
        c = r["circuit"]
        is_rcd = c.get("device_type") in ("RCD", "RCBO")
        # abweichende Absicherung fürs Protokoll (z. B. Vorsicherung vor dem Hauptschalter); nicht für reine RCDs
        override = "" if c.get("device_type") == "RCD" else (c.get("protocol_rated_current") or "").strip()
        rows.append({
            "nr": str(i),
            "ziel": " ".join(x for x in (c.get("bmk", ""), c.get("description", "")) if x),
            "typ": c.get("cable_type", ""),
            "leiter": c.get("cable_cross_section", ""),
            "art": _art(c) if not override else (c.get("protocol_characteristic") or "gG"),
            "in": ((override or c.get("rated_current") or "").upper().removesuffix("A").strip()),
            "ik_lpe": _v(r, "ik_lpe"), "ik_ln": _v(r, "ik_ln"),
            "riso_wo": _v(r, "riso_wo"), "riso_w": _v(r, "riso_w"),
            "rcd_inart": "/".join(x for x in ((c.get("rated_current") or "").removesuffix("A").strip(), c.get("rcd_type", ""))
                                  if x) if is_rcd else "",
            "rcd_in": r["values"].get("rcd_in") or ((c.get("rcd_residual_ma") or "").lower().removesuffix("ma").strip() if is_rcd else ""),
            "rcd_imess": _v(r, "rcd_imess"), "rcd_ta": _v(r, "rcd_ta"), "rcd_ul": _v(r, "rcd_ul"),
            "fehler": "",
        })
    company = db.get(Company, d.company_id)
    data = pdf.ProtocolData(company=_company_info(company), number=insp.number, header=full["header"], uv=d.name,
                            rows=rows, signatures=insp.signatures or {}, closed=insp.status == "abgeschlossen")
    out = pdf.render_protocol(data)
    audit(db, "export.protocol_pdf", user=user, company_id=d.company_id, entity_type="inspection", entity_id=insp.id,
          details={"number": insp.number})
    db.commit()
    return _pdf_response(out, _filename("Pruefprotokoll", insp.number, d.name), download)
