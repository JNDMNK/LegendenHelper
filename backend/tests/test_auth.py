"""Login, CSRF, Rate-Limit, 2FA, Passwort-Reset."""
import pyotp
from sqlalchemy import select

from app.db import system_session
from app.models import AuditLog


def test_csrf_required(client, demo):
    r = client.c.post("/api/auth/login", json={"email": "admin@demo.local", "password": demo["password"]})
    assert r.status_code == 403
    assert "CSRF" in r.json()["detail"]


def test_login_logout_me(client, demo):
    assert client.get("/api/auth/me").status_code == 401
    r = client.login("admin@demo.local", demo["password"])
    assert r.json()["user"]["role"] == "admin"
    assert "httponly" in r.headers["set-cookie"].lower()
    me = client.get("/api/auth/me").json()
    assert me["company_name"] == "Demo Elektro GmbH"
    assert "company.users" in me["permissions"]
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_wrong_password_and_audit(client, demo):
    r = client.post("/api/auth/login", json={"email": "admin@demo.local", "password": "falsch"})
    assert r.status_code == 401
    assert r.json()["detail"] == "E-Mail oder Passwort ist falsch."
    with system_session() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.action == "auth.login_failed"))


def test_unknown_user_same_message(client, demo):
    r = client.post("/api/auth/login", json={"email": "gibts@nicht.de", "password": "x"})
    assert r.status_code == 401
    assert r.json()["detail"] == "E-Mail oder Passwort ist falsch."


def test_login_rate_limit(client, demo):
    for _ in range(10):
        client.post("/api/auth/login", json={"email": "monteur@demo.local", "password": "falsch"})
    r = client.post("/api/auth/login", json={"email": "monteur@demo.local", "password": demo["password"]})
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_inactive_user_cannot_login(client, demo):
    client.login("admin@demo.local", demo["password"])
    users = client.get("/api/users").json()
    leser = next(u for u in users if u["email"] == "leser@demo.local")
    assert client.patch(f"/api/users/{leser['id']}", json={"active": False}).status_code == 200
    other = type(client)()
    r = other.post("/api/auth/login", json={"email": "leser@demo.local", "password": demo["password"]})
    assert r.status_code == 401


def test_totp_flow(client, demo):
    client.login("monteur@demo.local", demo["password"])
    setup = client.post("/api/auth/mfa/setup").json()
    assert setup["qr_svg"].startswith("<?xml") or "<svg" in setup["qr_svg"]
    totp = pyotp.TOTP(setup["secret"])
    assert client.post("/api/auth/mfa/enable", json={"code": "000000"}).status_code == 400
    assert client.post("/api/auth/mfa/enable", json={"code": totp.now()}).status_code == 200
    client.post("/api/auth/logout")

    r = client.post("/api/auth/login", json={"email": "monteur@demo.local", "password": demo["password"]})
    assert r.json() == {"mfa_required": True}
    # Halb angemeldet: kein Zugriff auf die API
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/mfa/verify", json={"code": "123456"}).status_code == 401
    r = client.post("/api/auth/mfa/verify", json={"code": totp.now()})
    assert r.status_code == 200
    assert client.get("/api/auth/me").json()["totp_enabled"] is True


def test_password_reset_flow(client, demo, monkeypatch):
    sent = []
    monkeypatch.setattr("app.api.auth.send_mail", lambda to, subject, body: sent.append((to, body)))
    r = client.post("/api/auth/password/forgot", json={"email": "leser@demo.local"})
    assert r.status_code == 200
    assert sent and sent[0][0] == "leser@demo.local"
    link = next(line for line in sent[0][1].splitlines() if "token=" in line)
    token = link.split("token=")[1].strip()
    assert client.post("/api/auth/password/reset", json={"token": token, "new_password": "kurz"}).status_code == 400
    r = client.post("/api/auth/password/reset", json={"token": token, "new_password": "NeuesPasswort42"})
    assert r.status_code == 200
    # Token nur einmal verwendbar
    r = client.post("/api/auth/password/reset", json={"token": token, "new_password": "NochEinsNeu42"})
    assert r.status_code == 400
    client.login("leser@demo.local", "NeuesPasswort42")


def test_forgot_unknown_email_same_answer(client, demo):
    a = client.post("/api/auth/password/forgot", json={"email": "leser@demo.local"}).json()
    b = client.post("/api/auth/password/forgot", json={"email": "niemand@demo.local"}).json()
    assert a == b


def test_change_password(client, demo):
    client.login("monteur@demo.local", demo["password"])
    r = client.post("/api/auth/password/change", json={"current_password": "falsch", "new_password": "Abcdefgh123"})
    assert r.status_code == 400
    r = client.post("/api/auth/password/change",
                    json={"current_password": demo["password"], "new_password": "Abcdefgh123"})
    assert r.status_code == 200
    client.post("/api/auth/logout")
    client.login("monteur@demo.local", "Abcdefgh123")


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in r.headers["content-security-policy"]
