"""Erststart: Superadmin anlegen und optional Demo-Daten einspielen."""
from __future__ import annotations

import logging

from sqlalchemy import func, select

from ..config import get_settings
from ..core.security import hash_password
from ..db import system_session
from ..models import Company, CompanyRole, Distribution, NetForm, Project, ProjectMember, ProjectRole, User

log = logging.getLogger("legendenhelper.bootstrap")

DEMO_PASSWORD = "Demo-Passwort1"
DEMO_USERS = [
    ("admin@demo.local", "Anna Admin", CompanyRole.admin),
    ("leitung@demo.local", "Paul Projektleiter", CompanyRole.projektleiter),
    ("monteur@demo.local", "Max Monteur", CompanyRole.monteur),
    ("leser@demo.local", "Lea Leser", CompanyRole.leser),
]


def ensure_initial_admin() -> None:
    s = get_settings()
    with system_session() as db:
        if db.scalar(select(func.count()).select_from(User).where(User.is_superadmin.is_(True))):
            return
        if not s.initial_admin_email or not s.initial_admin_password:
            log.warning("Kein Superadmin vorhanden. INITIAL_ADMIN_EMAIL und INITIAL_ADMIN_PASSWORD setzen!")
            return
        db.add(
            User(
                email=s.initial_admin_email.lower().strip(),
                name="Superadmin",
                password_hash=hash_password(s.initial_admin_password),
                is_superadmin=True,
                role=CompanyRole.admin,
            )
        )
        log.info("Superadmin %s angelegt.", s.initial_admin_email)


def seed_demo() -> bool:
    """Legt die Demo-Firma an, falls sie noch nicht existiert. Gibt True zurück, wenn angelegt."""
    with system_session() as db:
        if db.scalar(select(User).where(User.email == DEMO_USERS[0][0])):
            return False
        company = Company(
            name="Demo Elektro GmbH",
            street="Musterstraße 1",
            zip_code="12345",
            city="Musterstadt",
            phone="01234 56789-0",
            email="info@demo-elektro.local",
            settings={},
        )
        db.add(company)
        db.flush()
        users = {}
        for email, name, role in DEMO_USERS:
            u = User(company_id=company.id, email=email, name=name, role=role,
                     password_hash=hash_password(DEMO_PASSWORD))
            db.add(u)
            users[role] = u
        db.flush()
        project = Project(
            company_id=company.id,
            name="Neubau Bürogebäude Musterstraße",
            number="2026-001",
            customer="Muster Immobilien GmbH",
            customer_street="Hauptstraße 10",
            customer_zip="12345",
            customer_city="Musterstadt",
            street="Musterstraße 5",
            zip_code="12345",
            city="Musterstadt",
            notes="Demo-Projekt",
            created_by_id=users[CompanyRole.projektleiter].id,
        )
        db.add(project)
        db.flush()
        db.add_all([
            ProjectMember(company_id=company.id, project_id=project.id,
                          user_id=users[CompanyRole.projektleiter].id, role=ProjectRole.projektleiter),
            ProjectMember(company_id=company.id, project_id=project.id,
                          user_id=users[CompanyRole.monteur].id, role=ProjectRole.monteur),
            ProjectMember(company_id=company.id, project_id=project.id,
                          user_id=users[CompanyRole.leser].id, role=ProjectRole.leser),
        ])
        db.add(Distribution(
            company_id=company.id, project_id=project.id, name="UV-EG-01", location="Erdgeschoss",
            room="Technikraum 0.12", feed="NYY-J 5x16 aus HV", net_form=NetForm.TN_S,
        ))
        log.info("Demo-Daten angelegt (Passwort aller Demo-Nutzer: %s).", DEMO_PASSWORD)
        return True


def bootstrap() -> None:
    s = get_settings()
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    s.template_dir.mkdir(parents=True, exist_ok=True)
    ensure_initial_admin()
    if s.seed_demo:
        seed_demo()
