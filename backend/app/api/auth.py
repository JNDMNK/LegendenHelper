"""Anmeldung, Abmeldung, 2FA (TOTP), Passwort ändern/zurücksetzen."""
from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import pyotp
import qrcode
import qrcode.image.svg
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from ..core.types import Email
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.permissions import company_permissions
from ..core.ratelimit import RateLimiter
from ..core.security import (
    decrypt_secret,
    dummy_verify,
    encrypt_secret,
    hash_password,
    needs_rehash,
    new_token,
    token_hash,
    validate_password_strength,
    verify_password,
)
from ..db import get_db, set_tenant
from ..models import AuthSession, PasswordResetToken, User
from ..services.audit import audit
from ..services.mail import send_mail
from .deps import CSRF_COOKIE, SESSION_COOKIE, client_ip, current_user, mfa_pending_session

router = APIRouter(prefix="/api/auth", tags=["auth"])

_settings = get_settings()
login_limiter = RateLimiter(_settings.login_rate_limit, _settings.login_rate_window_s)
reset_limiter = RateLimiter(5, 3600)

MFA_PENDING_MINUTES = 5
RESET_TOKEN_HOURS = 2


# ---------------------------------------------------------------- Schemas
class LoginIn(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=500)
    remember: bool = False


class MfaIn(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str = Field(max_length=500)


class ForgotIn(BaseModel):
    email: Email


class ResetIn(BaseModel):
    token: str
    new_password: str = Field(max_length=500)


def user_out(user: User) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "name": user.name,
        "role": user.role.value,
        "is_superadmin": user.is_superadmin,
        "company_id": str(user.company_id) if user.company_id else None,
        "company_name": user.company.name if user.company else None,
        "totp_enabled": user.totp_enabled,
        "permissions": sorted(p.value for p in company_permissions(user)),
    }


# ---------------------------------------------------------------- Helpers
def _set_cookie(response: Response, name: str, value: str, max_age: int | None, httponly: bool = True) -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        httponly=httponly,
        secure=_settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def set_csrf_cookie(response: Response) -> str:
    token = new_token(24)
    _set_cookie(response, CSRF_COOKIE, token, max_age=None, httponly=False)
    return token


def _create_session(db: Session, user: User, request: Request, *, mfa_pending: bool, remember: bool) -> str:
    token = new_token()
    if mfa_pending:
        lifetime = timedelta(minutes=MFA_PENDING_MINUTES)
    elif remember:
        lifetime = timedelta(days=_settings.session_remember_days)
    else:
        lifetime = timedelta(hours=_settings.session_hours)
    db.add(
        AuthSession(
            token_hash=token_hash(token),
            user_id=user.id,
            mfa_pending=mfa_pending,
            expires_at=datetime.now(UTC) + lifetime,
            ip=client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:300],
        )
    )
    return token


def _finish_login(db: Session, user: User, request: Request, response: Response, remember: bool) -> None:
    token = _create_session(db, user, request, mfa_pending=False, remember=remember)
    user.last_login_at = datetime.now(UTC)
    audit(db, "auth.login", user=user, ip=client_ip(request))
    db.commit()
    max_age = _settings.session_remember_days * 86400 if remember else None
    _set_cookie(response, SESSION_COOKIE, token, max_age=max_age)
    set_csrf_cookie(response)  # neues CSRF-Token nach Login (Session-Fixation vermeiden)


# ---------------------------------------------------------------- Endpunkte
@router.get("/csrf")
def csrf(response: Response) -> dict:
    """Setzt ein CSRF-Cookie. Das Frontend sendet den Wert als Header X-CSRF-Token zurück."""
    return {"csrf_token": set_csrf_cookie(response)}


