"""Mandantentrennung (App + RLS) und projektbezogene Berechtigungen."""
import uuid

from sqlalchemy import select, text

from app.db import SessionLocal, set_tenant
from app.models import Company, Project


def _project_id(client):
    return client.get("/api/projects").json()[0]["id"]


def test_rls_blocks_other_tenant_at_db_level(demo):
    db = SessionLocal()
    try:
        set_tenant(db, None, bypass=True)
        demo_company = db.scalar(select(Company).where(Company.name == "Demo Elektro GmbH"))
        db.commit()
        set_tenant(db, demo_company.id)
        names = {p.name for p in db.scalars(select(Project))}
        assert names == {"Neubau Bürogebäude Musterstraße"}
        assert db.get(Project, uuid.UUID(demo["other_project_id"])) is None
        # Auch rohes SQL sieht nichts Fremdes
        assert db.execute(text("SELECT count(*) FROM projects")).scalar() == 1
        # Ohne Mandant: gar nichts
        db.commit()
        set_tenant(db, None)
        assert db.execute(text("SELECT count(*) FROM projects")).scalar() == 0
    finally:
        db.close()


def test_rls_blocks_insert_into_other_tenant(demo):
    db = SessionLocal()
    try:
        set_tenant(db, None, bypass=True)
        demo_company = db.scalar(select(Company).where(Company.name == "Demo Elektro GmbH"))
        other_company = db.scalar(select(Company).where(Company.name == "Fremdfirma GmbH"))
        db.commit()
        set_tenant(db, demo_company.id)
        db.add(Project(company_id=other_company.id, name="Einschleusen"))
        try:
            db.commit()
            raised = False
        except Exception:  # noqa: BLE001
            raised = True
            db.rollback()
        assert raised, "RLS muss Inserts in fremde Mandanten verhindern"
    finally:
        db.close()


def test_api_other_tenant_project_404(client, demo):
    client.login("admin@demo.local", demo["password"])
    assert client.get(f"/api/projects/{demo['other_project_id']}").status_code == 404
    assert len(client.get("/api/projects").json()) == 1
    assert [c["name"] for c in client.get("/api/companies").json()] == ["Demo Elektro GmbH"]


def test_admin_cannot_manage_other_company_users(client, demo):
    client.login("admin@fremd.local", demo["password"])
    emails = {u["email"] for u in client.get("/api/users").json()}
    assert emails == {"admin@fremd.local"}


def test_monteur_sees_only_assigned(client, demo):
    client.login("monteur@demo.local", demo["password"])
    projects = client.get("/api/projects").json()
    assert len(projects) == 1 and projects[0]["my_role"] == "monteur"
    pid = projects[0]["id"]
    assert client.patch(f"/api/projects/{pid}", json={"name": "X"}).status_code == 403
    assert client.post(f"/api/projects/{pid}/distributions", json={"name": "UV-2"}).status_code == 403
    assert client.post("/api/projects", json={"name": "Neu"}).status_code == 403
    assert client.get("/api/users").status_code == 403


def test_leser_read_only(client, demo):
    client.login("leser@demo.local", demo["password"])
    pid = _project_id(client)
    detail = client.get(f"/api/projects/{pid}").json()
    assert detail["permissions"] == ["pdf.export", "project.view"]
    dist_id = detail["distributions"][0]["id"]
    assert client.get(f"/api/distributions/{dist_id}").status_code == 200
    assert client.patch(f"/api/distributions/{dist_id}", json={"room": "X"}).status_code == 403
    assert client.delete(f"/api/projects/{pid}").status_code == 403


def test_unassigned_monteur_has_no_access(client, demo):
    client.login("admin@demo.local", demo["password"])
    pid = _project_id(client)
    users = {u["email"]: u for u in client.get("/api/users").json()}
    assert client.delete(f"/api/projects/{pid}/members/{users['monteur@demo.local']['id']}").status_code == 204
    m = type(client)()
    m.login("monteur@demo.local", demo["password"])
    assert m.get("/api/projects").json() == []
    assert m.get(f"/api/projects/{pid}").status_code == 404


