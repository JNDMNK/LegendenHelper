"""Firmen (Mandanten), Nutzerverwaltung und Audit-Log."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..core.types import Email
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..core.permissions import Perm, can_assign_company_role, has_company_perm
from ..core.security import hash_password, new_token, validate_password_strength
from ..db import elevated, get_db
from ..models import AuditLog, AuthSession, Company, CompanyRole, User
from ..services.audit import audit
from ..services.files import company_template_dir, normalize_logo, read_checked
from ..services.mail import send_mail
from .auth import create_reset_link
from .deps import client_ip, current_user, require_company_perm, require_superadmin

router = APIRouter(prefix="/api", tags=["firmen"])


# ---------------------------------------------------------------- Schemas
class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    street: str = ""
    zip_code: str = ""
    city: str = ""
    phone: str = ""
    fax: str = ""
    email: str = ""
    website: str = ""


class CompanyUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    street: str | None = None
    zip_code: str | None = None
    city: str | None = None
    phone: str | None = None
    fax: str | None = None
    email: str | None = None
    website: str | None = None
    active: bool | None = None


class CompanyCreateIn(CompanyIn):
    admin_email: Email
    admin_name: str = ""
    admin_password: str | None = None


class UserIn(BaseModel):
    email: Email
    name: str = Field("", max_length=200)
    role: CompanyRole = CompanyRole.monteur
    password: str | None = Field(None, max_length=500)
    send_invite: bool = True


class UserUpdate(BaseModel):
    name: str | None = Field(None, max_length=200)
    role: CompanyRole | None = None
    active: bool | None = None


def company_out(c: Company) -> dict:
    return {
        "id": str(c.id),
        "name": c.name,
        "street": c.street,
        "zip_code": c.zip_code,
        "city": c.city,
        "phone": c.phone,
        "fax": c.fax,
        "email": c.email,
        "website": c.website,
        "active": c.active,
        "has_logo": bool(c.logo_path),
    }


def user_admin_out(u: User) -> dict:
    return {
        "id": str(u.id),
        "email": u.email,
        "name": u.name,
        "role": u.role.value,
        "active": u.active,
        "totp_enabled": u.totp_enabled,
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
        "company_id": str(u.company_id) if u.company_id else None,
    }


def _resolve_company_id(user: User, company_id: uuid.UUID | None) -> uuid.UUID:
    """Firmen-Admins arbeiten immer in ihrer Firma; Superadmins geben die Firma an."""
    if user.is_superadmin:
        if not company_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bitte eine Firma angeben (company_id).")
        return company_id
    if company_id and company_id != user.company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    assert user.company_id
    return user.company_id


# ---------------------------------------------------------------- Firmen
@router.get("/companies")
def list_companies(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    # RLS liefert für normale Nutzer nur die eigene Firma
    companies = list(db.scalars(select(Company).order_by(Company.name)))
    if not user.is_superadmin:
        return [company_out(c) for c in companies]
    from ..models import Project

    users = dict(db.execute(select(User.company_id, func.count()).group_by(User.company_id)).all())
    projects = dict(db.execute(select(Project.company_id, func.count()).group_by(Project.company_id)).all())
    return [{**company_out(c), "user_count": users.get(c.id, 0), "project_count": projects.get(c.id, 0)}
            for c in companies]


@router.post("/companies", status_code=201)
def create_company(
    data: CompanyCreateIn, request: Request, user: User = Depends(require_superadmin), db: Session = Depends(get_db)
) -> dict:
    email = data.admin_email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Diese E-Mail-Adresse wird bereits verwendet.")
    company = Company(**data.model_dump(exclude={"admin_email", "admin_name", "admin_password"}), settings={})
    db.add(company)
    db.flush()
    password = data.admin_password or new_token(18)
    if data.admin_password and (err := validate_password_strength(password)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, err)
    admin = User(
        company_id=company.id, email=email, name=data.admin_name, role=CompanyRole.admin,
        password_hash=hash_password(password),
    )
    db.add(admin)
    db.flush()
    audit(db, "company.created", user=user, company_id=company.id, entity_type="company", entity_id=company.id,
          details={"name": company.name, "admin": email}, ip=client_ip(request))
    link = None
    if not data.admin_password:
        link = create_reset_link(db, admin)
    db.commit()
    return {**company_out(company), "admin_setup_link": link}


@router.get("/companies/{company_id}")
def get_company(company_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    c = db.get(Company, company_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    return company_out(c)


@router.patch("/companies/{company_id}")
def update_company(
    company_id: uuid.UUID,
    data: CompanyUpdate,
    request: Request,
    user: User = Depends(require_company_perm(Perm.COMPANY_SETTINGS)),
    db: Session = Depends(get_db),
) -> dict:
    c = db.get(Company, _resolve_company_id(user, company_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    changes = data.model_dump(exclude_unset=True)
    if "active" in changes and not user.is_superadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Nur Superadmins können Firmen deaktivieren.")
    for k, v in changes.items():
        setattr(c, k, v)
    audit(db, "company.updated", user=user, company_id=c.id, entity_type="company", entity_id=c.id,
          details=changes, ip=client_ip(request))
    db.commit()
    return company_out(c)


@router.post("/companies/{company_id}/logo")
async def upload_logo(
    company_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(require_company_perm(Perm.COMPANY_SETTINGS)),
    db: Session = Depends(get_db),
) -> dict:
    c = db.get(Company, _resolve_company_id(user, company_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    up = await read_checked(file, {"png", "jpeg", "webp"}, max_mb=5)
    png = normalize_logo(up.data)
    path = company_template_dir(c.id) / "logo.png"
    path.write_bytes(png)
    c.logo_path = f"{c.id}/logo.png"
    audit(db, "company.logo_uploaded", user=user, company_id=c.id, entity_type="company", entity_id=c.id,
          details={"filename": up.filename, "bytes": len(png)}, ip=client_ip(request))
    db.commit()
    return company_out(c)


@router.delete("/companies/{company_id}/logo", status_code=204, response_class=Response, response_model=None)
def delete_logo(
    company_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_company_perm(Perm.COMPANY_SETTINGS)),
    db: Session = Depends(get_db),
):
    c = db.get(Company, _resolve_company_id(user, company_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    (company_template_dir(c.id) / "logo.png").unlink(missing_ok=True)
    c.logo_path = None
    audit(db, "company.logo_deleted", user=user, company_id=c.id, entity_type="company", entity_id=c.id,
          ip=client_ip(request))
    db.commit()
    return Response(status_code=204)


@router.get("/companies/{company_id}/logo")
def get_logo(company_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = db.get(Company, company_id)  # RLS: nur eigene Firma (Superadmin: alle)
    if not c or not c.logo_path:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kein Logo vorhanden.")
    path = company_template_dir(c.id) / "logo.png"
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kein Logo vorhanden.")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-cache"})


# ---------------------------------------------------------------- Nutzer
@router.get("/users")
def list_users(
    company_id: uuid.UUID | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Nutzerliste. Firmen-Admins sehen alle Details; andere (für Projektzuweisung) nur aktive Nutzer."""
    cid = _resolve_company_id(user, company_id)
    q = select(User).where(User.company_id == cid).order_by(User.name, User.email)
    if not has_company_perm(user, Perm.COMPANY_USERS):
        if not has_company_perm(user, Perm.PROJECT_CREATE):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung.")
        q = q.where(User.active.is_(True))
        return [{"id": str(u.id), "email": u.email, "name": u.name, "role": u.role.value} for u in db.scalars(q)]
    return [user_admin_out(u) for u in db.scalars(q)]