@router.post("/login")
def login(data: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    ip = client_ip(request)
    email = data.email.lower().strip()
    keys = (f"ip:{ip}", f"email:{email}")
    if any(login_limiter.is_blocked(k) for k in keys):
        retry = max(login_limiter.retry_after(k) for k in keys)
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Zu viele Anmeldeversuche. Bitte in {max(1, retry // 60)} Minute(n) erneut versuchen.",
            headers={"Retry-After": str(retry)},
        )

    set_tenant(db, None, bypass=True)
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        dummy_verify()
        ok = False
    else:
        ok = verify_password(user.password_hash, data.password)
    company_inactive = bool(user and user.company and not user.company.active and not user.is_superadmin)
    if not ok or not user or not user.active or company_inactive:
        for k in keys:
            login_limiter.hit(k)
        audit(db, "auth.login_failed", company_id=user.company_id if user else None,
              details={"email": email}, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "E-Mail oder Passwort ist falsch.")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(data.password)

    if user.totp_enabled:
        token = _create_session(db, user, request, mfa_pending=True, remember=data.remember)
        db.commit()
        _set_cookie(response, SESSION_COOKIE, token, max_age=MFA_PENDING_MINUTES * 60)
        response.set_cookie("lh_remember", "1" if data.remember else "0", max_age=MFA_PENDING_MINUTES * 60,
                            httponly=True, secure=_settings.cookie_secure, samesite="lax")
        return {"mfa_required": True}

    login_limiter.reset(f"email:{email}")
    _finish_login(db, user, request, response, data.remember)
    return {"mfa_required": False, "user": user_out(user)}


@router.post("/mfa/verify")
def mfa_verify(
    data: MfaIn,
    request: Request,
    response: Response,
    sess: AuthSession = Depends(mfa_pending_session),
    db: Session = Depends(get_db),
) -> dict:
    ip = client_ip(request)
    key = f"mfa:{sess.user_id}"
    if login_limiter.is_blocked(key) or login_limiter.is_blocked(f"ip:{ip}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Zu viele Versuche. Bitte später erneut anmelden.")
    user = sess.user
    secret = decrypt_secret(user.totp_secret_enc or "")
    if not secret or not pyotp.TOTP(secret).verify(data.code.strip(), valid_window=1):
        login_limiter.hit(key)
        login_limiter.hit(f"ip:{ip}")
        audit(db, "auth.mfa_failed", user=user, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Der Code ist ungültig.")
    db.delete(sess)
    remember = request.cookies.get("lh_remember") == "1"
    response.delete_cookie("lh_remember", path="/")
    login_limiter.reset(key)
    _finish_login(db, user, request, response, remember)
    return {"user": user_out(user)}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        set_tenant(db, None, bypass=True)
        sess = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash(token)))
        if sess:
            audit(db, "auth.logout", user=sess.user, ip=client_ip(request))
            db.delete(sess)
            db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    set_csrf_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return user_out(user)


@router.post("/password/change")
def change_password(
    data: PasswordChangeIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    if not verify_password(user.password_hash, data.current_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Das aktuelle Passwort ist falsch.")
    if err := validate_password_strength(data.new_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, err)
    user.password_hash = hash_password(data.new_password)
    user.password_changed_at = datetime.now(UTC)
    # Alle anderen Sessions beenden
    current = request.state.auth_session
    set_tenant(db, None, bypass=True)
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.id != current.id))
    audit(db, "auth.password_changed", user=user, ip=client_ip(request))
    db.commit()
    return {"ok": True}


def create_reset_link(db: Session, user: User) -> str:
    token = new_token()
    db.add(
        PasswordResetToken(
            token_hash=token_hash(token),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(hours=RESET_TOKEN_HOURS),
        )
    )
    return f"{_settings.public_base_url.rstrip('/')}/passwort-zuruecksetzen?token={token}"


@router.post("/password/forgot")
def forgot_password(data: ForgotIn, request: Request, db: Session = Depends(get_db)) -> dict:
    ip = client_ip(request)
    email = data.email.lower().strip()
    # Antwort immer gleich – keine Auskunft, ob die Adresse existiert
    answer = {"ok": True, "message": "Falls ein Konto existiert, wurde eine E-Mail mit einem Link versendet."}
    if reset_limiter.is_blocked(f"ip:{ip}") or reset_limiter.is_blocked(f"email:{email}"):
        return answer
    reset_limiter.hit(f"ip:{ip}")
    reset_limiter.hit(f"email:{email}")
    set_tenant(db, None, bypass=True)
    user = db.scalar(select(User).where(User.email == email, User.active.is_(True)))
    if user:
        link = create_reset_link(db, user)
        audit(db, "auth.password_reset_requested", user=user, ip=ip)
        db.commit()
        send_mail(
            user.email,
            "Passwort zurücksetzen – LegendenHelper",
            f"Hallo {user.name or user.email},\n\nüber folgenden Link kannst du ein neues Passwort vergeben "
            f"(gültig für {RESET_TOKEN_HOURS} Stunden):\n\n{link}\n\n"
            "Falls du das nicht angefordert hast, kannst du diese E-Mail ignorieren.\n",
        )
    return answer


@router.post("/password/reset")
def reset_password(data: ResetIn, request: Request, db: Session = Depends(get_db)) -> dict:
    if err := validate_password_strength(data.new_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, err)
    set_tenant(db, None, bypass=True)
    rt = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash(data.token)))
    now = datetime.now(UTC)
    if not rt or rt.used_at or rt.expires_at <= now:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Der Link ist ungültig oder abgelaufen.")
    user = db.get(User, rt.user_id)
    if not user or not user.active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Der Link ist ungültig oder abgelaufen.")
    user.password_hash = hash_password(data.new_password)
    user.password_changed_at = now
    rt.used_at = now
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    audit(db, "auth.password_reset", user=user, ip=client_ip(request))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 2FA einrichten
@router.post("/mfa/setup")
def mfa_setup(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if user.totp_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "2FA ist bereits aktiv.")
    secret = pyotp.random_base32()
    user.totp_secret_enc = encrypt_secret(secret)
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=_settings.app_name)
    img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=8)
    buf = io.BytesIO()
    img.save(buf)
    return {"secret": secret, "otpauth_uri": uri, "qr_svg": buf.getvalue().decode()}


@router.post("/mfa/enable")
def mfa_enable(data: MfaIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    secret = decrypt_secret(user.totp_secret_enc or "")
    if not secret or not pyotp.TOTP(secret).verify(data.code.strip(), valid_window=1):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Der Code ist ungültig.")
    user.totp_enabled = True
    audit(db, "auth.mfa_enabled", user=user, ip=client_ip(request))
    db.commit()
    return {"ok": True}


@router.post("/mfa/disable")
def mfa_disable(data: MfaIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    secret = decrypt_secret(user.totp_secret_enc or "")
    if not user.totp_enabled or not secret or not pyotp.TOTP(secret).verify(data.code.strip(), valid_window=1):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Der Code ist ungültig.")
    user.totp_enabled = False
    user.totp_secret_enc = None
    audit(db, "auth.mfa_disabled", user=user, ip=client_ip(request))
    db.commit()
    return {"ok": True}