def test_projektleiter_workflow(client, demo):
    client.login("leitung@demo.local", demo["password"])
    r = client.post("/api/projects", json={"name": "Sanierung Halle 3", "number": "2026-002"})
    assert r.status_code == 201
    pid = r.json()["id"]
    r = client.post(f"/api/projects/{pid}/distributions", json={"name": "UV-OG-01", "net_form": "TN-C-S"})
    assert r.status_code == 201
    assert r.json()["net_form"] == "TN-C-S"
    users = {u["email"]: u for u in client.get("/api/users").json()}
    r = client.put(f"/api/projects/{pid}/members", json={"user_id": users["leser@demo.local"]["id"], "role": "monteur"})
    assert r.status_code == 200
    assert client.delete(f"/api/projects/{pid}").status_code == 403  # Löschen nur Admin
    lea = type(client)()
    lea.login("leser@demo.local", demo["password"])
    roles = {p["name"]: p["my_role"] for p in lea.get("/api/projects").json()}
    assert roles["Sanierung Halle 3"] == "monteur"


def test_cannot_assign_foreign_user(client, demo):
    client.login("admin@demo.local", demo["password"])
    pid = _project_id(client)
    s = type(client)()
    s.login("super@instanz.local", demo["password"])
    foreign = next(u for u in s.get("/api/users", params={"company_id": s.get("/api/companies").json()[1]["id"]}).json()
                   if u["email"] == "admin@fremd.local")
    r = client.put(f"/api/projects/{pid}/members", json={"user_id": foreign["id"], "role": "leser"})
    assert r.status_code == 404


def test_superadmin_creates_company(client, demo):
    client.login("super@instanz.local", demo["password"])
    r = client.post("/api/companies", json={"name": "Neue Firma", "admin_email": "chef@neu.local"})
    assert r.status_code == 201
    assert "token=" in r.json()["admin_setup_link"]
    assert len(client.get("/api/companies").json()) == 3
    a = type(client)()
    a.login("admin@demo.local", demo["password"])
    assert a.post("/api/companies", json={"name": "X", "admin_email": "x@x.local"}).status_code == 403


def test_audit_log_visible_to_admin_only(client, demo):
    client.login("admin@demo.local", demo["password"])
    actions = [a["action"] for a in client.get("/api/audit").json()]
    assert "auth.login" in actions
    m = type(client)()
    m.login("monteur@demo.local", demo["password"])
    assert m.get("/api/audit").status_code == 403


def test_user_admin_roles(client, demo):
    client.login("admin@demo.local", demo["password"])
    r = client.post("/api/users", json={"email": "neu@demo.local", "name": "Neu", "role": "monteur"})
    assert r.status_code == 201 and "token=" in r.json()["setup_link"]
    assert client.post("/api/users", json={"email": "admin@fremd.local", "role": "leser"}).status_code == 409
    me = client.get("/api/auth/me").json()
    assert client.patch(f"/api/users/{me['id']}", json={"role": "leser"}).status_code == 400


def test_assignable_users_via_project_role(client, demo):
    """Ein Monteur mit Projektrolle Projektleiter darf Mitglieder verwalten."""
    client.login("admin@demo.local", demo["password"])
    pid = _project_id(client)
    users = {u["email"]: u for u in client.get("/api/users").json()}
    client.put(f"/api/projects/{pid}/members", json={"user_id": users["monteur@demo.local"]["id"], "role": "projektleiter"})
    m = type(client)()
    m.login("monteur@demo.local", demo["password"])
    r = m.get(f"/api/projects/{pid}/assignable-users")
    assert r.status_code == 200
    assert {u["email"] for u in r.json()} >= {"leser@demo.local", "admin@demo.local"}
    lea = type(client)()
    lea.login("leser@demo.local", demo["password"])
    assert lea.get(f"/api/projects/{pid}/assignable-users").status_code == 403
