"""Import-API: Upload, Vorschau, Übernahme, Re-Import mit Diff, Rechte und Mandantentrennung."""
import pytest

from tests import strieplan_factory as f


def _pid(client):
    return client.get("/api/projects").json()[0]["id"]


def _upload(client, pid, data, name="Projekt.e-design"):
    return client.post(f"/api/projects/{pid}/imports", files={"file": (name, data, "application/octet-stream")})


@pytest.fixture
def leitung(client, demo):
    client.login("leitung@demo.local", demo["password"])
    return client


def _legend(client, did):
    return client.get(f"/api/distributions/{did}/legend").json()


def test_upload_lists_boards_and_rejects_garbage(leitung):
    pid = _pid(leitung)
    r = _upload(leitung, pid, f.sample_project())
    assert r.status_code == 201, r.text
    body = r.json()
    assert [b["name"] for b in body["boards"]] == ["UV-EG", "UV-OG"]
    assert body["boards"][0]["distribution_id"] is None
    assert body["project"]["customer"] == "Testkunde GmbH"
    assert _upload(leitung, pid, b"PK\x03\x04kaputt").status_code == 422
    assert _upload(leitung, pid, b"%PDF-1.4 nix", "plan.pdf").status_code in (415, 422)
    assert len(leitung.get(f"/api/projects/{pid}/imports").json()) == 1


def test_duplicate_upload_is_deduplicated(leitung):
    pid = _pid(leitung)
    data = f.sample_project()
    a = _upload(leitung, pid, data).json()
    b = _upload(leitung, pid, data).json()
    assert a["id"] == b["id"] and b.get("duplicate") is True


def test_preview_and_apply_creates_distributions(leitung):
    pid = _pid(leitung)
    imp = _upload(leitung, pid, f.sample_project()).json()
    prev = leitung.post(f"/api/imports/{imp['id']}/preview", json={"board_key": "UV-EG"}).json()
    assert prev["counts"]["added"] == len(prev["rows"]) and prev["counts"]["removed"] == 0
    assert all(r["category"] != "klemme" for r in prev["rows"])  # Klemmen standardmäßig nicht übernommen

    r = leitung.post(f"/api/imports/{imp['id']}/apply", json={"boards": [
        {"board_key": "UV-EG"}, {"board_key": "UV-OG", "name": "UV Obergeschoss"}]})
    assert r.status_code == 200, r.text
    res = {x["board_key"]: x for x in r.json()["results"]}
    assert res["UV-EG"]["created"] and res["UV-OG"]["distribution_name"] == "UV Obergeschoss"

    legend = _legend(leitung, res["UV-EG"]["distribution_id"])
    assert [x["name"] for x in legend["rails"]] == ["Einspeisung", "FI1", "FI2"]
    rows = {c["bmk"]: c for c in legend["circuits"] if c["bmk"]}
    assert rows["-F1"]["rcd_ref"] == "FI1" and rows["-F1"]["description"] == "Licht Flur"
    assert rows["-F1"]["cable_type"] == "NYM-J" and rows["-F1"]["cable_suggested"] is True
    spd = [c for c in legend["circuits"] if c["device_type"] == "Überspannungsschutz"]
    assert spd and all(c["hidden"] for c in spd)  # Überspannungsableiter ausgeblendet
    # Datei hängt als Version 1 an der UV und ist herunterladbar
    versions = leitung.get(f"/api/distributions/{res['UV-EG']['distribution_id']}/imports").json()
    assert versions[0]["version"] == 1 and versions[0]["filename"] == "Projekt.e-design"
    dl = leitung.get(f"/api/imports/{imp['id']}/download")
    assert dl.status_code == 200 and dl.content[:2] == b"PK"
    # beim nächsten Upload wird die UV dem Verteiler zugeordnet
    imp2 = _upload(leitung, pid, f.sample_project(2)).json()
    assert imp2["boards"][0]["distribution_id"] == res["UV-EG"]["distribution_id"]


