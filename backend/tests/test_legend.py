"""Legenden-Editor: Reihen, Zeilen, Reihenfolge, Rechte, Verlauf, Mandantentrennung."""
import uuid

import pytest


def _dist_id(client):
    pid = client.get("/api/projects").json()[0]["id"]
    return client.get(f"/api/projects/{pid}").json()["distributions"][0]["id"]


@pytest.fixture
def monteur(client, demo):
    client.login("monteur@demo.local", demo["password"])
    return client


def test_create_rows_auto_rail_and_positions(monteur):
    did = _dist_id(monteur)
    r1 = monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F1", "description": "Licht Büro",
                                                                    "characteristic": "B", "rated_current": "16"})
    assert r1.status_code == 201, r1.text
    r2 = monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F2"})
    legend = monteur.get(f"/api/distributions/{did}/legend").json()
    assert [r["name"] for r in legend["rails"]] == ["Reihe 1"]
    assert [c["bmk"] for c in legend["circuits"]] == ["-F1", "-F2"]
    assert all(c["rail_id"] == legend["rails"][0]["id"] for c in legend["circuits"])
    # Einfügen hinter -F1
    r3 = monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F1.1", "after_id": r1.json()["id"]})
    assert r3.status_code == 201
    legend = monteur.get(f"/api/distributions/{did}/legend").json()
    assert [c["bmk"] for c in legend["circuits"]] == ["-F1", "-F1.1", "-F2"]
    assert [c["position"] for c in legend["circuits"]] == [0, 1, 2]
    assert r2.json()["device_type"] == "LS"


def test_update_validation_and_versioning(monteur):
    did = _dist_id(monteur)
    c = monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F1"}).json()
    r = monteur.patch(f"/api/circuits/{c['id']}", json={"description": "Steckdosen", "poles": "1+N", "base_version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2
    assert monteur.patch(f"/api/circuits/{c['id']}", json={"poles": "7"}).status_code == 422
    assert monteur.patch(f"/api/circuits/{c['id']}", json={"device_type": "Toaster"}).status_code == 422
    # veraltete Version -> Konflikt mit aktuellem Stand
    r = monteur.patch(f"/api/circuits/{c['id']}", json={"description": "Alt", "base_version": 1})
    assert r.status_code == 409
    assert r.json()["detail"]["current"]["description"] == "Steckdosen"
    # gleicher Wert -> keine neue Version
    r = monteur.patch(f"/api/circuits/{c['id']}", json={"description": "Steckdosen", "base_version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2


def test_duplicate_and_delete(monteur):
    did = _dist_id(monteur)
    a = monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F1", "description": "Herd",
                                                                   "poles": "3", "rated_current": "16"}).json()
    monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F2"})
    dup = monteur.post(f"/api/circuits/{a['id']}/duplicate")
    assert dup.status_code == 201
    assert dup.json()["id"] != a["id"] and dup.json()["description"] == "Herd" and dup.json()["poles"] == "3"
    legend = monteur.get(f"/api/distributions/{did}/legend").json()
    assert [c["bmk"] for c in legend["circuits"]] == ["-F1", "-F1", "-F2"]
    assert monteur.delete(f"/api/circuits/{a['id']}").status_code == 204
    legend = monteur.get(f"/api/distributions/{did}/legend").json()
    assert [c["position"] for c in legend["circuits"]] == [0, 1]


def test_rails_order_and_move_between_rails(monteur):
    did = _dist_id(monteur)
    a = monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "A"}).json()
    b = monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "B"}).json()
    r2 = monteur.post(f"/api/distributions/{did}/rails", json={}).json()
    assert r2["name"] == "Reihe 2"
    c = monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "C", "rail_id": r2["id"]}).json()
    # B in Reihe 2 vor C verschieben, A bleibt
    r = monteur.put(f"/api/distributions/{did}/circuits/order", json={"items": [
        {"id": a["id"], "rail_id": a["rail_id"]}, {"id": b["id"], "rail_id": r2["id"]}, {"id": c["id"], "rail_id": r2["id"]},
    ]})
    assert r.status_code == 200, r.text
    legend = monteur.get(f"/api/distributions/{did}/legend").json()
    by = {x["bmk"]: x for x in legend["circuits"]}
    assert by["B"]["rail_id"] == r2["id"]
    # unvollständige Liste -> Konflikt
    r = monteur.put(f"/api/distributions/{did}/circuits/order", json={"items": [{"id": a["id"]}]})
    assert r.status_code == 409
    # Reihen umsortieren
    rails = legend["rails"]
    r = monteur.put(f"/api/distributions/{did}/rails/order", json={"ids": [rails[1]["id"], rails[0]["id"]]})
    assert [x["name"] for x in r.json()] == ["Reihe 2", "Reihe 1"]
    # Reihe 2 löschen -> Zeilen wandern in Reihe 1
    assert monteur.patch(f"/api/rails/{r2['id']}", json={"name": "Hutschiene oben"}).json()["name"] == "Hutschiene oben"
    assert monteur.delete(f"/api/rails/{r2['id']}").status_code == 204
    legend = monteur.get(f"/api/distributions/{did}/legend").json()
    assert len(legend["rails"]) == 1
    assert {x["rail_id"] for x in legend["circuits"]} == {legend["rails"][0]["id"]}
    assert [x["bmk"] for x in legend["circuits"]] == ["A", "B", "C"]


