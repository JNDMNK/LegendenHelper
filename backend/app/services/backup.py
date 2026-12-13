"""Export und Import von Firmen und Projekten als ZIP-Archiv.

Aufbau des Archivs::

    manifest.json   Format, Version, Art (company | project), Zeitpunkt, Zählung
    data.json       Datensätze je Tabelle (Spaltenname -> Wert)
    files/logo.png  Firmenlogo (nur Firmenexport)
    files/imports/<name>          Originaldateien der Plan-Importe
    files/imports/<name>.result.json  gespeicherte Auswertung

Beim Import bekommen alle Datensätze neue IDs (ein Archiv lässt sich also auch mehrfach
oder als Kopie einspielen). Verweise auf Nutzer werden über die E-Mail-Adresse aufgelöst.
Geheimnisse (Passwort-Hashes, TOTP, KI-Schlüssel) werden nie exportiert.
"""
from __future__ import annotations

import enum
import io
import json
import re
import secrets
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import Date, DateTime, Integer, select
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Session

from ..core.security import hash_password
from ..models import (
    ChangeLog,
    Circuit,
    Company,
    CompanyRole,
    Customer,
    Defect,
    Distribution,
    ImportApplication,
    ImportFile,
    Inspection,
    LegendTemplate,
    Measurement,
    MeasuringDevice,
    Photo,
    Project,
    ProjectMember,
    Rail,
    User,
)
from .files import company_template_dir, normalize_logo
from .importing import import_dir
from .photos import photo_dir

FORMAT = "legendenhelper-export"
FORMAT_VERSION = 1

# Grenzen gegen manipulierte Archive (ZIP-Bomben)
MAX_ENTRIES = 20_000
MAX_TOTAL_UNCOMPRESSED = 2 * 1024**3
MAX_DATA_JSON = 300 * 1024**2
MAX_RATIO = 200

_STORED_NAME = re.compile(r"^[0-9a-f]{32}(\.[a-z0-9][a-z0-9-]{0,11})?$")

# Reihenfolge = Einfügereihenfolge; je Tabelle: Fremdschlüssel auf andere Datensätze und auf Nutzer
_TABLES: list[tuple[str, type, dict[str, str], list[str]]] = [
    ("measuring_devices", MeasuringDevice, {}, []),  # nur im Firmenexport
    ("customers", Customer, {}, []),  # nur im Firmenexport; Projekte behalten ihre Kundendaten als Kopie
    ("legend_templates", LegendTemplate, {}, ["created_by_id"]),  # nur im Firmenexport
    ("projects", Project, {"customer_id": "customers"}, ["created_by_id"]),
    ("project_members", ProjectMember, {"project_id": "projects"}, ["user_id"]),
    ("distributions", Distribution, {"project_id": "projects"}, []),
    ("rails", Rail, {"distribution_id": "distributions"}, []),
    ("circuits", Circuit, {"distribution_id": "distributions", "rail_id": "rails"}, []),
    ("inspections", Inspection, {"distribution_id": "distributions"}, ["created_by_id"]),
    ("measurements", Measurement, {"inspection_id": "inspections", "circuit_id": "circuits"}, []),
    ("import_files", ImportFile, {"project_id": "projects"}, ["uploaded_by_id"]),
    ("import_applications", ImportApplication, {"import_file_id": "import_files", "distribution_id": "distributions"},
     ["applied_by_id"]),
    ("change_log", ChangeLog, {"distribution_id": "distributions"}, ["user_id"]),
    ("photos", Photo, {"distribution_id": "distributions", "circuit_id": "circuits"}, []),
    ("defects", Defect, {"distribution_id": "distributions", "inspection_id": "inspections"}, []),
]
_REQUIRED_PARENT = {"project_id", "distribution_id", "inspection_id", "import_file_id"}

_COMPANY_FIELDS = ["name", "street", "zip_code", "city", "phone", "fax", "email", "website", "settings"]
_SECRET_SETTINGS = {"ai_key_enc"}


