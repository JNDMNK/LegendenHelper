"""Beschriftungsstreifen, Legenden-Vorlagen, Phase/TE je Stromkreis, Messwert-Verlauf, Kalender-Abo."""
from app.api.calendar import build_ics
from app.services import pdf
from tests.test_extras import _pages, _text
from tests.test_protocol import _circuits, _png, _setup


def test_strips_and_fields(client, demo):
    did = _setup(client, demo)
    fi, f1, f2 = _circuits(client, did)
    # Phase und Breite (TE) speichern und prüfen
    r = client.patch(f"/api/circuits/{f2}", json={"phase": "L1-L3", "modules": "3"})
    assert r.status_code == 200 and r.json()["phase"] == "L1-L3" and r.json()["modules"] == "3"
    assert client.patch(f"/api/circuits/{f1}", json={"phase": "L4"}).status_code == 422
    assert client.patch(f"/api/circuits/{f1}", json={"modules": "99"}).status_code == 422
    client.patch(f"/api/circuits/{f1}", json={"phase": "L2", "modules": ""})
    legend = client.get(f"/api/distributions/{did}/legend").json()
    assert "L1-L3" in legend["options"]["phases"]

    r = client.get(f"/api/distributions/{did}/strips.pdf?pitch=17.5&height=15")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    txt = _text(r.content)
    assert "Beschriftungsstreifen" in txt and "-F1" in txt and "B16" in txt and "40A 30mA A" in txt
    # FI 3+N = 4 TE, F1 1 TE, F2 3 TE → 8 TE
    assert "8 TE" in txt
    assert client.get(f"/api/distributions/{did}/strips.pdf?pitch=20").status_code == 400


def test_strip_wraps_long_rail():
    cells = [pdf.StripCell(modules=1, bmk=f"-F{i}", text="Steckdosen Küche links", rating="B16") for i in range(40)]
    out = pdf.render_strips("Test", [pdf.StripRail(name="Reihe 1", cells=cells)], pitch=18, height=12)
    txt = _text(out)
    assert "Teil 3" in txt and _pages(out) == 1
    assert pdf.default_modules("RCD", "3+N") == 4 and pdf.parse_modules("1,5") == 1.5 and pdf.parse_modules("x") is None


def test_templates_and_copy(client, demo):
    did = _setup(client, demo, "leitung@demo.local")
    _circuits(client, did)
    pid = client.get(f"/api/distributions/{did}").json()["project_id"]
    r = client.post(f"/api/distributions/{did}/legend-templates", json={"name": "Wohnung klein"})
    assert r.status_code == 201 and r.json()["circuit_count"] == 3
    tid = r.json()["id"]
    assert [t["name"] for t in client.get("/api/legend-templates").json()] == ["Wohnung klein"]

    other = client.post(f"/api/projects/{pid}/distributions", json={"name": "UV Neu"}).json()["id"]
    r = client.post(f"/api/distributions/{other}/legend/apply", json={"template_id": tid})
    assert r.status_code == 200 and r.json() == {"rails": 1, "circuits": 3}
    rows = client.get(f"/api/distributions/{other}/legend").json()["circuits"]
    assert [c["bmk"] for c in rows] == ["-FI1", "-F1", "-F2"] and rows[0]["rcd_type"] == "A"
    # aus anderer Verteilung kopieren: wird angehängt
    r = client.post(f"/api/distributions/{other}/legend/apply", json={"source_distribution_id": did})
    assert r.json()["circuits"] == 3
    legend = client.get(f"/api/distributions/{other}/legend").json()
    assert len(legend["circuits"]) == 6 and len(legend["rails"]) == 2
    assert client.post(f"/api/distributions/{other}/legend/apply", json={}).status_code == 400
    assert client.post(f"/api/distributions/{other}/legend/apply",
                       json={"source_distribution_id": other}).status_code == 400

    # Leser darf nicht anwenden; Monteur darf fremde Vorlage nicht löschen
    client.login("leser@demo.local", demo["password"])
    assert client.post(f"/api/distributions/{other}/legend/apply", json={"template_id": tid}).status_code == 403
    client.login("monteur@demo.local", demo["password"])
    assert client.delete(f"/api/legend-templates/{tid}").status_code == 403
    client.login("leitung@demo.local", demo["password"])
    assert client.delete(f"/api/legend-templates/{tid}").status_code == 204
    assert client.get("/api/legend-templates").json() == []


def test_previous_values(client, demo):
    did = _setup(client, demo)
    _fi, f1, _f2 = _circuits(client, did)
    a = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    assert a["previous"] is None
    client.put(f"/api/inspections/{a['id']}/measurements/{f1}", json={"values": {"zs": "0,4", "riso_wo": "200"}})
    client.patch(f"/api/inspections/{a['id']}", json={"header": {"ergebnis": "keine_maengel", "konform": "ja"}})
    client.post(f"/api/inspections/{a['id']}/sign", json={"role": "pruefer", "name": "Max", "image": _png()})
    assert client.post(f"/api/inspections/{a['id']}/close").status_code == 200

    b = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    assert b["previous"]["number"] == a["number"]
    row = next(r for r in b["rows"] if r["circuit"]["id"] == f1)
    assert row["previous"] == {"zs": "0,4", "riso_wo": "200"}
    # das erste Protokoll hat selbst keinen Vorgänger
    assert client.get(f"/api/inspections/{a['id']}").json()["previous"] is None


def test_calendar_feed(client, demo):
    did = _setup(client, demo, "leitung@demo.local")
    assert client.get("/api/account/calendar").json() == {"active": False}
    url = client.post("/api/account/calendar").json()["url"]
    path = url[url.index("/api/calendar/"):]
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    client.patch(f"/api/inspections/{insp['id']}", json={"header": {"ergebnis": "keine_maengel", "konform": "ja",
                                                                    "naechster_termin": "2030-03"}})
    client.post(f"/api/inspections/{insp['id']}/sign", json={"role": "pruefer", "name": "Max", "image": _png()})
    assert client.post(f"/api/inspections/{insp['id']}/close").status_code == 200

    client.post("/api/auth/logout")
    client.c.cookies.clear()
    r = client.get(path)  # ohne Anmeldung
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    body = r.text
    assert "BEGIN:VEVENT" in body and "DTSTART;VALUE=DATE:20300301" in body and "Prüfung fällig" in body
    assert client.get("/api/calendar/falsch.ics").status_code == 404

    # neuer Link macht den alten ungültig; abschalten
    client.refresh_csrf()
    client.login("leitung@demo.local", demo["password"])
    client.post("/api/account/calendar")
    assert client.get(path).status_code == 404
    assert client.delete("/api/account/calendar").json() == {"active": False}


def test_ics_folding_and_escaping():
    from datetime import UTC, datetime

    items = [{"distribution_id": "x", "due": "2031-07", "project": "Projekt; mit, Sonderzeichen " * 4,
              "distribution": "UV 1", "last_number": "2026-0001"}]
    ics = build_ics(items, "https://example.org", datetime(2026, 1, 1, tzinfo=UTC))
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert "Projekt\\; mit\\, Sonderzeichen" in ics.replace("\r\n ", "")
