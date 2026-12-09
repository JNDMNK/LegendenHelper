"""Test-Setup: echte PostgreSQL-Datenbank (wegen RLS), Schema per Alembic.

TEST_DATABASE_URL muss auf eine leere Test-DB zeigen, deren Nutzer Superuser ist
(wie der Standard-Nutzer im offiziellen postgres-Container).
"""
from __future__ import annotations

import os

import pytest

TEST_DB = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://lh_owner:owner@localhost:5433/legendenhelper_test"
)
os.environ["DATABASE_URL"] = TEST_DB
os.environ["ENVIRONMENT"] = "test"
os.environ["COOKIE_SECURE"] = "false"
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ.setdefault("DATA_DIR", "/tmp/legendenhelper-test-data")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.api.auth import login_limiter, reset_limiter  # noqa: E402
from app.main import app  # noqa: E402
from app.services import analysis  # noqa: E402

analysis.SYNC = True  # Planauswertung im Test direkt ausführen

TABLES = [
    "import_applications", "import_files", "change_log", "circuits", "rails", "audit_log", "auth_sessions", "password_reset_tokens", "distributions", "project_members",
    "projects", "users", "companies",
]


@pytest.fixture(scope="session", autouse=True)
def _schema():
    eng = create_engine(TEST_DB)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    cfg.attributes["database_url"] = TEST_DB
    command.upgrade(cfg, "head")
    yield
    eng.dispose()


@pytest.fixture(autouse=True)
def _clean():
    eng = create_engine(TEST_DB)
    with eng.begin() as c:
        c.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))
    eng.dispose()
    login_limiter.reset()
    reset_limiter.reset()
    from app.api.export import mail_limiter
    mail_limiter.reset()
    yield


class ApiClient:
    """TestClient mit automatischem CSRF-Header."""

    def __init__(self) -> None:
        self.c = TestClient(app)
        self.refresh_csrf()

    def refresh_csrf(self) -> None:
        self.c.get("/api/auth/csrf")

    def _h(self) -> dict:
        return {"X-CSRF-Token": self.c.cookies.get("lh_csrf", "")}

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, **kw):
        return self.c.post(url, headers=self._h(), **kw)

    def patch(self, url, **kw):
        return self.c.patch(url, headers=self._h(), **kw)

    def put(self, url, **kw):
        return self.c.put(url, headers=self._h(), **kw)

    def delete(self, url, **kw):
        return self.c.delete(url, headers=self._h(), **kw)

    def login(self, email: str, password: str):
        r = self.post("/api/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return r


@pytest.fixture
def client():
    return ApiClient()


@pytest.fixture
def demo():
    """Demo-Firma + zweite Firma (für Mandantentrennung) + Superadmin."""
    from app.core.security import hash_password
    from app.db import system_session
    from app.models import Company, CompanyRole, Distribution, Project, User
    from app.services.bootstrap import DEMO_PASSWORD, seed_demo

    seed_demo(legend=False)
    with system_session() as db:
        other = Company(name="Fremdfirma GmbH", settings={})
        db.add(other)
        db.flush()
        db.add(User(company_id=other.id, email="admin@fremd.local", name="Fremd Admin", role=CompanyRole.admin,
                    password_hash=hash_password(DEMO_PASSWORD)))
        p = Project(company_id=other.id, name="Geheimes Projekt")
        db.add(p)
        db.flush()
        od = Distribution(company_id=other.id, project_id=p.id, name="UV-FREMD")
        db.add(od)
        db.flush()
        other_distribution_id = str(od.id)
        db.add(User(email="super@instanz.local", name="Super", is_superadmin=True, role=CompanyRole.admin,
                    password_hash=hash_password(DEMO_PASSWORD)))
        other_project_id = str(p.id)
    return {"password": DEMO_PASSWORD, "other_project_id": other_project_id,
            "other_distribution_id": other_distribution_id}