@router.post("/users", status_code=201)
def create_user(
    data: UserIn,
    request: Request,
    company_id: uuid.UUID | None = None,
    user: User = Depends(require_company_perm(Perm.COMPANY_USERS)),
    db: Session = Depends(get_db),
) -> dict:
    cid = _resolve_company_id(user, company_id)
    if not can_assign_company_role(user, data.role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Diese Rolle darfst du nicht vergeben.")
    email = data.email.lower()
    # E-Mail ist instanzweit eindeutig – Prüfung über alle Mandanten
    with elevated(db):
        exists = db.scalar(select(func.count()).select_from(User).where(User.email == email))
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "Diese E-Mail-Adresse wird bereits verwendet.")
    if data.password and (err := validate_password_strength(data.password)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, err)
    new_user = User(
        company_id=cid, email=email, name=data.name, role=data.role,
        password_hash=hash_password(data.password or new_token(18)),
    )
    db.add(new_user)
    db.flush()
    link = None
    if not data.password:
        with elevated(db):
            link = create_reset_link(db, new_user)
            db.flush()
    audit(db, "user.created", user=user, company_id=cid, entity_type="user", entity_id=new_user.id,
          details={"email": email, "role": data.role.value}, ip=client_ip(request))
    db.commit()
    if link and data.send_invite:
        send_mail(email, "Zugang zu LegendenHelper",
                  f"Hallo {data.name or email},\n\nfür dich wurde ein Zugang angelegt. "
                  f"Bitte vergib über diesen Link dein Passwort:\n\n{link}\n")
    return {**user_admin_out(new_user), "setup_link": link}


