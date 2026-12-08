"""Import aus PDF/Foto: Auswertung, Seitenbilder, Korrektur in der Prüfansicht, KI-Einstellungen, Rechte."""
import json

import pytest

from app.importers import ai as ai_adapter
from app.importers.document import tesseract_available
from app.services import analysis
from tests import plan_pdf_factory as f


def _pid(client):
    return client.get("/api/projects").json()[0]["id"]


def _upload(client, pid, data, name="Musterplan.pdf", method="auto"):
    return client.post(f"/api/projects/{pid}/imports", files={"file": (name, data, "application/octet-stream")},
                       data={"method": method})


@pytest.fixture
def leitung(client, demo):
    client.login("leitung@demo.local", demo["password"])
    return client


@pytest.fixture
def admin(client, demo):
    client.login("admin@demo.local", demo["password"])
    return client


def test_pdf_text_import_review_and_apply(leitung):
    pid = _pid(leitung)
    r = _upload(leitung, pid, f.plan_pdf())
    assert r.status_code == 201, r.text
    imp = r.json()
    assert (imp["status"], imp["kind"], imp["pages"], imp["document"]) == ("ready", "pdf_text", 3, True)
    assert imp["boards"][0]["name"] == "UV Muster" and imp["project"]["number"] == "4711"

    res = leitung.get(f"/api/imports/{imp['id']}/result").json()
    rows = res["boards"][0]["rows"]
    f1 = next(x for x in rows if x["bmk"] == "F1")
    assert f1["raw"]["seite"] == 3 and len(f1["raw"]["bbox"]) == 4 and f1["rcd_ref"] == "FI/1"

    page = leitung.get(f"/api/imports/{imp['id']}/pages/3")
    assert page.status_code == 200 and page.headers["content-type"] == "image/png" and page.content[:4] == b"\x89PNG"
    assert leitung.get(f"/api/imports/{imp['id']}/pages/9").status_code == 404

    # Korrektur: Bezeichnung ändern, Klemme löschen, Zeile ergänzen
    f1["description"] = "Licht Küche (geprüft)"
    rows = [x for x in rows if x["bmk"] != "X0"]
    rows.append({"bmk": "F9", "description": "Reserve", "device_type": "LS", "characteristic": "B",
                 "rated_current": "16", "rail": "FI/1", "rcd_ref": "FI/1", "category": "schutz"})
    r = leitung.put(f"/api/imports/{imp['id']}/boards/UV Muster", json={"rows": rows, "name": "UV Musterhaus"})
    assert r.status_code == 200, r.text
    assert r.json()["edited"] is True and r.json()["boards"][0]["name"] == "UV Musterhaus"
    bad = leitung.put(f"/api/imports/{imp['id']}/boards/UV Muster", json={"rows": [{"category": "quatsch"}]})
    assert bad.status_code == 422

    prev = leitung.post(f"/api/imports/{imp['id']}/preview", json={"board_key": "UV Muster"}).json()
    assert "F9" in {x["source_key"] for x in prev["rows"]}
    r = leitung.post(f"/api/imports/{imp['id']}/apply", json={"boards": [{"board_key": "UV Muster"}]})
    assert r.status_code == 200, r.text
    did = r.json()["results"][0]["distribution_id"]
    assert r.json()["results"][0]["distribution_name"] == "UV Musterhaus"
    legend = leitung.get(f"/api/distributions/{did}/legend").json()
    by = {c["bmk"]: c for c in legend["circuits"]}
    assert by["F1"]["description"] == "Licht Küche (geprüft)" and by["F1"]["rcd_ref"] == "FI/1"
    assert by["F4"]["device_type"] == "RCBO" and "X0" not in by
    assert [x["name"] for x in legend["rails"]] == ["Einspeisung", "FI/1"]

    # erneute Auswertung verwirft die Korrekturen
    r = leitung.post(f"/api/imports/{imp['id']}/analyze", json={"method": "text"})
    assert r.status_code == 200 and r.json()["edited"] is False and r.json()["status"] == "ready"
    # zweiter Upload derselben Datei: Dublette, UV wird zugeordnet
    again = _upload(leitung, pid, f.plan_pdf()).json()
    assert again["duplicate"] is True and again["boards"][0]["distribution_id"] == did


