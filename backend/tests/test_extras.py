"""Fotos, Mängelliste, Prüffristen (Monat/Jahr), Startseite, QR-Aufkleber und Sammel-Export."""
import io
import zipfile
from datetime import date

import pytest

from app.config import get_settings
from app.services import mail
from app.services.due import add_months, normalize_month, send_due_reminders
from tests.test_protocol import _circuits, _png, _setup


def _jpeg(w=1200, h=800) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 50, 50)).save(buf, format="JPEG")
    return buf.getvalue()


def _pages(pdf: bytes) -> int:
    import pypdfium2 as pdfium

    return len(pdfium.PdfDocument(pdf))


def _text(pdf: bytes) -> str:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf)
    return "\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.test")
    monkeypatch.setattr(mail, "_deliver", lambda msg: sent.append(msg))
    return sent


def test_normalize_month():
    assert normalize_month("2030-03") == "2030-03"
    assert normalize_month("2030-03-15") == "2030-03"
    assert normalize_month("3/2030") == "2030-03"
    assert normalize_month("03.2030") == "2030-03"
    assert normalize_month("") == ""
    for bad in ("13/2030", "März", "2030"):
        with pytest.raises(ValueError):
            normalize_month(bad)
    assert add_months(date(2026, 11, 20), 3) == "2027-02"


def test_photos(client, demo):
    did = _setup(client, demo)
    _fi, f1, _f2 = _circuits(client, did)
    r = client.post(f"/api/distributions/{did}/photos", files={"file": ("bild.jpg", _jpeg(), "image/jpeg")},
                    data={"caption": "Ansicht innen", "circuit_id": f1})
    assert r.status_code == 201, r.text
    ph = r.json()
    assert ph["circuit_label"] == "-F1 Licht" and ph["in_report"] is True and ph["width"] == 1200
    full = client.get(ph["url"])
    thumb = client.get(ph["thumb_url"])
    assert full.headers["content-type"] == "image/jpeg" and len(thumb.content) < len(full.content)
    # kein Bild → abgelehnt
    r = client.post(f"/api/distributions/{did}/photos", files={"file": ("x.txt", b"hallo", "text/plain")})
    assert r.status_code == 415
    assert client.get(f"/api/distributions/{did}").json()["photos"] == 1

    # Fotos als Anlage im Protokoll-PDF, abwählbar
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    with_photo = client.get(f"/api/inspections/{insp['id']}/protocol.pdf").content
    assert "Fotodokumentation" in _text(with_photo) and "Ansicht innen" in _text(with_photo)
    client.patch(f"/api/photos/{ph['id']}", json={"in_report": False, "caption": "Typenschild"})
    without = client.get(f"/api/inspections/{insp['id']}/protocol.pdf").content
    assert _pages(without) == _pages(with_photo) - 1

    # Leser darf ansehen, aber nicht hochladen/löschen
    client.login("leser@demo.local", demo["password"])
    assert client.get(f"/api/distributions/{did}/photos").json()["items"][0]["caption"] == "Typenschild"
    assert client.delete(f"/api/photos/{ph['id']}").status_code == 403
    client.login("monteur@demo.local", demo["password"])
    assert client.delete(f"/api/photos/{ph['id']}").status_code == 204
    assert client.get(ph["url"]).status_code == 404
    # fremde Firma sieht nichts
    client.login("admin@fremd.local", demo["password"])
    assert client.get(f"/api/distributions/{did}/photos").status_code == 404