def test_client_ids_are_idempotent(monteur):
    did = _dist_id(monteur)
    cid = str(uuid.uuid4())
    r1 = monteur.post(f"/api/distributions/{did}/circuits", json={"id": cid, "bmk": "-F9"})
    r2 = monteur.post(f"/api/distributions/{did}/circuits", json={"id": cid, "bmk": "-F9"})
    assert r1.status_code == 201 and r2.status_code == 201 and r2.json()["id"] == cid
    assert len(monteur.get(f"/api/distributions/{did}/legend").json()["circuits"]) == 1


def test_history_merges_autosave_updates(monteur):
    did = _dist_id(monteur)
    c = monteur.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F1"}).json()
    for text in ("K", "Kü", "Küche"):
        monteur.patch(f"/api/circuits/{c['id']}", json={"description": text})
    hist = monteur.get(f"/api/distributions/{did}/history").json()
    updates = [h for h in hist if h["action"] == "update"]
    assert len(updates) == 1
    assert updates[0]["changes"]["description"] == ["", "Küche"]
    assert updates[0]["user_email"] == "monteur@demo.local"
    assert hist[-1]["action"] == "create"


def test_legend_header(monteur):
    did = _dist_id(monteur)
    r = monteur.patch(f"/api/distributions/{did}/legend-header",
                      json={"legend_installer": "Max Monteur", "legend_date": "2026-12-08", "meter_reading": "1234,5"})
    assert r.status_code == 200 and r.json()["legend_installer"] == "Max Monteur"
    assert monteur.patch(f"/api/distributions/{did}/legend-header", json={"legend_date": "8.12.26"}).status_code == 422
    assert monteur.get(f"/api/distributions/{did}/history").json()[0]["entity_type"] == "legend_header"


def test_reader_can_view_but_not_edit(client, demo):
    client.login("leitung@demo.local", demo["password"])
    did = _dist_id(client)
    cid = client.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F1"}).json()["id"]
    reader = type(client)()
    reader.login("leser@demo.local", demo["password"])
    legend = reader.get(f"/api/distributions/{did}/legend")
    assert legend.status_code == 200 and "legend.edit" not in legend.json()["permissions"]
    assert reader.post(f"/api/distributions/{did}/circuits", json={"bmk": "x"}).status_code == 403
    assert reader.patch(f"/api/circuits/{cid}", json={"bmk": "x"}).status_code == 403
    assert reader.delete(f"/api/circuits/{cid}").status_code == 403
    assert reader.post(f"/api/circuits/{cid}/duplicate").status_code == 403
    assert reader.post(f"/api/distributions/{did}/rails", json={}).status_code == 403
    assert reader.get(f"/api/distributions/{did}/history").status_code == 200


def test_other_tenant_cannot_touch_legend(client, demo):
    client.login("leitung@demo.local", demo["password"])
    did = _dist_id(client)
    cid = client.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F1"}).json()["id"]
    foreign = type(client)()
    foreign.login("admin@fremd.local", demo["password"])
    assert foreign.get(f"/api/distributions/{did}/legend").status_code == 404
    assert foreign.patch(f"/api/circuits/{cid}", json={"bmk": "x"}).status_code == 404
    assert foreign.delete(f"/api/circuits/{cid}").status_code == 404
    # Client-ID einer fremden Zeile wiederverwenden -> Konflikt, kein Zugriff
    own = foreign.get(f"/api/distributions/{demo['other_distribution_id']}/legend")
    assert own.status_code == 200
    r = foreign.post(f"/api/distributions/{demo['other_distribution_id']}/circuits", json={"id": cid, "bmk": "x"})
    assert r.status_code == 409
    # Fremde Reihe darf nicht verwendet werden
    rail = client.get(f"/api/distributions/{did}/legend").json()["rails"][0]["id"]
    r = foreign.post(f"/api/distributions/{demo['other_distribution_id']}/circuits", json={"rail_id": rail})
    assert r.status_code == 400