def test_reimport_diff_keeps_ids_and_manual_edits(leitung):
    pid = _pid(leitung)
    imp = _upload(leitung, pid, f.sample_project(1)).json()
    did = leitung.post(f"/api/imports/{imp['id']}/apply", json={"boards": [{"board_key": "UV-EG"}]}).json()[
        "results"][0]["distribution_id"]
    before = {c["bmk"]: c for c in _legend(leitung, did)["circuits"] if c["bmk"]}
    # manuelle Änderungen: Bezeichnung von -F1, eigene Zeile, Reihenfolge
    leitung.patch(f"/api/circuits/{before['-F1']['id']}", json={"description": "Licht Flur EG (vor Ort geprüft)"})
    leitung.patch(f"/api/circuits/{before['-F3']['id']}", json={"notes": "Herdanschlussdose hinter Schrank"})
    manual = leitung.post(f"/api/distributions/{did}/circuits", json={"bmk": "-F99", "description": "Nachgerüstet",
                                                                      "rail_id": before["-F4"]["rail_id"]}).json()

    imp2 = _upload(leitung, pid, f.sample_project(2)).json()
    prev = leitung.post(f"/api/imports/{imp2['id']}/preview", json={"board_key": "UV-EG", "distribution_id": did}).json()
    st = {r["source_key"]: r for r in prev["rows"]}
    assert st["-F6"]["status"] == "added"
    assert st["-F5"]["status"] == "removed"
    assert st["-F3"]["status"] == "changed" and st["-F3"]["changes"]["characteristic"] == ["B", "C"]
    assert st["-F20"]["changes"]["description"] == ["Außensteckdose", "Außensteckdose Terrasse"]
    assert st["-F1"]["status"] == "unchanged"  # Import unverändert -> manuelle Änderung kein Konflikt
    assert "-F99" not in st  # manuelle Zeilen werden nie angefasst

    r = leitung.post(f"/api/imports/{imp2['id']}/apply", json={"boards": [{"board_key": "UV-EG", "distribution_id": did}]})
    assert r.status_code == 200, r.text
    s = r.json()["results"][0]
    assert (s["added"], s["removed"], s["version"]) == (1, 1, 2)
    after = {c["bmk"]: c for c in _legend(leitung, did)["circuits"] if c["bmk"]}
    assert after["-F3"]["id"] == before["-F3"]["id"]  # gleiche ID -> Messwerte bleiben erhalten
    assert after["-F3"]["characteristic"] == "C" and after["-F3"]["notes"] == "Herdanschlussdose hinter Schrank"
    assert after["-F1"]["description"] == "Licht Flur EG (vor Ort geprüft)"
    assert "-F5" not in after and "-F6" in after and after["-F99"]["id"] == manual["id"]
    order = [c["bmk"] for c in _legend(leitung, did)["circuits"] if c["rail_id"] == before["-F4"]["rail_id"]]
    assert order.index("-F6") == order.index("-F4") + 1  # neue Zeile hinter ihrem Vorgänger
    hist = leitung.get(f"/api/distributions/{did}/history").json()
    assert hist[0]["entity_type"] == "import"


def test_conflict_when_both_sides_changed(leitung):
    pid = _pid(leitung)
    imp = _upload(leitung, pid, f.sample_project(1)).json()
    did = leitung.post(f"/api/imports/{imp['id']}/apply", json={"boards": [{"board_key": "UV-EG"}]}).json()[
        "results"][0]["distribution_id"]
    f20 = next(c for c in _legend(leitung, did)["circuits"] if c["bmk"] == "-F20")
    leitung.patch(f"/api/circuits/{f20['id']}", json={"description": "Steckdose Garten"})
    imp2 = _upload(leitung, pid, f.sample_project(2)).json()
    prev = leitung.post(f"/api/imports/{imp2['id']}/preview", json={"board_key": "UV-EG", "distribution_id": did}).json()
    row = next(r for r in prev["rows"] if r["source_key"] == "-F20")
    assert row["status"] == "conflict"
    assert row["conflicts"]["description"]["current"] == "Steckdose Garten"
    # Standard: manuelle Änderung bleibt
    leitung.post(f"/api/imports/{imp2['id']}/apply", json={"boards": [
        {"board_key": "UV-EG", "distribution_id": did, "delete_removed": False}]})
    cur = {c["bmk"]: c for c in _legend(leitung, did)["circuits"]}
    assert cur["-F20"]["description"] == "Steckdose Garten"
    assert "-F5" in cur  # nicht gelöscht, da delete_removed=False


def test_options_include_terminals(leitung):
    pid = _pid(leitung)
    imp = _upload(leitung, pid, f.sample_project()).json()
    opts = {"import_categories": ["schutz", "schalter", "klemme"], "visible_categories": ["schutz"]}
    prev = leitung.post(f"/api/imports/{imp['id']}/preview", json={"board_key": "UV-EG", "options": opts}).json()
    terms = [r for r in prev["rows"] if r["category"] == "klemme"]
    assert terms and all(r["fields"]["hidden"] for r in terms)
    q1 = next(r for r in prev["rows"] if r["source_key"] == "-Q1")
    assert q1["fields"]["hidden"] is True  # Schalter nicht sichtbar gewählt


def test_permissions_and_tenancy(client, demo):
    client.login("monteur@demo.local", demo["password"])
    pid = _pid(client)
    imp = _upload(client, pid, f.sample_project()).json()
    # Monteur darf importieren, aber keine neue UV anlegen
    r = client.post(f"/api/imports/{imp['id']}/apply", json={"boards": [{"board_key": "UV-EG"}]})
    assert r.status_code == 403
    did = client.get(f"/api/projects/{pid}").json()["distributions"][0]["id"]
    r = client.post(f"/api/imports/{imp['id']}/apply", json={"boards": [{"board_key": "UV-EG", "distribution_id": did}]})
    assert r.status_code == 200

    reader = type(client)()
    reader.login("leser@demo.local", demo["password"])
    assert _upload(reader, pid, f.sample_project(2)).status_code == 403
    assert reader.post(f"/api/imports/{imp['id']}/preview", json={"board_key": "UV-EG"}).status_code == 403
    assert reader.get(f"/api/imports/{imp['id']}/download").status_code == 200

    foreign = type(client)()
    foreign.login("admin@fremd.local", demo["password"])
    assert foreign.get(f"/api/imports/{imp['id']}").status_code == 404
    assert foreign.get(f"/api/imports/{imp['id']}/download").status_code == 404
    assert _upload(foreign, pid, f.sample_project()).status_code == 404
    # fremde UV als Ziel ist nicht erreichbar
    r = client.post(f"/api/imports/{imp['id']}/apply", json={"boards": [
        {"board_key": "UV-EG", "distribution_id": demo["other_distribution_id"]}]})
    assert r.status_code == 404