def test_defects_and_next_due(client, demo):
    did = _setup(client, demo)
    _fi, f1, f2 = _circuits(client, did)
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    iid = insp["id"]
    # Vorbelegung: heute + 48 Monate, nur Monat/Jahr
    assert insp["header"]["naechster_termin"] == add_months(date.today(), 48)
    r = client.patch(f"/api/inspections/{iid}", json={"header": {"naechster_termin": "04/2030"}})
    assert r.json()["header"]["naechster_termin"] == "2030-04"
    assert client.patch(f"/api/inspections/{iid}", json={"header": {"naechster_termin": "bald"}}).status_code == 422

    client.put(f"/api/inspections/{iid}/measurements/{f2}", json={"values": {"zs": "1,8"}})  # C16: ≤ 1,44 Ω
    client.patch(f"/api/inspections/{iid}", json={"header": {"checks": {"besichtigen": {"kabel": "nio"}}}})
    items = client.get(f"/api/distributions/{did}/defects").json()["items"]
    kinds = sorted(x["kind"] for x in items)
    assert kinds == ["besichtigung", "grenzwert"]
    gw = next(x for x in items if x["kind"] == "grenzwert")
    assert gw["location"] == "-F2 Herd" and "Zs" in gw["text"] and "1,8" in gw["text"]
    assert gw["inspection_number"] == insp["number"]

    # Messwert korrigiert → offener Mangel verschwindet; behobener bleibt
    besicht = next(x for x in items if x["kind"] == "besichtigung")
    r = client.patch(f"/api/defects/{besicht['id']}", json={"status": "behoben", "note": "Leitung getauscht"})
    assert r.json()["status"] == "behoben" and r.json()["fixed_by"] == "monteur@demo.local"
    client.put(f"/api/inspections/{iid}/measurements/{f2}", json={"values": {"zs": "0,9"}})
    client.patch(f"/api/inspections/{iid}", json={"header": {"checks": {"besichtigen": {"kabel": "io"}}}})
    items = client.get(f"/api/distributions/{did}/defects").json()["items"]
    assert [(x["kind"], x["status"]) for x in items] == [("besichtigung", "behoben")]
    # automatische Mängel nicht löschbar, Text nicht änderbar
    assert client.delete(f"/api/defects/{items[0]['id']}").status_code == 400
    assert client.patch(f"/api/defects/{items[0]['id']}", json={"text": "x"}).status_code == 400

    # manueller Mangel
    r = client.post(f"/api/distributions/{did}/defects", json={"text": "Abdeckung fehlt", "location": "UV"})
    assert r.status_code == 201 and r.json()["manual"]
    man = r.json()["id"]
    assert client.patch(f"/api/defects/{man}", json={"text": "Abdeckung beschädigt"}).json()["text"] == \
        "Abdeckung beschädigt"

    # PDF
    pdf = client.get(f"/api/distributions/{did}/defects.pdf").content
    txt = _text(pdf)
    assert "Mängelliste" in txt and "Abdeckung beschädigt" in txt and "behoben" in txt
    assert "Leitung getauscht" not in _text(client.get(f"/api/distributions/{did}/defects.pdf?open_only=true").content)

    # Abschluss: nächster Termin erscheint an der Verteilung und als MM/JJJJ im PDF
    client.patch(f"/api/inspections/{iid}", json={"header": {"ergebnis": "keine_maengel", "konform": "ja",
                                                             "naechster_termin": "2027-01"}})
    client.post(f"/api/inspections/{iid}/sign", json={"role": "pruefer", "name": "Max", "image": _png()})
    assert client.post(f"/api/inspections/{iid}/close").status_code == 200
    d = client.get(f"/api/distributions/{did}").json()
    assert d["next_due"] == "2027-01" and d["open_defects"] == 1
    assert "01/2027" in _text(client.get(f"/api/inspections/{iid}/protocol.pdf").content)

    # Startseite
    dash = client.get("/api/dashboard").json()
    assert dash["defects"][0]["open"] == 1 and dash["drafts"] == []
    insp2 = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    dash = client.get("/api/dashboard").json()
    assert dash["drafts"][0]["id"] == insp2["id"]
    # fällig, wenn innerhalb der Vorlaufzeit
    due = [x for x in dash["due"] if x["distribution_id"] == did]
    assert bool(due) == ("2027-01" <= dash["due_until"])

    # Mail mit Mängelliste
    client.login("leitung@demo.local", demo["password"])
    assert client.get(f"/api/distributions/{did}/defects/mail").json()["subject"].startswith("Mängelliste")