class BackupError(ValueError):
    """Archiv ungültig oder nicht einspielbar (Meldung ist für den Nutzer gedacht)."""


# ---------------------------------------------------------------- Kodierung
def _enc(v: Any) -> Any:
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, enum.Enum):
        return v.value
    return v


def _row(obj: Any) -> dict:
    return {c.key: _enc(getattr(obj, c.key)) for c in obj.__table__.columns if c.key != "company_id"}


def _dec(col, v: Any) -> Any:
    if v is None:
        return None
    t = col.type
    try:
        if isinstance(t, PGUUID) or getattr(t, "python_type", None) is uuid.UUID:
            return uuid.UUID(str(v))
    except NotImplementedError:
        pass
    if isinstance(t, SAEnum) and t.enum_class:
        return t.enum_class(v)
    if isinstance(t, DateTime):
        return datetime.fromisoformat(str(v))
    if isinstance(t, Date):
        return date.fromisoformat(str(v)[:10])
    if isinstance(t, Integer):
        return int(v)
    return v


def _remap_ids(v: Any, ids: dict[str, uuid.UUID]) -> Any:
    """Ersetzt alte IDs in JSON-Inhalten (z. B. Schnappschuss, entity_id) durch die neuen."""
    if isinstance(v, str):
        new = ids.get(v)
        return str(new) if new else v
    if isinstance(v, list):
        return [_remap_ids(x, ids) for x in v]
    if isinstance(v, dict):
        return {(str(ids[k]) if k in ids else k): _remap_ids(x, ids) for k, x in v.items()}
    return v


# ---------------------------------------------------------------- Export
def _collect(db: Session, project_ids: list[uuid.UUID], company_id: uuid.UUID | None = None) -> dict[str, list]:
    def q(model, col, values):
        return list(db.scalars(select(model).where(col.in_(values)))) if values else []

    projects = q(Project, Project.id, project_ids)
    dists = q(Distribution, Distribution.project_id, project_ids)
    dist_ids = [d.id for d in dists]
    inspections = q(Inspection, Inspection.distribution_id, dist_ids)
    imports = q(ImportFile, ImportFile.project_id, project_ids)
    devices = (list(db.scalars(select(MeasuringDevice).where(MeasuringDevice.company_id == company_id)))
               if company_id else [])
    customers = list(db.scalars(select(Customer).where(Customer.company_id == company_id))) if company_id else []
    templates = (list(db.scalars(select(LegendTemplate).where(LegendTemplate.company_id == company_id)))
                 if company_id else [])
    return {
        "measuring_devices": devices,
        "customers": customers,
        "legend_templates": templates,
        "projects": projects,
        "project_members": q(ProjectMember, ProjectMember.project_id, project_ids),
        "distributions": dists,
        "rails": q(Rail, Rail.distribution_id, dist_ids),
        "circuits": q(Circuit, Circuit.distribution_id, dist_ids),
        "inspections": inspections,
        "measurements": q(Measurement, Measurement.inspection_id, [i.id for i in inspections]),
        "import_files": imports,
        "import_applications": q(ImportApplication, ImportApplication.import_file_id, [i.id for i in imports]),
        "change_log": q(ChangeLog, ChangeLog.distribution_id, dist_ids),
        "photos": q(Photo, Photo.distribution_id, dist_ids),
        "defects": q(Defect, Defect.distribution_id, dist_ids),
    }


def _user_out(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "name": u.name, "role": u.role.value, "active": u.active}


