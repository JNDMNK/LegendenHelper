"""Datenbankanbindung inkl. Mandantenkontext für PostgreSQL Row-Level-Security.

Jede Transaktion läuft unter der Rolle ``lh_rls`` (ohne BYPASSRLS). Die RLS-Policies
lesen den Mandanten aus ``app.company_id``. Superadmin-Zugriffe und System-Aufgaben
(Login-Lookup, Seed) setzen ``app.bypass = on``. Der Kontext wird bei *jedem*
Transaktionsbeginn neu gesetzt – auch nach einem ``commit()`` innerhalb eines Requests.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings

RLS_ROLE = "lh_rls"


class Base(DeclarativeBase):
    pass


_settings = get_settings()
engine = create_engine(_settings.database_url, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def set_tenant(db: Session, company_id: uuid.UUID | None, bypass: bool = False) -> None:
    """Setzt den Mandantenkontext für alle folgenden Transaktionen dieser Session."""
    db.info["company_id"] = str(company_id) if company_id else ""
    db.info["bypass"] = bypass
    if db.in_transaction():
        _apply_context(db.connection(), db.info)


def _apply_context(conn, info: dict) -> None:
    conn.execute(text(f"SET LOCAL ROLE {RLS_ROLE}"))
    conn.execute(
        text("SELECT set_config('app.company_id', :cid, true), set_config('app.bypass', :bp, true)"),
        {"cid": info.get("company_id", ""), "bp": "on" if info.get("bypass") else "off"},
    )


@event.listens_for(Session, "after_begin")
def _after_begin(session: Session, transaction, connection) -> None:  # noqa: ARG001
    if session.info.get("rls_disabled"):
        return
    _apply_context(connection, session.info)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    db.info.update(company_id="", bypass=False)
    try:
        yield db
    finally:
        db.close()


@contextmanager
def system_session() -> Iterator[Session]:
    """Session für System-Aufgaben (Seed, Bootstrap) – sieht alle Mandanten."""
    db = SessionLocal()
    db.info.update(company_id="", bypass=True)
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def elevated(db: Session) -> Iterator[Session]:
    """Vorübergehend mandantenübergreifend arbeiten (z. B. instanzweite E-Mail-Prüfung)."""
    prev_cid, prev_bp = db.info.get("company_id", ""), db.info.get("bypass", False)
    set_tenant(db, None, bypass=True)
    try:
        yield db
    finally:
        db.info["company_id"], db.info["bypass"] = prev_cid, prev_bp
        if db.in_transaction():
            _apply_context(db.connection(), db.info)
