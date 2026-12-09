"""Erststart: Superadmin anlegen und optional Demo-Daten einspielen."""
from __future__ import annotations

import logging
from datetime import date

from sqlalchemy import func, select

from ..config import get_settings
from ..core.security import hash_password
from ..db import system_session
from ..models import (
    Company,
    CompanyRole,
    Customer,
    Distribution,
    MeasuringDevice,
    NetForm,
    Project,
    ProjectMember,
    ProjectRole,
    User,
)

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


def seed_demo(legend: bool = True) -> bool:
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
        customer = Customer(company_id=company.id, name="Muster Immobilien GmbH", customer_number="K-1001",
                            street="Hauptstraße 10", zip_code="12345", city="Musterstadt", contact="Frau Beispiel",
                            phone="01234 98765-0", email="verwaltung@muster-immobilien.local")
        db.add(customer)
        db.flush()
        project = Project(
            company_id=company.id,
            customer_id=customer.id,
            customer_number="K-1001",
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
        dist = Distribution(
            company_id=company.id, project_id=project.id, name="UV-EG-01", location="Erdgeschoss",
            room="Technikraum 0.12", feed="NYY-J 5x16 aus HV", net_form=NetForm.TN_S,
        )
        db.add(dist)
        db.add_all([
            MeasuringDevice(company_id=company.id, manufacturer="Musterwerk", model="Installationstester IT-1",
                            serial_number="IT1-000123", calibrated_until=date(date.today().year + 1, 3, 31)),
            MeasuringDevice(company_id=company.id, manufacturer="Musterwerk", model="Drehfeldanzeiger DF-2",
                            serial_number="DF2-004711"),
        ])
        db.flush()
        if legend:
            _seed_legend(db, dist)
        log.info("Demo-Daten angelegt (Passwort aller Demo-Nutzer: %s).", DEMO_PASSWORD)
        return True


# (Reihe, BMK, FI, Bezeichnung, Typ, Char., In, Pole, IΔn, RCD-Typ, Querschnitt)
_DEMO_LEGEND = [
    (0, "-Q1", "", "Hauptschalter UV", "Hauptschalter", "", "63", "3", "", "", ""),
    (0, "-F1", "", "Überspannungsschutz", "Überspannungsschutz", "", "", "3+N", "", "", ""),
    (1, "-FI1", "", "FI Büro Nord", "RCD", "", "40", "3+N", "30", "A", ""),
    (1, "-F2", "FI1", "Beleuchtung Büro 0.01–0.03", "LS", "B", "10", "1", "", "", "3x1,5"),
    (1, "-F3", "FI1", "Steckdosen Büro 0.01", "LS", "B", "16", "1", "", "", "3x2,5"),
    (1, "-F4", "FI1", "Steckdosen Büro 0.02", "LS", "B", "16", "1", "", "", "3x2,5"),
    (1, "-F5", "FI1", "Steckdosen Büro 0.03", "LS", "B", "16", "1", "", "", "3x2,5"),
    (2, "-F6", "", "Teeküche Geschirrspüler", "RCBO", "B", "16", "1+N", "30", "A", "3x2,5"),
    (2, "-F7", "", "Durchlauferhitzer Teeküche", "LS", "B", "32", "3", "", "", "5x6"),
    (2, "-F8", "", "Lüftungsgerät", "LS", "C", "16", "3", "", "", "5x2,5"),
]


def _seed_legend(db, dist: Distribution) -> None:
    from ..models import Circuit, Rail

    rails = []
    for i, name in enumerate(["Reihe 1 – Einspeisung", "Reihe 2 – Büros", "Reihe 3 – Küche/Technik"]):
        r = Rail(company_id=dist.company_id, distribution_id=dist.id, name=name, position=i)
        db.add(r)
        rails.append(r)
    db.flush()
    for pos, (ri, bmk, fi, desc, typ, ch, rated, poles, idn, rt, qs) in enumerate(_DEMO_LEGEND):
        db.add(Circuit(
            company_id=dist.company_id, distribution_id=dist.id, rail_id=rails[ri].id, position=pos,
            bmk=bmk, rcd_ref=fi, description=desc, device_type=typ, characteristic=ch, rated_current=rated,
            poles=poles, rcd_residual_ma=idn, rcd_type=rt, cable_type="NYM-J" if qs else "",
            cable_cross_section=qs, cable_suggested=bool(qs), hidden=typ == "Überspannungsschutz",
        ))


def bootstrap() -> None:
    s = get_settings()
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    s.template_dir.mkdir(parents=True, exist_ok=True)
    ensure_initial_admin()
    if s.seed_demo:
        seed_demo()