def _get_company_user(db: Session, actor: User, user_id: uuid.UUID) -> User:
    target = db.get(User, user_id)
    if not target or (not actor.is_superadmin and target.company_id != actor.company_id) or target.is_superadmin:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nutzer nicht gefunden.")
    return target


@router.patch("/users/{user_id}")
def update_user(
    user_id: uuid.UUID,
    data: UserUpdate,
    request: Request,
    user: User = Depends(require_company_perm(Perm.COMPANY_USERS)),
    db: Session = Depends(get_db),
) -> dict:
    target = _get_company_user(db, user, user_id)
    changes = data.model_dump(exclude_unset=True)
    if target.id == user.id and (changes.get("active") is False or ("role" in changes and changes["role"] != target.role)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Du kannst deine eigene Rolle bzw. dein Konto nicht ändern.")
    if "role" in changes and not can_assign_company_role(user, changes["role"]):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Diese Rolle darfst du nicht vergeben.")
    for k, v in changes.items():
        setattr(target, k, v)
    if changes.get("active") is False:
        with elevated(db):
            db.execute(delete(AuthSession).where(AuthSession.user_id == target.id))
    audit(db, "user.updated", user=user, company_id=target.company_id, entity_type="user", entity_id=target.id,
          details={k: (v.value if hasattr(v, "value") else v) for k, v in changes.items()}, ip=client_ip(request))
    db.commit()
    return user_admin_out(target)


@router.post("/users/{user_id}/reset-link")
def user_reset_link(
    user_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_company_perm(Perm.COMPANY_USERS)),
    db: Session = Depends(get_db),
) -> dict:
    """Erzeugt einen Link zum Passwort-Setzen (z. B. wenn kein SMTP eingerichtet ist)."""
    target = _get_company_user(db, user, user_id)
    with elevated(db):
        link = create_reset_link(db, target)
        db.flush()
    audit(db, "user.reset_link_created", user=user, company_id=target.company_id, entity_type="user",
          entity_id=target.id, ip=client_ip(request))
    db.commit()
    return {"link": link}


# ---------------------------------------------------------------- Audit-Log
@router.get("/audit")
def list_audit(
    company_id: uuid.UUID | None = None,
    limit: int = 200,
    offset: int = 0,
    user: User = Depends(require_company_perm(Perm.COMPANY_AUDIT)),
    db: Session = Depends(get_db),
) -> list[dict]:
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000)).offset(offset)
    if user.is_superadmin:
        if company_id:
            q = q.where(AuditLog.company_id == company_id)
    else:
        q = q.where(AuditLog.company_id == user.company_id)
    return [
        {
            "id": a.id,
            "created_at": a.created_at.isoformat(),
            "user_email": a.user_email,
            "action": a.action,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "details": a.details,
            "ip": a.ip,
        }
        for a in db.scalars(q)
    ]


# ---------------------------------------------------------------- Import & KI
class ImportSettingsIn(BaseModel):
    default_cable_type: str | None = Field(None, max_length=40)
    ai_enabled: bool | None = None
    ai_model: str | None = Field(None, max_length=60, pattern=r"^[a-z0-9][a-z0-9.\-]*$")
    ai_key: str | None = Field(None, max_length=300)  # leer = Schlüssel löschen; nicht gesetzt = unverändert


def import_settings_out(c: Company) -> dict:
    from ..importers import ai as ai_adapter
    from ..importers.document import tesseract_available
    from ..services.analysis import ai_settings
    from ..services.importing import default_cable_type

    st = ai_settings(c)
    return {"default_cable_type": default_cable_type(c), "ai_enabled": st["enabled"], "ai_model": st["model"],
            "ai_key_set": st["key_set"], "ai_models": ai_adapter.MODELS, "ocr_available": tesseract_available()}


