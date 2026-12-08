"""Export/Import von Projekten und Firmen (ZIP)."""
import io
import json
import zipfile

from sqlalchemy import func, select

from tests import strieplan_factory as f


def _setup(client, demo):
    """Demo-Projekt mit Stromkreisen, Messwerten und einer Importdatei."""
    client.login("leitung@demo.local", demo["password"])
    pid = client.get("/api/projects").json()[0]["id"]
    did = client.get(f"/api/projects/{pid}").json()["distributions"][0]["id"]
    for i in range(3):
        r = client.post(f"/api/distributions/{did}/circuits",
                        json={"bmk": f"-F{i + 1}", "description": f"Kreis {i + 1}", "characteristic": "B",
                              "rated_current": "16"})
        assert r.status_code == 201
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    cid = insp["rows"][0]["circuit"]["id"]
    assert client.put(f"/api/inspections/{insp['id']}/measurements/{cid}",
                      json={"values": {"zs": "0,46"}}).status_code == 200
    up = client.post(f"/api/projects/{pid}/imports",
                     files={"file": ("Projekt.e-design", f.sample_project(), "application/octet-stream")})
    assert up.status_code == 201, up.text
    return pid, did, insp


def _zip(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    return r.content


def test_project_roundtrip(client, demo):
    pid, did, insp = _setup(client, demo)
    data = _zip(client, f"/api/projects/{pid}/export")
    z = zipfile.ZipFile(io.BytesIO(data))
    man = json.loads(z.read("manifest.json"))
    body = json.loads(z.read("data.json"))
    assert man["kind"] == "project" and man["counts"]["projects"] == 1
    assert "password_hash" not in z.read("data.json").decode()
    assert any(n.startswith("files/imports/") for n in z.namelist())
    assert len(body["circuits"]) >= 3 and len(body["measurements"]) == 1

    r = client.post("/api/projects/import", files={"file": ("export.zip", data, "application/zip")})
    assert r.status_code == 201, r.text
    rep = r.json()
    new_pid = rep["project_ids"][0]
    assert new_pid != pid and rep["files"] >= 1 and rep["counts"]["circuits"] == len(body["circuits"])
    assert "leitung@demo.local" in rep["users_matched"]
    # Projekt sichtbar, gleiche Stromkreise, Messwert hängt am neuen Stromkreis
    proj = client.get(f"/api/projects/{new_pid}").json()
    new_did = proj["distributions"][0]["id"]
    assert new_did != did
    lst = client.get(f"/api/distributions/{new_did}/inspections").json()["items"]
    full = client.get(f"/api/inspections/{lst[0]['id']}").json()
    assert lst[0]["id"] != insp["id"]
    measured = [r for r in full["rows"] if r["values"].get("zs") == "0,46"]
    assert measured and measured[0]["circuit"]["id"] not in {r["circuit"]["id"] for r in insp["rows"]}
    imports = client.get(f"/api/projects/{new_pid}/imports").json()
    assert len(imports) == 1
    # Original im Archiv entspricht der Datei im neuen Projekt (erneut exportieren)
    again = zipfile.ZipFile(io.BytesIO(_zip(client, f"/api/projects/{new_pid}/export")))
    orig = sorted(z.read(n) for n in z.namelist() if n.startswith("files/imports/") and n.endswith(".e-design"))
    copy = sorted(again.read(n) for n in again.namelist() if n.startswith("files/imports/") and n.endswith(".e-design"))
    assert orig == copy and orig


def test_project_export_import_permissions(client, demo):
    pid, _did, _insp = _setup(client, demo)
    data = _zip(client, f"/api/projects/{pid}/export")
    client.login("monteur@demo.local", demo["password"])
    assert client.get(f"/api/projects/{pid}/export").status_code in (403, 404)
    assert client.post("/api/projects/import", files={"file": ("e.zip", data, "application/zip")}).status_code == 403
    client.login("admin@fremd.local", demo["password"])
    assert client.get(f"/api/projects/{pid}/export").status_code == 404
    # Fremdfirma darf das Archiv als eigenes Projekt einspielen; Nutzer der Demo-Firma werden nicht übernommen
    r = client.post("/api/projects/import", files={"file": ("e.zip", data, "application/zip")})
    assert r.status_code == 201, r.text
    assert r.json()["users_matched"] == [] and "leitung@demo.local" in r.json()["users_skipped"]
    names = [p["name"] for p in client.get("/api/projects").json()]
    assert "Neubau Bürogebäude Musterstraße" in names


def test_invalid_archives(client, demo):
    client.login("leitung@demo.local", demo["password"])

    def post(data):
        return client.post("/api/projects/import", files={"file": ("x.zip", data, "application/zip")})

    assert post(b"%PDF-1.4").status_code == 415
    assert post(b"PK\x03\x04kaputt").status_code == 400
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hallo.txt", "x")
    assert "kein LegendenHelper-Export" in post(buf.getvalue()).json()["detail"]
    # manipulierter Dateiname einer Importdatei (Pfad-Traversal) wird abgelehnt, nichts wird angelegt
    pid, *_ = _setup(client, demo)
    z = zipfile.ZipFile(io.BytesIO(_zip(client, f"/api/projects/{pid}/export")))
    body = json.loads(z.read("data.json"))
    body["import_files"][0]["stored_name"] = "../../etc/passwd"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr("manifest.json", z.read("manifest.json"))
        out.writestr("data.json", json.dumps(body))
    before = len(client.get("/api/projects").json())
    r = post(buf.getvalue())
    assert r.status_code == 400 and "Dateiname" in r.json()["detail"]
    assert len(client.get("/api/projects").json()) == before
    # neuere Formatversion
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr("manifest.json", json.dumps({"format": "legendenhelper-export", "format_version": 99}))
        out.writestr("data.json", "{}")
    assert "neueren Programmversion" in post(buf.getvalue()).json()["detail"]


def test_company_export_and_import(client, demo):
    from app.db import system_session
    from app.models import Circuit, Company, User

    _setup(client, demo)
    client.login("admin@demo.local", demo["password"])
    cid = client.get("/api/auth/me").json()["company_id"]
    with system_session() as db:
        c = db.get(Company, cid)
        c.settings = {**(c.settings or {}), "ai_key_enc": "geheim", "ai_enabled": True}
    data = _zip(client, f"/api/companies/{cid}/export")
    raw = zipfile.ZipFile(io.BytesIO(data)).read("data.json").decode()
    assert "geheim" not in raw and "password_hash" not in raw and "totp" not in raw
    body = json.loads(raw)
    assert {u["email"] for u in body["users"]} >= {"admin@demo.local", "monteur@demo.local"}
    # Nur Superadmin darf Firmen einspielen; Admins nur die eigene Firma exportieren
    assert client.post("/api/companies/import", files={"file": ("f.zip", data, "application/zip")}).status_code == 403
    client.login("admin@fremd.local", demo["password"])
    assert client.get(f"/api/companies/{cid}/export").status_code == 403
    client.login("monteur@demo.local", demo["password"])
    assert client.get(f"/api/companies/{cid}/export").status_code == 403

    client.login("super@instanz.local", demo["password"])
    r = client.post("/api/companies/import", files={"file": ("f.zip", data, "application/zip")},
                    data={"name": "Demo Kopie GmbH"})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["company_id"] != cid
    # E-Mail-Adressen sind instanzweit eindeutig: bestehende Nutzer werden nicht dupliziert
    assert "admin@demo.local" in rep["users_skipped"] and not rep["users_created"]
    with system_session() as db:
        new = db.get(Company, rep["company_id"])
        assert new.name == "Demo Kopie GmbH"
        assert "ai_key_enc" not in new.settings and not new.settings.get("ai_enabled")
        n_old = db.scalar(select(func.count()).select_from(Circuit).where(Circuit.company_id == cid))
        n_new = db.scalar(select(func.count()).select_from(Circuit).where(Circuit.company_id == new.id))
        assert n_old == n_new > 0
        # Nutzer, deren E-Mail frei ist, werden angelegt (ohne bekanntes Passwort)
        db.query(User).filter(User.email == "leser@demo.local").delete()
    r = client.post("/api/companies/import", files={"file": ("f.zip", data, "application/zip")})
    assert r.status_code == 201
    assert r.json()["users_created"] == ["leser@demo.local"]
