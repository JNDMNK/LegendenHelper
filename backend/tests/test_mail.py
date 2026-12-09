"""E-Mail-Versand von Legende und Prüfprotokoll (SMTP wird simuliert)."""
import pytest

from app.config import get_settings
from app.services import mail


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.test")
    monkeypatch.setattr(mail, "_deliver", lambda msg: sent.append(msg))
    return sent


def _ids(client):
    pid = client.get("/api/projects").json()[0]["id"]
    did = client.get(f"/api/projects/{pid}").json()["distributions"][0]["id"]
    return pid, did


def test_mail_not_configured(client, demo):
    client.login("leitung@demo.local", demo["password"])
    _, did = _ids(client)
    d = client.get(f"/api/distributions/{did}/legend/mail").json()
    assert d["enabled"] is False
    r = client.post(f"/api/distributions/{did}/legend/mail", json={"to": ["kunde@example.org"], "subject": "x"})
    assert r.status_code == 503 and "nicht eingerichtet" in r.json()["detail"]


def test_legend_mail(client, demo, outbox):
    client.login("leitung@demo.local", demo["password"])
    _, did = _ids(client)
    d = client.get(f"/api/distributions/{did}/legend/mail").json()
    assert d["enabled"] and d["subject"].startswith("Legende ") and "Mit freundlichen Grüßen" in d["message"]
    assert d["to"] == ["verwaltung@muster-immobilien.local"] and "Guten Tag Frau Beispiel," in d["message"]
    r = client.post(f"/api/distributions/{did}/legend/mail",
                    json={"to": ["Kunde@Example.org"], "cc": ["kollege@example.org"], "subject": d["subject"],
                          "message": d["message"], "copy_to_me": True})
    assert r.status_code == 200, r.text
    msg = outbox[0]
    assert msg["To"] == "kunde@example.org"
    assert "kollege@example.org" in msg["Cc"] and "leitung@demo.local" in msg["Cc"]
    assert msg["Reply-To"] == "leitung@demo.local" and "Demo Elektro GmbH" in msg["From"]
    att = list(msg.iter_attachments())
    assert len(att) == 1 and att[0].get_filename().startswith("Legende") and att[0].get_payload(decode=True)[:4] == b"%PDF"


def test_protocol_mail_with_legend(client, demo, outbox):
    client.login("leitung@demo.local", demo["password"])
    _, did = _ids(client)
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    d = client.get(f"/api/inspections/{insp['id']}/protocol/mail").json()
    assert insp["number"] in d["subject"] and d["legend_attachment"].startswith("Legende")
    r = client.post(f"/api/inspections/{insp['id']}/protocol/mail",
                    json={"to": ["kunde@example.org"], "subject": d["subject"], "message": "Hallo",
                          "attach_legend": True})
    assert r.status_code == 200, r.text
    names = [a.get_filename() for a in outbox[0].iter_attachments()]
    assert len(names) == 2 and names[0].startswith("Pruefprotokoll") and names[1].startswith("Legende")


def test_mail_validation_and_permissions(client, demo, outbox):
    client.login("leitung@demo.local", demo["password"])
    _, did = _ids(client)
    url = f"/api/distributions/{did}/legend/mail"
    assert client.post(url, json={"to": [], "subject": "x"}).status_code == 422
    assert client.post(url, json={"to": ["keine-adresse"], "subject": "x"}).status_code == 422
    assert client.post(url, json={"to": [f"a{i}@example.org" for i in range(11)], "subject": "x"}).status_code == 422
    client2 = type(client)()
    client2.login("admin@fremd.local", demo["password"])
    assert client2.post(url, json={"to": ["x@example.org"], "subject": "x"}).status_code in (403, 404)
    assert outbox == []


def test_mail_smtp_error(client, demo, monkeypatch):
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.test")

    def boom(msg):
        raise OSError("connection refused")
    monkeypatch.setattr(mail, "_deliver", boom)
    client.login("leitung@demo.local", demo["password"])
    _, did = _ids(client)
    r = client.post(f"/api/distributions/{did}/legend/mail", json={"to": ["x@example.org"], "subject": "x"})
    assert r.status_code == 502 and "nicht gesendet" in r.json()["detail"]