@router.get("/companies/{company_id}/import-settings")
def get_import_settings(company_id: uuid.UUID, user: User = Depends(require_company_perm(Perm.COMPANY_SETTINGS)),
                        db: Session = Depends(get_db)) -> dict:
    c = db.get(Company, _resolve_company_id(user, company_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    return import_settings_out(c)


@router.put("/companies/{company_id}/import-settings")
def put_import_settings(company_id: uuid.UUID, data: ImportSettingsIn, request: Request,
                        user: User = Depends(require_company_perm(Perm.COMPANY_SETTINGS)),
                        db: Session = Depends(get_db)) -> dict:
    """Der API-Schlüssel wird verschlüsselt gespeichert und nie wieder ausgegeben."""
    from ..core.security import encrypt_secret

    c = db.get(Company, _resolve_company_id(user, company_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    s = dict(c.settings or {})
    changes: dict = {}
    if data.default_cable_type is not None:
        s["default_cable_type"] = changes["default_cable_type"] = data.default_cable_type.strip()
    if data.ai_model is not None:
        s["ai_model"] = changes["ai_model"] = data.ai_model
    if data.ai_key is not None:
        key = data.ai_key.strip()
        if key:
            s["ai_key_enc"] = encrypt_secret(key)
            changes["ai_key"] = "gesetzt"
        else:
            s.pop("ai_key_enc", None)
            changes["ai_key"] = "gelöscht"
    if data.ai_enabled is not None:
        if data.ai_enabled and not s.get("ai_key_enc"):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bitte zuerst einen API-Schlüssel hinterlegen.")
        s["ai_enabled"] = changes["ai_enabled"] = data.ai_enabled
    if not s.get("ai_key_enc"):
        s["ai_enabled"] = False
    c.settings = s  # neues Objekt, damit die JSON-Änderung erkannt wird
    audit(db, "company.import_settings", user=user, company_id=c.id, entity_type="company", entity_id=c.id,
          details=changes, ip=client_ip(request))
    db.commit()
    return import_settings_out(c)


# ---------------------------------------------------------------- Grenzwerte Messprotokoll
class ProtocolLimitsIn(BaseModel):
    u0: float | None = Field(None, ge=50, le=1000)
    riso_min: float | None = Field(None, ge=0, le=1000)
    rpe_max: float | None = Field(None, ge=0, le=100)
    zs_factor: float | None = Field(None, ge=0.1, le=1)
    rcd_ta_max: float | None = Field(None, ge=1, le=5000)
    rcd_imess_min: float | None = Field(None, ge=0, le=2)
    rcd_imess_max: float | None = Field(None, ge=0, le=2)
    ul_max: float | None = Field(None, ge=1, le=500)
    drop_max: float | None = Field(None, ge=0, le=100)
    ia_factor: dict[str, float] | None = None
    gg_ia: dict[str, float] | None = None
    reset: bool = False  # alles auf Standard zurücksetzen


def _limits_out(c: Company) -> dict:
    from ..services import protocol as proto

    return {"limits": proto.limits_for(c.settings), "defaults": proto.DEFAULT_LIMITS,
            "custom": sorted((c.settings or {}).get("protocol_limits", {}))}


@router.get("/companies/{company_id}/protocol-limits")
def get_protocol_limits(company_id: uuid.UUID, user: User = Depends(require_company_perm(Perm.COMPANY_SETTINGS)),
                        db: Session = Depends(get_db)) -> dict:
    c = db.get(Company, _resolve_company_id(user, company_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    return _limits_out(c)


@router.put("/companies/{company_id}/protocol-limits")
def put_protocol_limits(company_id: uuid.UUID, data: ProtocolLimitsIn, request: Request,
                        user: User = Depends(require_company_perm(Perm.COMPANY_SETTINGS)),
                        db: Session = Depends(get_db)) -> dict:
    from ..services import protocol as proto

    c = db.get(Company, _resolve_company_id(user, company_id))
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    s = dict(c.settings or {})
    custom = {} if data.reset else dict(s.get("protocol_limits") or {})
    for k, v in data.model_dump(exclude_unset=True, exclude={"reset"}).items():
        if v is None:
            continue
        if k in ("ia_factor", "gg_ia"):
            v = {str(kk).strip().upper() if k == "ia_factor" else str(kk).strip(): float(vv)
                 for kk, vv in v.items() if str(kk).strip() and 0 < float(vv) < 100000}
        custom[k] = v
    lim = {**proto.DEFAULT_LIMITS, **custom}
    if float(lim["rcd_imess_min"]) > float(lim["rcd_imess_max"]):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Der untere RCD-Auslösestrom liegt über dem oberen.")
    s["protocol_limits"] = custom
    c.settings = s
    audit(db, "company.protocol_limits", user=user, company_id=c.id, entity_type="company", entity_id=c.id,
          details={"reset": data.reset, "fields": sorted(custom)}, ip=client_ip(request))
    db.commit()
    return _limits_out(c)