def test_rejects_broken_and_unsupported(leitung):
    pid = _pid(leitung)
    assert _upload(leitung, pid, b"%PDF-1.4 kaputt").status_code == 422
    assert _upload(leitung, pid, b"GIF89a....", "x.gif").status_code == 415
    assert _upload(leitung, pid, b"\x89PNG\r\n\x1a\nkaputt", "x.png").status_code == 422
    r = _upload(leitung, pid, f.plan_pdf(), method="ai")
    assert r.status_code == 400 and "KI" in r.json()["detail"]
    # Bild ohne Textebene mit „Textebene“ ausgewertet → Fehlerstatus, Vorschau gesperrt
    r = _upload(leitung, pid, f.image_only_pdf(), "scan.pdf", method="text").json()
    assert r["status"] == "error" and "Textebene" in r["error"]
    assert leitung.post(f"/api/imports/{r['id']}/preview", json={"board_key": "x"}).status_code == 409


def test_processing_state_blocks_preview(leitung, monkeypatch):
    monkeypatch.setattr(analysis, "submit", lambda *a: None)  # Auswertung „läuft noch“
    pid = _pid(leitung)
    imp = _upload(leitung, pid, f.plan_pdf()).json()
    assert imp["status"] == "processing" and imp["progress"]
    assert leitung.get(f"/api/imports/{imp['id']}/result").status_code == 409
    assert leitung.post(f"/api/imports/{imp['id']}/analyze", json={"method": "auto"}).status_code == 409
    analysis.recover_stale()
    assert leitung.get(f"/api/imports/{imp['id']}").json()["status"] == "error"


@pytest.mark.skipif(not tesseract_available(), reason="Tesseract nicht installiert")
def test_scan_falls_back_to_ocr(leitung):
    pid = _pid(leitung)
    imp = _upload(leitung, pid, f.image_only_pdf(), "scan.pdf").json()
    assert imp["status"] == "ready" and imp["kind"] == "ocr", imp
    assert any("Texterkennung" in w for w in imp["boards"][0]["warnings"])
    photo = _upload(leitung, pid, f.scan_png(1), "foto.png").json()
    assert photo["kind"] == "ocr" and photo["pages"] == 1
    assert leitung.get(f"/api/imports/{photo['id']}/pages/1").status_code == 200


AI_ANSWER = {
    "board_name": "UV KI", "project": {"name": "Musterhaus", "number": "", "customer": ""},
    "warnings": ["Seite 2 schwer lesbar"],
    "rows": [
        {"page": 1, "bmk": "FI/1", "rcd_ref": "", "description": "FI-Kreis 1", "device_type": "RCD",
         "category": "schutz", "characteristic": "", "rated_current": "40A", "poles": "3+N", "rcd_residual_ma": "30mA",
         "rcd_type": "A", "cable_cross_section": "", "rail": "FI/1"},
        {"page": 1, "bmk": "F1", "rcd_ref": "FI/1", "description": "Licht", "device_type": "LS", "category": "schutz",
         "characteristic": "B", "rated_current": "16", "poles": "1", "rcd_residual_ma": "", "rcd_type": "",
         "cable_cross_section": "3x1,5", "rail": "FI/1"},
        {"page": 1, "bmk": "F1", "rcd_ref": "FI/1", "description": "Doppelt", "device_type": "Quatsch",
         "category": "erfunden", "characteristic": "", "rated_current": "", "poles": "9", "rcd_residual_ma": "",
         "rcd_type": "", "cable_cross_section": "", "rail": ""},
    ],
}