def test_due_reminder_mail(client, demo, outbox):
    did = _setup(client, demo, "admin@demo.local")
    me = client.get("/api/auth/me").json()
    cid = me["company_id"]
    r = client.put(f"/api/companies/{cid}/reminders", json={"interval_months": 12, "enabled": True,
                                                           "recipients": ["buero@example.org"], "lead_months": 1})
    assert r.status_code == 200 and r.json()["interval_months"] == 12
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    assert insp["header"]["naechster_termin"] == add_months(date.today(), 12)
    this = add_months(date.today(), 0)
    client.patch(f"/api/inspections/{insp['id']}", json={"header": {
        "ergebnis": "keine_maengel", "konform": "ja", "naechster_termin": this}})
    client.post(f"/api/inspections/{insp['id']}/sign", json={"role": "pruefer", "name": "Max", "image": _png()})
    assert client.post(f"/api/inspections/{insp['id']}/close").status_code == 200

    from app.db import system_session
    with system_session() as db:
        assert send_due_reminders(db) == 1
        assert send_due_reminders(db) == 0  # nur einmal im Monat
    msg = outbox[0]
    assert msg["To"] == "buero@example.org" and "Fällige Prüfungen" in msg["Subject"]
    assert f"/verteilungen/{did}" in msg.get_content()
    # Monteur darf die Einstellung nicht ändern
    client.login("monteur@demo.local", demo["password"])
    assert client.put(f"/api/companies/{cid}/reminders", json={}).status_code == 403


def test_labels_and_documents(client, demo):
    did = _setup(client, demo, "leitung@demo.local")
    pid = client.get("/api/projects").json()[0]["id"]
    _circuits(client, did)
    one = client.get(f"/api/distributions/{did}/label.pdf")
    assert one.status_code == 200 and one.content[:4] == b"%PDF"
    roll = client.get(f"/api/distributions/{did}/label.pdf?fmt=rolle&count=3")
    assert _pages(roll.content) == 3
    assert client.get(f"/api/distributions/{did}/label.pdf?fmt=quatsch").status_code == 400
    n = len(client.get(f"/api/projects/{pid}").json()["distributions"])
    sheet = client.get(f"/api/projects/{pid}/labels.pdf")
    assert _pages(sheet.content) == (n + 23) // 24

    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/projects/{pid}/documents?protocols=all").content))
    names = z.namelist()
    assert sum(1 for x in names if "/Legende" in x) == n
    assert any(insp["number"] in x for x in names)
    # nur abgeschlossene: Entwurf fehlt
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/projects/{pid}/documents").content))
    assert not any(insp["number"] in x for x in z.namelist())
    merged = client.get(f"/api/projects/{pid}/documents?format=pdf&protocols=all")
    assert merged.headers["content-type"] == "application/pdf" and _pages(merged.content) >= n + 1


def test_backup_roundtrip_with_photos_and_defects(client, demo):
    did = _setup(client, demo, "admin@demo.local")
    pid = client.get("/api/projects").json()[0]["id"]
    client.post(f"/api/distributions/{did}/photos", files={"file": ("b.jpg", _jpeg(), "image/jpeg")})
    client.post(f"/api/distributions/{did}/defects", json={"text": "Mangel A"})
    arc = client.get(f"/api/projects/{pid}/export")
    assert arc.status_code == 200, arc.text
    r = client.post("/api/projects/import", files={"file": ("p.zip", arc.content, "application/zip")})
    assert r.status_code in (200, 201), r.text
    new_pid = r.json()["project_ids"][0]
    new_did = client.get(f"/api/projects/{new_pid}").json()["distributions"][0]["id"]
    photos = client.get(f"/api/distributions/{new_did}/photos").json()["items"]
    assert len(photos) == 1 and client.get(photos[0]["url"]).status_code == 200
    assert client.get(f"/api/distributions/{new_did}/defects").json()["items"][0]["text"] == "Mangel A"
