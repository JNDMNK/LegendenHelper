"""Kundendatenbank: Kunden anlegen, in Projekten verwenden, Änderungen übernehmen, Export/Import."""
import io
import json
import zipfile


def _cid(client):
    return client.get("/api/auth/me").json()["company_id"]


def test_customer_crud_and_project_link(client, demo):
    client.login("leitung@demo.local", demo["password"])
    cid = _cid(client)
    base = f"/api/companies/{cid}/customers"
    lst = client.get(base).json()
    assert lst["can_edit"] and [c["name"] for c in lst["items"]] == ["Muster Immobilien GmbH"]
    assert lst["items"][0]["project_count"] == 1  # Demo-Projekt ist verknüpft
    r = client.post(base, json={"name": " Stadtwerke Beispiel ", "customer_number": "K-2002", "street": "Ring 3",
                                "zip_code": "54321", "city": "Beispielstadt", "contact": "Herr Muster"})
    assert r.status_code == 201, r.text
    cust = r.json()
    assert cust["name"] == "Stadtwerke Beispiel"
    assert [c["name"] for c in client.get(base, params={"q": "stadtwerke"}).json()["items"]] == ["Stadtwerke Beispiel"]

    # Projekt mit Kunde anlegen: Daten kommen als Kopie mit
    p = client.post("/api/projects", json={"name": "Schule Nord", "customer_id": cust["id"], "customer": cust["name"],
                                           "customer_number": "K-2002", "customer_street": "Ring 3",
                                           "customer_zip": "54321", "customer_city": "Beispielstadt"}).json()
    assert p["customer_id"] == cust["id"] and p["customer_number"] == "K-2002"
    # Änderung am Kunden in verknüpfte Projekte übernehmen
    r = client.patch(f"{base}/{cust['id']}", json={"street": "Ring 5", "apply_to_projects": True})
    assert r.status_code == 200 and r.json()["projects_updated"] == 1
    assert client.get(f"/api/projects/{p['id']}").json()["customer_street"] == "Ring 5"
    # ohne Übernahme bleibt das Projekt unverändert
    client.patch(f"{base}/{cust['id']}", json={"city": "Neustadt"})
    assert client.get(f"/api/projects/{p['id']}").json()["customer_city"] == "Beispielstadt"
    # Kunden-Nr. erscheint in den Kopfdaten eines neuen Protokolls
    did = client.post(f"/api/projects/{p['id']}/distributions", json={"name": "UV-1"}).json()["id"]
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    assert insp["header"]["kunden_nr"] == "K-2002" and insp["defaults"]["kunden_nr"] == "K-2002"

    # neuer Kunde direkt beim Projekt anlegen
    p2 = client.post("/api/projects", json={"name": "Halle", "customer": "Neukunde KG", "customer_city": "Ort",
                                            "save_customer": True}).json()
    assert p2["customer_id"]
    assert "Neukunde KG" in [c["name"] for c in client.get(base).json()["items"]]
    # Löschen: Projekt behält die Daten, Verweis entfällt
    assert client.delete(f"{base}/{cust['id']}").status_code == 204
    pr = client.get(f"/api/projects/{p['id']}").json()
    assert pr["customer_id"] is None and pr["customer"] == "Stadtwerke Beispiel"


def test_customer_permissions_and_tenancy(client, demo):
    client.login("leitung@demo.local", demo["password"])
    cid = _cid(client)
    base = f"/api/companies/{cid}/customers"
    own_id = client.get(base).json()["items"][0]["id"]
    client.login("monteur@demo.local", demo["password"])
    assert client.get(base).json()["can_edit"] is False
    assert client.post(base, json={"name": "x"}).status_code == 403
    client.login("admin@fremd.local", demo["password"])
    assert client.get(base).status_code == 404
    # fremden Kunden nicht ins eigene Projekt verknüpfen
    r = client.post("/api/projects", json={"name": "P", "customer_id": own_id})
    assert r.status_code == 404
    assert "P" not in [p["name"] for p in client.get("/api/projects").json()]


def test_customers_in_company_export_not_project_export(client, demo):
    client.login("admin@demo.local", demo["password"])
    cid = _cid(client)
    pid = client.get("/api/projects").json()[0]["id"]
    body = json.loads(zipfile.ZipFile(io.BytesIO(client.get(f"/api/companies/{cid}/export").content)).read("data.json"))
    assert len(body["customers"]) == 1
    pdata = client.get(f"/api/projects/{pid}/export").content
    assert json.loads(zipfile.ZipFile(io.BytesIO(pdata)).read("data.json"))["customers"] == []
    # Projektimport: Verweis entfällt, Kundendaten bleiben
    r = client.post("/api/projects/import", files={"file": ("p.zip", pdata, "application/zip")})
    assert r.status_code == 201, r.text
    p = client.get(f"/api/projects/{r.json()['project_ids'][0]}").json()
    assert p["customer_id"] is None and p["customer"] == "Muster Immobilien GmbH"
    # Firmenimport: Kunde neu angelegt, Projekt verweist darauf
    data = client.get(f"/api/companies/{cid}/export").content
    client.login("super@instanz.local", demo["password"])
    rep = client.post("/api/companies/import", files={"file": ("f.zip", data, "application/zip")},
                      data={"name": "Kopie"}).json()
    custs = client.get(f"/api/companies/{rep['company_id']}/customers").json()["items"]
    assert len(custs) == 1 and custs[0]["project_count"] >= 1
