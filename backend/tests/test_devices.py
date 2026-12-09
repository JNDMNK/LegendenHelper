"""Messgeräte der Firma und ihre Auswahl im Prüfprotokoll."""
import io
import json
import zipfile


def _cid(client):
    return client.get("/api/auth/me").json()["company_id"]


def test_device_crud_and_permissions(client, demo):
    client.login("leitung@demo.local", demo["password"])
    cid = _cid(client)
    base = f"/api/companies/{cid}/devices"
    lst = client.get(base).json()
    assert lst["can_edit"] is True and len(lst["items"]) == 2  # Demo-Geräte
    r = client.post(base, json={"manufacturer": " Prüfwerk ", "model": "PT 9", "serial_number": "SN-1",
                                "calibrated_until": "2020-01-31"})
    assert r.status_code == 201, r.text
    dev = r.json()
    assert dev["manufacturer"] == "Prüfwerk" and dev["calibration_due"] is True
    r = client.patch(f"{base}/{dev['id']}", json={"calibrated_until": "2999-12-31", "active": False})
    assert r.status_code == 200 and r.json()["calibration_due"] is False and r.json()["active"] is False
    r = client.patch(f"{base}/{dev['id']}", json={"calibrated_until": None})
    assert r.json()["calibrated_until"] is None
    assert client.post(base, json={"manufacturer": "", "model": "x"}).status_code == 422

    # Monteur: lesen ja (Auswahl im Protokoll), ändern nein
    client.login("monteur@demo.local", demo["password"])
    lst = client.get(base).json()
    assert lst["can_edit"] is False and len(lst["items"]) == 3
    assert client.post(base, json={"manufacturer": "a", "model": "b"}).status_code == 403
    assert client.delete(f"{base}/{dev['id']}").status_code == 403

    # andere Firma sieht nichts und darf nichts
    client.login("admin@fremd.local", demo["password"])
    assert client.get(base).status_code == 404
    own = f"/api/companies/{_cid(client)}/devices"
    assert client.get(own).json()["items"] == []
    assert client.patch(f"{own}/{dev['id']}", json={"model": "x"}).status_code == 404

    # Superadmin verwaltet beliebige Firmen
    client.login("super@instanz.local", demo["password"])
    assert len(client.get(base).json()["items"]) == 3
    assert client.delete(f"{base}/{dev['id']}").status_code == 204
    assert len(client.get(base).json()["items"]) == 2


def test_device_in_protocol_and_company_export(client, demo):
    client.login("leitung@demo.local", demo["password"])
    cid = _cid(client)
    dev = client.get(f"/api/companies/{cid}/devices").json()["items"][0]
    pid = client.get("/api/projects").json()[0]["id"]
    did = client.get(f"/api/projects/{pid}").json()["distributions"][0]["id"]
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    assert insp["distribution"]["company_id"] == cid
    r = client.patch(f"/api/inspections/{insp['id']}", json={"header": {
        "geraet1_id": dev["id"], "geraet1_fabrikat": dev["manufacturer"], "geraet1_typ": dev["model"]}})
    assert r.status_code == 200, r.text
    assert r.json()["header"]["geraet1_id"] == dev["id"]
    pdf = client.get(f"/api/inspections/{insp['id']}/protocol.pdf")
    assert pdf.status_code == 200

    # Firmenexport enthält die Geräte, Projektexport nicht; Verweis im Protokoll wird beim Firmenimport umgeschrieben
    client.login("admin@demo.local", demo["password"])
    data = client.get(f"/api/companies/{cid}/export").content
    body = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("data.json"))
    assert len(body["measuring_devices"]) == 2
    pbody = json.loads(zipfile.ZipFile(io.BytesIO(client.get(f"/api/projects/{pid}/export").content))
                       .read("data.json"))
    assert pbody["measuring_devices"] == []

    client.login("super@instanz.local", demo["password"])
    rep = client.post("/api/companies/import", files={"file": ("f.zip", data, "application/zip")},
                      data={"name": "Kopie GmbH"}).json()
    assert rep["counts"]["measuring_devices"] == 2
    new_devs = client.get(f"/api/companies/{rep['company_id']}/devices").json()["items"]
    new_ids = {d["id"] for d in new_devs}
    assert dev["id"] not in new_ids
    new_pid = rep["project_ids"][0]
    new_did = client.get(f"/api/projects/{new_pid}").json()["distributions"][0]["id"]
    items = client.get(f"/api/distributions/{new_did}/inspections").json()["items"]
    header = client.get(f"/api/inspections/{items[0]['id']}").json()["header"]
    assert header["geraet1_id"] in new_ids and header["geraet1_fabrikat"] == dev["manufacturer"]