def build_archive(db: Session, company: Company, project_ids: list[uuid.UUID], kind: str, exported_by: str) -> bytes:
    rows = _collect(db, project_ids, company.id if kind == "company" else None)
    if kind == "company":
        users = list(db.scalars(select(User).where(User.company_id == company.id, User.is_superadmin.is_(False))))
    else:  # nur Nutzer, auf die verwiesen wird (für die Zuordnung per E-Mail)
        ref: set[uuid.UUID] = set()
        for name, _m, _fk, ufks in _TABLES:
            for o in rows[name]:
                ref.update(getattr(o, f) for f in ufks if getattr(o, f))
        users = list(db.scalars(select(User).where(User.id.in_(ref)))) if ref else []
    data: dict[str, Any] = {name: [_row(o) for o in rows[name]] for name, *_ in _TABLES}
    data["users"] = [_user_out(u) for u in users]
    if kind == "company":
        c = {f: getattr(company, f) for f in _COMPANY_FIELDS}
        c["settings"] = {k: v for k, v in (company.settings or {}).items() if k not in _SECRET_SETTINGS}
        data["company"] = c
    manifest = {
        "format": FORMAT, "format_version": FORMAT_VERSION, "kind": kind,
        "exported_at": datetime.now(timezone.utc).isoformat(), "exported_by": exported_by,
        "company_name": company.name,
        "counts": {k: len(v) for k, v in data.items() if isinstance(v, list)},
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        z.writestr("data.json", json.dumps(data, ensure_ascii=False))
        if kind == "company" and company.logo_path:
            p = company_template_dir(company.id) / "logo.png"
            if p.exists():
                z.write(p, "files/logo.png")
        pdir = photo_dir(company.id)
        for ph in rows["photos"]:
            p = pdir / ph.stored_name
            if p.is_file():
                z.write(p, f"files/photos/{ph.stored_name}", compress_type=zipfile.ZIP_STORED)
        base = import_dir(company.id)
        for imp in rows["import_files"]:
            for name in (imp.stored_name, f"{imp.stored_name}.result.json"):
                p = base / name
                if p.is_file():
                    z.write(p, f"files/imports/{name}", compress_type=zipfile.ZIP_STORED
                            if name.endswith((".zip", ".pdf", ".png", ".jpg", ".e-design")) else zipfile.ZIP_DEFLATED)
    return buf.getvalue()


# ---------------------------------------------------------------- Import
@dataclass
class Archive:
    manifest: dict
    data: dict
    zf: zipfile.ZipFile

    def file(self, name: str) -> bytes | None:
        try:
            return self.zf.read(name)
        except KeyError:
            return None


def open_archive(fileobj) -> Archive:
    try:
        zf = zipfile.ZipFile(fileobj)
    except (zipfile.BadZipFile, OSError) as e:
        raise BackupError("Die Datei ist kein gültiges ZIP-Archiv.") from e
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise BackupError("Das Archiv enthält zu viele Dateien.")
    total = 0
    for i in infos:
        total += i.file_size
        if i.compress_size and i.file_size / i.compress_size > MAX_RATIO and i.file_size > 10 * 1024**2:
            raise BackupError("Das Archiv ist ungewöhnlich stark komprimiert und wird nicht verarbeitet.")
    if total > MAX_TOTAL_UNCOMPRESSED:
        raise BackupError("Das Archiv ist entpackt zu groß.")
    try:
        manifest = json.loads(zf.read("manifest.json"))
        info = zf.getinfo("data.json")
    except (KeyError, ValueError) as e:
        raise BackupError("Das Archiv ist kein LegendenHelper-Export (manifest.json/data.json fehlt).") from e
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BackupError("Das Archiv ist kein LegendenHelper-Export.")
    if int(manifest.get("format_version", 0)) > FORMAT_VERSION:
        raise BackupError("Der Export stammt aus einer neueren Programmversion. Bitte zuerst LegendenHelper aktualisieren.")
    if info.file_size > MAX_DATA_JSON:
        raise BackupError("data.json ist zu groß.")
    try:
        data = json.loads(zf.read(info))
    except ValueError as e:
        raise BackupError("data.json ist beschädigt.") from e
    if not isinstance(data, dict):
        raise BackupError("data.json ist beschädigt.")
    for name, *_ in _TABLES:
        if not isinstance(data.get(name, []), list):
            raise BackupError(f"data.json: „{name}“ ist keine Liste.")
    return Archive(manifest=manifest, data=data, zf=zf)


@dataclass
class ImportReport:
    company_id: uuid.UUID
    project_ids: list[uuid.UUID] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    users_created: list[str] = field(default_factory=list)
    users_matched: list[str] = field(default_factory=list)
    users_skipped: list[str] = field(default_factory=list)
    files: int = 0
    warnings: list[str] = field(default_factory=list)

    def out(self) -> dict:
        return {
            "company_id": str(self.company_id), "project_ids": [str(p) for p in self.project_ids],
            "counts": self.counts, "users_created": self.users_created, "users_matched": self.users_matched,
            "users_skipped": self.users_skipped, "files": self.files, "warnings": self.warnings,
        }


def _user_map(db: Session, arc: Archive, company_id: uuid.UUID, create: bool, rep: ImportReport) -> dict[str, uuid.UUID]:
    """Alte Nutzer-ID -> Nutzer der Zielfirma (per E-Mail; beim Firmenimport ggf. neu angelegt)."""
    out: dict[str, uuid.UUID] = {}
    for u in arc.data.get("users", []):
        if not isinstance(u, dict) or not u.get("email") or not u.get("id"):
            continue
        email = str(u["email"]).strip().lower()[:254]
        existing = db.scalar(select(User).where(User.email == email))
        if existing and existing.company_id == company_id:
            out[str(u["id"])] = existing.id
            rep.users_matched.append(email)
        elif existing:
            rep.users_skipped.append(email)  # gehört zu einer anderen Firma
        elif create:
            try:
                role = CompanyRole(u.get("role", "leser"))
            except ValueError:
                role = CompanyRole.leser
            nu = User(company_id=company_id, email=email, name=str(u.get("name", ""))[:200], role=role,
                      active=bool(u.get("active", True)),
                      # unbekanntes Zufallspasswort: Anmeldung erst nach „Passwort zurücksetzen“
                      password_hash=hash_password(secrets.token_urlsafe(32)))
            db.add(nu)
            db.flush()
            out[str(u["id"])] = nu.id
            rep.users_created.append(email)
        else:
            rep.users_skipped.append(email)
    return out


def _insert_rows(db: Session, arc: Archive, company_id: uuid.UUID, users: dict[str, uuid.UUID],
                 rep: ImportReport, skip: frozenset[str] = frozenset()) -> None:
    ids: dict[str, uuid.UUID] = {}
    # zuerst allen Datensätzen neue IDs geben, damit Verweise in JSON-Feldern umgeschrieben werden können
    for name, *_ in _TABLES:
        if name in skip:
            continue  # übersprungene Datensätze bekommen keine ID, Verweise darauf entfallen
        for r in arc.data.get(name, []):
            if isinstance(r, dict) and r.get("id") and name != "change_log":
                ids[str(r["id"])] = uuid.uuid4()
    stored: dict[str, str] = {}
    photos: dict[str, str] = {}
    for name, model, fks, ufks in _TABLES:
        if name in skip:
            continue
        cols = {c.key: c for c in model.__table__.columns}
        n = 0
        for r in arc.data.get(name, []):
            if not isinstance(r, dict):
                continue
            vals: dict[str, Any] = {}
            ok = True
            for key, col in cols.items():
                if key == "company_id" or key not in r:
                    continue
                v = r[key]
                if key == "id":
                    if name == "change_log":
                        continue  # fortlaufende Nummer, neu vergeben
                    vals["id"] = ids[str(v)]
                    continue
                if key in fks:
                    nv = ids.get(str(v)) if v else None
                    if nv is None and key in _REQUIRED_PARENT and (v or name != "defects"):
                        ok = False
                        break
                    vals[key] = nv
                    continue
                if key in ufks:
                    vals[key] = users.get(str(v)) if v else None
                    continue
                try:
                    vals[key] = _remap_ids(_dec(col, v), ids)
                except (ValueError, TypeError) as e:
                    raise BackupError(f"Ungültiger Wert in {name}.{key}.") from e
            if not ok:
                continue
            if name == "project_members" and not vals.get("user_id"):
                continue
            if name == "import_files":
                old = str(vals.get("stored_name", ""))
                if not _STORED_NAME.match(old):
                    raise BackupError("Ungültiger Dateiname einer Importdatei im Archiv.")
                suffix = old[32:]
                new = f"{uuid.uuid4().hex}{suffix}"
                stored[old] = new
                vals["stored_name"] = new
            if name == "photos":
                old = str(vals.get("stored_name", ""))
                if not _STORED_NAME.match(old):
                    raise BackupError("Ungültiger Dateiname eines Fotos im Archiv.")
                new = f"{uuid.uuid4().hex}.jpg"
                photos[old] = new
                vals["stored_name"] = new
            db.add(model(company_id=company_id, **vals))
            n += 1
        rep.counts[name] = n
        db.flush()
    # Originaldateien kopieren
    target = import_dir(company_id)
    for old, new in stored.items():
        for src, dst in ((old, new), (f"{old}.result.json", f"{new}.result.json")):
            data = arc.file(f"files/imports/{src}")
            if data is not None:
                (target / dst).write_bytes(data)
                rep.files += 1
            elif src == old:
                rep.warnings.append(f"Originaldatei {old} fehlt im Archiv.")
    pdir = photo_dir(company_id)
    for old, new in photos.items():
        data = arc.file(f"files/photos/{old}")
        if data is not None:
            (pdir / new).write_bytes(data)
            rep.files += 1
        else:
            rep.warnings.append(f"Foto {old} fehlt im Archiv.")
    rep.project_ids = [ids[str(r["id"])] for r in arc.data.get("projects", []) if isinstance(r, dict) and r.get("id")]


def import_project_archive(db: Session, arc: Archive, company_id: uuid.UUID) -> ImportReport:
    rep = ImportReport(company_id=company_id)
    users = _user_map(db, arc, company_id, create=False, rep=rep)
    # Messgeräte und Kunden gehören der Firma, nicht dem Projekt (Protokolle tragen Fabrikat/Typ als Text)
    _insert_rows(db, arc, company_id, users, rep, skip=frozenset({"measuring_devices", "customers", "legend_templates"}))
    return rep


def import_company_archive(db: Session, arc: Archive, name: str | None = None) -> ImportReport:
    if arc.manifest.get("kind") != "company" or not isinstance(arc.data.get("company"), dict):
        raise BackupError("Das Archiv enthält keinen Firmenexport.")
    src = arc.data["company"]
    vals = {f: src.get(f) for f in _COMPANY_FIELDS if src.get(f) is not None}
    vals["settings"] = {k: v for k, v in (vals.get("settings") or {}).items() if k not in _SECRET_SETTINGS}
    if vals["settings"].get("ai_enabled"):
        vals["settings"]["ai_enabled"] = False  # ohne Schlüssel nicht nutzbar
    if name:
        vals["name"] = name
    vals["name"] = str(vals.get("name") or "Importierte Firma")[:200]
    c = Company(**{k: (str(v)[:200] if isinstance(v, str) else v) for k, v in vals.items()})
    db.add(c)
    db.flush()
    rep = ImportReport(company_id=c.id)
    logo = arc.file("files/logo.png")
    if logo:
        try:
            (company_template_dir(c.id) / "logo.png").write_bytes(normalize_logo(logo))
            c.logo_path = f"{c.id}/logo.png"
        except Exception:  # noqa: BLE001 – ungültiges Logo ist kein Abbruchgrund
            rep.warnings.append("Das Logo im Archiv ist ungültig und wurde nicht übernommen.")
    users = _user_map(db, arc, c.id, create=True, rep=rep)
    _insert_rows(db, arc, c.id, users, rep)
    return rep
