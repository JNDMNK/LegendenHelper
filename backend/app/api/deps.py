"""Gemeinsame FastAPI-Abhängigkeiten: aktueller Nutzer, Mandantenkontext, Berechtigungen."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.permissions import Perm, effective_project_role, has_company_perm, project_permissions
from ..core.security import token_hash
from ..db import get_db, set_tenant
from ..models import AuthSession, Distribution, Project, ProjectMember, User

SESSION_COOKIE = "lh_session"
CSRF_COOKIE = "lh_csrf"
CSRF_HEADER = "x-csrf-token"


def client_ip(request: Request) -> str:
    # request.client wird von uvicorn (--proxy-headers) aus X-Forwarded-For gesetzt,
    # sofern der Proxy in FORWARDED_ALLOW_IPS steht.
    return request.client.host if request.client else ""


def _load_session(db: Session, request: Request, allow_mfa_pending: bool = False) -> AuthSession | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    set_tenant(db, None, bypass=True)
    sess = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash(token)))
    now = datetime.now(UTC)
    if not sess or sess.expires_at <= now:
        return None
    if sess.mfa_pending and not allow_mfa_pending:
        return None
    if not sess.user.active or (sess.user.company and not sess.user.company.active and not sess.user.is_superadmin):
        return None
    if now - sess.last_seen_at > timedelta(minutes=5):
        sess.last_seen_at = now
        db.commit()
    return sess


def get_session_optional(request: Request, db: Session = Depends(get_db)) -> AuthSession | None:
    return _load_session(db, request)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    sess = _load_session(db, request)
    if not sess:
        set_tenant(db, None, bypass=False)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Nicht angemeldet.")
    user = sess.user
    request.state.user = user
    request.state.auth_session = sess
    # Ab hier sieht die DB-Session nur noch Daten des eigenen Mandanten (Superadmin: alle)
    set_tenant(db, user.company_id, bypass=user.is_superadmin)
    return user


def mfa_pending_session(request: Request, db: Session = Depends(get_db)) -> AuthSession:
    sess = _load_session(db, request, allow_mfa_pending=True)
    if not sess or not sess.mfa_pending:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Keine ausstehende Anmeldung.")
    return sess


def require_company_perm(perm: Perm):
    def dep(user: User = Depends(current_user)) -> User:
        if not has_company_perm(user, perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung.")
        return user

    return dep


def require_superadmin(user: User = Depends(current_user)) -> User:
    if not user.is_superadmin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Nur für Superadmins.")
    return user


class ProjectAccess:
    """Projekt + wirksame Rolle + Berechtigungen des aktuellen Nutzers."""

    def __init__(self, project: Project, role: str, user: User) -> None:
        self.project = project
        self.role = role
        self.user = user
        self.perms = project_permissions(role)

    def require(self, perm: Perm) -> None:
        if perm not in self.perms:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung für diese Aktion.")


def load_project_access(db: Session, user: User, project_id: uuid.UUID) -> ProjectAccess:
    project = db.get(Project, project_id)  # RLS: fremde Mandanten liefern None
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Projekt nicht gefunden.")
    membership = db.scalar(
        select(ProjectMember.role).where(ProjectMember.project_id == project.id, ProjectMember.user_id == user.id)
    )
    role = effective_project_role(user, project.company_id, membership)
    if not role:
        # Kein Hinweis auf Existenz geben
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Projekt nicht gefunden.")
    return ProjectAccess(project, role, user)


def project_access(project_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> ProjectAccess:
    return load_project_access(db, user, project_id)


def load_distribution(db: Session, user: User, distribution_id: uuid.UUID) -> tuple[Distribution, ProjectAccess]:
    dist = db.get(Distribution, distribution_id)
    if not dist:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Verteilung nicht gefunden.")
    return dist, load_project_access(db, user, dist.project_id)
