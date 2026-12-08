"""Importdateien ablegen, Vorschau/Diff berechnen und Ergebnisse in eine Legende übernehmen.

Beim erneuten Import werden Zeilen über ``source_key`` (meist das BMK) zugeordnet. Bestehende Zeilen werden
**aktualisiert, nicht ersetzt** – ihre ID bleibt gleich, damit erfasste Messwerte erhalten bleiben. Felder,
die seit dem letzten Import von Hand geändert wurden, gelten als Konflikt und bleiben standardmäßig erhalten.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..importers import adapter_by_kind
from ..importers.base import (
    CATEGORY_LABELS,
    DEFAULT_IMPORTED,
    DEFAULT_VISIBLE,
    IMPORT_FIELDS,
    ImportedBoard,
    ImportError_,
    ImportResult,
    result_from_dict,
    result_to_dict,
)
from ..models import Circuit, Company, Distribution, ImportApplication, ImportFile, Rail, User
from .changelog import log_change

DEFAULT_CABLE_TYPE = "NYM-J"


# ---------------------------------------------------------------- Ablage
def import_dir(company_id: uuid.UUID) -> Path:
    d = get_settings().upload_dir / str(company_id) / "imports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def store_file(company_id: uuid.UUID, data: bytes, suffix: str) -> tuple[str, str]:
    name = f"{uuid.uuid4().hex}{suffix}"
    (import_dir(company_id) / name).write_bytes(data)
    return name, hashlib.sha256(data).hexdigest()


def file_path(imp: ImportFile) -> Path:
    return import_dir(imp.company_id) / imp.stored_name


DOCUMENT_KINDS = {"pdf_text", "ocr", "ai", "document"}
KIND_LABELS = {"strieplan": "StriePlan-Projekt", "pdf_text": "PDF-Textebene", "ocr": "Texterkennung (OCR)",
               "ai": "KI-Auswertung", "document": "Dokument"}


def source_family(kind: str) -> str:
    """Quellen eines Dokuments (Textebene/OCR/KI) gelten beim Re-Import als dieselbe Quelle."""
    return "plan" if kind in DOCUMENT_KINDS else kind


def result_path(imp: ImportFile) -> Path:
    return import_dir(imp.company_id) / f"{imp.stored_name}.result.json"


def pages_dir(imp: ImportFile) -> Path:
    d = import_dir(imp.company_id) / f"{imp.stored_name}.pages"
    d.mkdir(exist_ok=True)
    return d


def save_result(imp: ImportFile, result: ImportResult) -> None:
    path = result_path(imp)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result_to_dict(result), ensure_ascii=False))
    tmp.replace(path)


def load_result(imp: ImportFile) -> ImportResult:
    if imp.kind in DOCUMENT_KINDS:
        if (imp.meta or {}).get("status") != "ready" or not result_path(imp).exists():
            raise ImportError_("Die Auswertung dieser Datei ist noch nicht abgeschlossen.")
        return result_from_dict(json.loads(result_path(imp).read_text()))
    return adapter_by_kind(imp.kind).parse(file_path(imp).read_bytes())


def board_summaries(result: ImportResult) -> list[dict]:
    return [{"key": b.key, "name": b.name, "rows": len(b.rows),
             "visible_rows": sum(1 for r in b.rows if r.category in DEFAULT_VISIBLE),
             "rails": b.rails, "warnings": b.warnings, "meta": b.meta} for b in result.boards]


def render_page(imp: ImportFile, number: int) -> Path:
    """Seitenbild (PNG) für die Prüfansicht, einmal gerendert und zwischengespeichert."""
    out = pages_dir(imp) / f"{number}.png"
    if out.exists():
        return out
    data = file_path(imp).read_bytes()
    if (imp.meta or {}).get("file_type") == "pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(data)
        if not 1 <= number <= len(pdf):
            raise ImportError_("Seite nicht vorhanden.")
        page = pdf[number - 1]
        w = max(page.get_size())
        img = page.render(scale=min(3.0, 1600 / w)).to_pil()
    else:
        if number != 1:
            raise ImportError_("Seite nicht vorhanden.")
        import io

        from PIL import Image, ImageOps

        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        img.thumbnail((2000, 2000))
    tmp = out.with_suffix(".tmp")
    img.save(tmp, format="PNG", optimize=True)
    tmp.replace(out)
    return out


def find_board(result: ImportResult, key: str) -> ImportedBoard | None:
    return next((b for b in result.boards if b.key == key), None)


# ---------------------------------------------------------------- Optionen
@dataclass
class ImportOptions:
    import_categories: set[str] = field(default_factory=lambda: set(DEFAULT_IMPORTED))
    visible_categories: set[str] = field(default_factory=lambda: set(DEFAULT_VISIBLE))

    @classmethod
    def from_dict(cls, d: dict | None) -> ImportOptions:
        d = d or {}
        imp = set(d.get("import_categories") or DEFAULT_IMPORTED) & set(CATEGORY_LABELS)
        vis = set(d.get("visible_categories") or DEFAULT_VISIBLE) & set(CATEGORY_LABELS)
        return cls(imp, vis)

    def to_dict(self) -> dict:
        return {"import_categories": sorted(self.import_categories), "visible_categories": sorted(self.visible_categories)}


def default_cable_type(company: Company | None) -> str:
    return ((company.settings or {}).get("default_cable_type") if company else None) or DEFAULT_CABLE_TYPE


# ---------------------------------------------------------------- Diff
def _target(row, opts: ImportOptions) -> dict:
    t = row.fields()
    t["hidden"] = row.category not in opts.visible_categories
    return t


def compute_diff(db: Session, board: ImportedBoard, dist: Distribution | None, opts: ImportOptions, source: str) -> dict:
    existing: dict[str, Circuit] = {}
    if dist is not None:
        for c in db.scalars(select(Circuit).where(Circuit.distribution_id == dist.id, Circuit.source_key.is_not(None))):
            existing[c.source_key] = c
    rows = [r for r in board.rows if r.category in opts.import_categories]
    seen: set[str] = set()
    out = []
    for r in rows:
        seen.add(r.source_key)
        target = _target(r, opts)
        c = existing.get(r.source_key)
        if c is None:
            out.append({"status": "added", "source_key": r.source_key, "rail": r.rail, "category": r.category,
                        "fields": target, "changes": {}, "conflicts": {}, "raw": r.raw})
            continue
        last = (c.source_data or {}).get("imported", {})
        changes, conflicts = {}, {}
        for f in IMPORT_FIELDS:
            new, cur = target[f], getattr(c, f)
            if new == cur:
                continue
            if f in last and last[f] == new:
                continue  # Import hat dieses Feld nicht geändert -> manuelle Änderung bleibt
            if f in last and last[f] != cur:
                conflicts[f] = {"current": cur, "import": new, "last_import": last[f]}  # beide Seiten geändert
            else:
                changes[f] = [cur, new]
        status = "conflict" if conflicts else "changed" if changes else "unchanged"
        out.append({"status": status, "source_key": r.source_key, "rail": r.rail, "category": r.category,
                    "circuit_id": str(c.id), "fields": target, "changes": changes, "conflicts": conflicts, "raw": r.raw})
    for key, c in existing.items():
        if key in seen or (c.source_data or {}).get("source") not in (None, source):
            continue
        out.append({"status": "removed", "source_key": key, "rail": "", "category": (c.source_data or {}).get("category", ""),
                    "circuit_id": str(c.id), "fields": {f: getattr(c, f) for f in IMPORT_FIELDS} | {"hidden": c.hidden},
                    "changes": {}, "conflicts": {}, "raw": {}, "protected": circuit_protected(c)})
    counts = {k: sum(1 for x in out if x["status"] == k) for k in ("added", "changed", "conflict", "unchanged", "removed")}
    return {"rows": out, "counts": counts, "rails": board.rails, "warnings": board.warnings}


def circuit_protected(c: Circuit) -> bool:
    """Zeilen mit erfassten Messwerten werden beim Re-Import nie gelöscht (Messprotokoll: Meilenstein 6)."""
    return bool((c.source_data or {}).get("has_measurements"))


# ---------------------------------------------------------------- Übernahme
def apply_board(
    db: Session,
    *,
    imp: ImportFile,
    board: ImportedBoard,
    dist: Distribution,
    opts: ImportOptions,
    user: User,
    delete_removed: bool = True,
    take_import: set[str] | None = None,
) -> dict:
    """Übernimmt einen Verteiler in die UV. Gibt eine Zusammenfassung zurück."""
    take_import = take_import or set()
    diff = compute_diff(db, board, dist, opts, source_family(imp.kind))
    company = db.get(Company, dist.company_id)
    cable_default = default_cable_type(company)
    rows_by_key = {r.source_key: r for r in board.rows}

    rails = {r.name: r for r in db.scalars(select(Rail).where(Rail.distribution_id == dist.id).order_by(Rail.position))}
    next_rail_pos = (max((r.position for r in rails.values()), default=-1)) + 1

    def rail_for(name: str) -> Rail:
        nonlocal next_rail_pos
        if name not in rails:
            rails[name] = Rail(company_id=dist.company_id, distribution_id=dist.id, name=name, position=next_rail_pos)
            next_rail_pos += 1
            db.add(rails[name])
            db.flush()
            log_change(db, company_id=dist.company_id, distribution_id=dist.id, entity_type="rail",
                       entity_id=rails[name].id, action="create", user=user, label=name)
        return rails[name]

    summary = {"added": 0, "updated": 0, "conflicts_kept": 0, "conflicts_taken": 0, "removed": 0, "kept_removed": 0,
               "unchanged": 0}
    new_circuits: dict[str, Circuit] = {}
    for d in diff["rows"]:
        st = d["status"]
        if st == "added":
            r = rows_by_key[d["source_key"]]
            fields = dict(d["fields"])
            c = Circuit(company_id=dist.company_id, distribution_id=dist.id, rail_id=rail_for(r.rail).id, position=10**6,
                        source_key=r.source_key, **fields)
            if c.cable_cross_section:
                c.cable_type, c.cable_suggested = cable_default, True
            c.source_data = {"source": source_family(imp.kind), "category": r.category, "imported": r.fields(), "raw": r.raw}
            db.add(c)
            new_circuits[r.source_key] = c
            summary["added"] += 1
        elif st in ("changed", "conflict", "unchanged"):
            c = db.get(Circuit, uuid.UUID(d["circuit_id"]))
            r = rows_by_key[d["source_key"]]
            changes = {f: tuple(v) for f, v in d["changes"].items()}
            for f, cf in d["conflicts"].items():
                if d["source_key"] in take_import:
                    changes[f] = (cf["current"], cf["import"])
                    summary["conflicts_taken"] += 1
                else:
                    summary["conflicts_kept"] += 1
            for f, (_, new) in changes.items():
                setattr(c, f, new)
            if changes:
                c.version += 1
                summary["updated"] += 1
                log_change(db, company_id=dist.company_id, distribution_id=dist.id, entity_type="circuit",
                           entity_id=c.id, action="update", user=user, label=f"{c.bmk} (Import)", changes=changes)
            else:
                summary["unchanged"] += 1
            c.source_data = {**(c.source_data or {}), "source": source_family(imp.kind), "category": r.category,
                             "imported": r.fields(), "raw": r.raw}
        elif st == "removed":
            c = db.get(Circuit, uuid.UUID(d["circuit_id"]))
            if delete_removed and not d.get("protected"):
                log_change(db, company_id=dist.company_id, distribution_id=dist.id, entity_type="circuit",
                           entity_id=c.id, action="delete", user=user, label=f"{c.bmk} (nicht mehr im Import)")
                db.delete(c)
                summary["removed"] += 1
            else:
                summary["kept_removed"] += 1
    db.flush()

    _reorder(db, dist, board, new_circuits)
    for c in new_circuits.values():
        log_change(db, company_id=dist.company_id, distribution_id=dist.id, entity_type="circuit", entity_id=c.id,
                   action="create", user=user, label=f"{' '.join(x for x in (c.bmk, c.description) if x)} (Import)")

    dist.source_key = f"{source_family(imp.kind)}:{board.key}"
    version = (db.scalar(select(func.count()).select_from(ImportApplication)
                         .where(ImportApplication.distribution_id == dist.id)) or 0) + 1
    db.add(ImportApplication(
        company_id=dist.company_id, import_file_id=imp.id, distribution_id=dist.id, board_key=board.key,
        version=version, summary={**summary, "options": opts.to_dict()}, applied_by_id=user.id,
        applied_by_email=user.email,
    ))
    log_change(db, company_id=dist.company_id, distribution_id=dist.id, entity_type="import", entity_id=imp.id,
               action="import", user=user, label=f"{imp.filename} · {board.name} (Version {version})",
               changes={k: (None, v) for k, v in summary.items() if v})
    return {**summary, "version": version}


def _reorder(db: Session, dist: Distribution, board: ImportedBoard, new: dict[str, Circuit]) -> None:
    """Neue Zeilen hinter ihren Vorgänger aus dem Import einsortieren; bestehende Reihenfolge bleibt."""
    rails = list(db.scalars(select(Rail).where(Rail.distribution_id == dist.id).order_by(Rail.position)))
    circuits = list(db.scalars(select(Circuit).where(Circuit.distribution_id == dist.id).order_by(Circuit.position)))
    by_rail: dict[uuid.UUID | None, list[Circuit]] = {r.id: [] for r in rails}
    by_rail[None] = []
    for c in circuits:
        if c.source_key in new and c is new[c.source_key]:
            continue
        by_rail.setdefault(c.rail_id, []).append(c)
    key_index = {c.source_key: c for c in circuits if c.source_key}
    prev_key: dict[str, str | None] = {}
    last: str | None = None
    for r in board.rows:
        prev_key[r.source_key] = last
        last = r.source_key
    import_rail = {r.source_key: r.rail for r in board.rows}
    for r in board.rows:  # in Importreihenfolge, damit Ketten neuer Zeilen erhalten bleiben
        c = new.get(r.source_key)
        if c is None:
            continue
        lst = by_rail.setdefault(c.rail_id, [])
        p = prev_key.get(r.source_key)
        idx = 0  # kein Vorgänger in derselben Reihe: an den Anfang
        while p is not None and import_rail.get(p) == r.rail:
            pc = key_index.get(p)
            if pc is not None and pc in lst:
                idx = lst.index(pc) + 1
                break
            p = prev_key.get(p)
        else:
            if p is None and lst and not any(x.source_key in import_rail for x in lst):
                idx = len(lst)  # Reihe enthält nur manuelle Zeilen: hinten anfügen
        lst.insert(idx, c)
    pos = 0
    for rid in [r.id for r in rails] + [None]:
        for c in by_rail.get(rid, []):
            c.position = pos
            pos += 1