def test_ai_settings_and_import(admin, monkeypatch):
    cid = admin.get("/api/auth/me").json()["company_id"]
    st = admin.get(f"/api/companies/{cid}/import-settings").json()
    assert st["ai_enabled"] is False and st["ai_key_set"] is False and st["default_cable_type"] == "NYM-J"
    assert admin.put(f"/api/companies/{cid}/import-settings", json={"ai_enabled": True}).status_code == 400
    r = admin.put(f"/api/companies/{cid}/import-settings",
                  json={"ai_key": "sk-ant-test-123", "ai_enabled": True, "default_cable_type": "NYY-J"})
    assert r.status_code == 200 and r.json()["ai_key_set"] is True and "sk-ant" not in r.text

    from app.db import system_session
    from app.models import Company
    with system_session() as db:
        enc = db.get(Company, cid).settings["ai_key_enc"]
    assert "sk-ant" not in enc

    seen = {}

    def fake_call(api_key, model, content):
        seen.update(key=api_key, model=model, type=content["type"])
        return json.dumps(AI_ANSWER)

    monkeypatch.setattr(ai_adapter, "_call", fake_call)
    opts = admin.get("/api/import/options").json()
    assert next(m for m in opts["methods"] if m["key"] == "ai")["available"] is True
    pid = _pid(admin)
    imp = _upload(admin, pid, f.plan_pdf(), method="ai").json()
    assert imp["status"] == "ready" and imp["kind"] == "ai", imp
    assert seen == {"key": "sk-ant-test-123", "model": "claude-opus-5-5", "type": "document"}
    rows = admin.get(f"/api/imports/{imp['id']}/result").json()["boards"][0]["rows"]
    assert [x["source_key"] for x in rows] == ["FI/1", "F1", "F1#2"]
    assert rows[0]["rated_current"] == "40" and rows[0]["rcd_residual_ma"] == "30"
    assert (rows[2]["device_type"], rows[2]["category"], rows[2]["poles"], rows[2]["rail"]) == (
        "Sonstiges", "sonstiges", "", "Einspeisung")
    # Kabeltyp-Vorgabe der Firma greift bei der Übernahme
    did = admin.post(f"/api/imports/{imp['id']}/apply", json={"boards": [{"board_key": "UV KI"}]}).json()[
        "results"][0]["distribution_id"]
    circuits = admin.get(f"/api/distributions/{did}/legend").json()["circuits"]
    assert next(c for c in circuits if c["bmk"] == "F1")["cable_type"] == "NYY-J"

    # abschalten: Schlüssel löschen schaltet KI aus
    r = admin.put(f"/api/companies/{cid}/import-settings", json={"ai_key": ""}).json()
    assert r["ai_key_set"] is False and r["ai_enabled"] is False
    assert _upload(admin, pid, f.image_only_pdf(), "neu.pdf", method="ai").status_code == 400


def test_permissions_and_tenancy(client, demo):
    client.login("leitung@demo.local", demo["password"])
    pid = _pid(client)
    imp = _upload(client, pid, f.plan_pdf()).json()
    cid = client.get("/api/auth/me").json()["company_id"]
    assert client.get(f"/api/companies/{cid}/import-settings").status_code == 403  # nur Firmen-Admin

    reader = type(client)()
    reader.login("leser@demo.local", demo["password"])
    assert reader.get(f"/api/imports/{imp['id']}/pages/2").status_code == 200
    assert reader.put(f"/api/imports/{imp['id']}/boards/UV Muster", json={"rows": []}).status_code == 403
    assert reader.post(f"/api/imports/{imp['id']}/analyze", json={"method": "auto"}).status_code == 403

    foreign = type(client)()
    foreign.login("admin@fremd.local", demo["password"])
    assert foreign.get(f"/api/imports/{imp['id']}/pages/2").status_code == 404
    assert foreign.get(f"/api/imports/{imp['id']}/result").status_code == 404
    assert foreign.get(f"/api/companies/{cid}/import-settings").status_code == 404
