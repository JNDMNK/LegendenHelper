"""Messprotokoll: Grenzwerte/Umrechnung (Einheit) und API (Kopf, Messwerte, Unterschrift, Abschluss, Rechte)."""
import base64
import io
import types

import pytest

from app.services import protocol as proto


# ---------------------------------------------------------------- Einheitstests
def _c(**kw):
    base = dict(device_type="LS", characteristic="B", rated_current="16", rcd_ref="", rcd_residual_ma="")
    return types.SimpleNamespace(**{**base, **kw})


L = proto.limits_for({})


def test_parse_and_normalize():
    assert proto.parse_num("0,45") == (0.45, "")
    assert proto.parse_num(">999") == (999.0, ">")
    assert proto.parse_num("abc") == (None, "")
    assert proto.normalize_value("zs", " 0.450 ") == "0,45"
    assert proto.normalize_value("riso_wo", ">999") == ">999"
    assert proto.normalize_value("result", "io") == "io"
    with pytest.raises(ValueError):
        proto.normalize_value("zs", "viel")
    with pytest.raises(ValueError):
        proto.normalize_value("result", "gut")


def test_u0_from_net_voltage():
    assert proto.u0_from("230/400", 230) == 230
    assert proto.u0_from("400", 230) == 231
    assert proto.u0_from("", 230) == 230


def test_ik_derived_from_zs_and_back():
    assert proto.derive({"zs": "0,46"}, 230) == {"ik_lpe": "500"}
    assert proto.derive({"ik_ln": "1000"}, 230) == {"zn": "0,23"}
    assert proto.derive({"zs": "0,46", "ik_lpe": "480"}, 230) == {}


def test_zs_limit_for_mcb_b16():
    # B16: Ia = 80 A → Zs ≤ 230/80 = 2,875 Ω
    ev = proto.evaluate(_c(), {"zs": "2,5"}, L, 230)
    assert ev["zs"]["status"] == "ok" and "2,88" in ev["zs"]["limit"]
    ev = proto.evaluate(_c(), {"zs": "3,1"}, L, 230)
    assert ev["zs"]["status"] == "fail" and ev["_row"]["status"] == "fail"
    # Faktor 2/3 verschärft den Grenzwert
    ev = proto.evaluate(_c(), {"zs": "2,5"}, {**L, "zs_factor": 0.67}, 230)
    assert ev["zs"]["status"] == "fail"


def test_zs_rcd_protected_alternative():
    # C32 ohne RCD: 230/320 = 0,72 Ω → 1,5 Ω zu hoch; mit 30-mA-RCD: 50 V / 0,03 A = 1667 Ω
    assert proto.evaluate(_c(characteristic="C", rated_current="32"), {"zs": "1,5"}, L, 230)["zs"]["status"] == "fail"
    ev = proto.evaluate(_c(characteristic="C", rated_current="32", rcd_ref="FI/1", rcd_residual_ma="30"),
                        {"zs": "1,5"}, L, 230)
    assert ev["zs"]["status"] == "ok" and "RCD" in ev["zs"]["limit"]


def test_fuse_gg_and_unknown():
    ev = proto.evaluate(_c(device_type="D0", characteristic="D02", rated_current="35A"), {"zs": "0,7"}, L, 230)
    assert ev["zs"]["status"] == "ok"  # 230/310 = 0,74 Ω
    ev = proto.evaluate(_c(characteristic="", rated_current=""), {"zs": "0,7"}, L, 230)
    assert ev["zs"]["status"] == "info"


def test_riso_rpe_rcd_limits():
    ev = proto.evaluate(_c(device_type="RCD", characteristic="", rated_current="40", rcd_residual_ma="30"), {
        "riso_wo": "0,8", "riso_w": ">999", "rpe": "0,3", "rcd_imess": "21", "rcd_ta": "320", "rcd_ul": "3,2",
        "rcd_test": "io"}, L, 230)
    assert ev["riso_wo"]["status"] == "fail"
    assert ev["riso_w"]["status"] == "ok"
    assert ev["rpe"]["status"] == "ok"
    assert ev["rcd_imess"]["status"] == "ok" and ev["rcd_imess"]["limit"] == "15 … 30 mA"
    assert ev["rcd_ta"]["status"] == "fail"
    assert ev["rcd_ul"]["status"] == "ok"
    assert set(ev["_row"]["msg"].split(", ")) == {"riso_wo", "rcd_ta"}
    assert proto.evaluate(_c(), {}, L, 230)["_row"]["status"] == "empty"


def test_custom_limits_merge():
    lim = proto.limits_for({"protocol_limits": {"rcd_ta_max": 400, "ia_factor": {"B": 3}, "unknown": 1}})
    assert lim["rcd_ta_max"] == 400 and lim["ia_factor"]["B"] == 3 and lim["ia_factor"]["C"] == 10
    assert "unknown" not in lim


def test_clean_header():
    h = proto.clean_header({"pruefer": " Max ", "pruefung_nach": ["vde0100_600", "quatsch"], "foo": 1,
                            "checks": {"besichtigen": {"auswahl_bm": "io", "unbekannt": "io"},
                                       "potentialausgleich": {"fundamenterder": "ja"}}})
    assert h == {"pruefer": "Max", "pruefung_nach": ["vde0100_600"],
                 "checks": {"besichtigen": {"auswahl_bm": "io"}, "potentialausgleich": {"fundamenterder": "ja"}}}
    with pytest.raises(ValueError):
        proto.clean_header({"checks": {"besichtigen": {"auswahl_bm": "ja"}}})
    with pytest.raises(ValueError):
        proto.clean_header({"ergebnis": "super"})
    merged = proto.merge_header({"checks": {"besichtigen": {"auswahl_bm": "io"}}, "pruefer": "A"},
                                {"checks": {"besichtigen": {"kabel": "nio"}}})
    assert merged["checks"]["besichtigen"] == {"auswahl_bm": "io", "kabel": "nio"} and merged["pruefer"] == "A"


# ---------------------------------------------------------------- API
def _png() -> str:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (300, 100), (0, 0, 0, 0)).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _setup(client, demo, who="monteur@demo.local"):
    client.login(who, demo["password"])
    pid = client.get("/api/projects").json()[0]["id"]
    did = client.get(f"/api/projects/{pid}").json()["distributions"][0]["id"]
    return did


def _circuits(client, did):
    ids = []
    for body in ({"bmk": "-FI1", "device_type": "RCD", "rated_current": "40", "rcd_residual_ma": "30",
                  "poles": "3+N", "rcd_type": "A"},
                 {"bmk": "-F1", "description": "Licht", "characteristic": "B", "rated_current": "16",
                  "rcd_ref": "-FI1"},
                 {"bmk": "-F2", "description": "Herd", "characteristic": "C", "rated_current": "16"}):
        r = client.post(f"/api/distributions/{did}/circuits", json=body)
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    return ids


def test_protocol_flow(client, demo):
    did = _setup(client, demo)
    fi, f1, f2 = _circuits(client, did)
    r = client.post(f"/api/distributions/{did}/inspections", json={})
    assert r.status_code == 201, r.text
    insp = r.json()
    iid = insp["id"]
    assert insp["status"] == "entwurf" and insp["header"]["pruefer"] == "Max Monteur"
    assert insp["header"]["netzform"] == "TN-S" and insp["number"].endswith("-0001")
    assert [row["circuit"]["bmk"] for row in insp["rows"]] == ["-FI1", "-F1", "-F2"]
    assert insp["rows"][1]["circuit"]["rcd_protected"] is True

    # Messwerte: Zs → Ik wird berechnet, Grenzwertprüfung
    r = client.put(f"/api/inspections/{iid}/measurements/{f2}", json={"values": {"zs": "0.92", "riso_wo": ">999"}})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["values"] == {"zs": "0,92", "riso_wo": ">999"} and m["derived"]["ik_lpe"] == "250"
    assert m["evaluation"]["zs"]["status"] == "ok" and m["version"] == 1
    r = client.put(f"/api/inspections/{iid}/measurements/{f2}", json={"values": {"zs": "1,8"}, "base_version": 1})
    assert r.json()["evaluation"]["zs"]["status"] == "fail"  # C16: ≤ 1,44 Ω
    # veraltete Version mit anderem Wert → Konflikt
    r = client.put(f"/api/inspections/{iid}/measurements/{f2}", json={"values": {"zs": "0,5"}, "base_version": 1})
    assert r.status_code == 409 and r.json()["detail"]["current"]["values"]["zs"] == "1,8"
    # leerer Wert löscht
    r = client.put(f"/api/inspections/{iid}/measurements/{f2}", json={"values": {"zs": ""}})
    assert r.json()["values"] == {"riso_wo": ">999"}
    # Validierung
    assert client.put(f"/api/inspections/{iid}/measurements/{f1}", json={"values": {"zs": "x"}}).status_code == 422
    assert client.put(f"/api/inspections/{iid}/measurements/{f1}", json={"values": {"foo": "1"}}).status_code == 422
    client.put(f"/api/inspections/{iid}/measurements/{fi}",
               json={"values": {"rcd_imess": "22", "rcd_ta": "18", "rcd_ul": "1,2", "rcd_test": "io"}})

    # Zeile mit Messwerten ist für den Re-Import geschützt
    from app.db import system_session
    from app.models import Circuit
    with system_session() as db:
        assert db.get(Circuit, __import__("uuid").UUID(f2)).source_data.get("has_measurements") is True

    # Kopf + Checkliste
    r = client.patch(f"/api/inspections/{iid}", json={"header": {
        "kunden_nr": "K-1", "checks": {"besichtigen": {"auswahl_bm": "io"}}, "spannungsfall": "1,2"}})
    assert r.status_code == 200, r.text
    r = client.patch(f"/api/inspections/{iid}", json={"header": {"checks": {"besichtigen": {"kabel": "nio"}}}})
    assert r.json()["header"]["checks"]["besichtigen"] == {"auswahl_bm": "io", "kabel": "nio"}
    assert any("nicht in Ordnung" in p for p in r.json()["summary_problems"])
    assert client.patch(f"/api/inspections/{iid}", json={"header": {"ergebnis": "?"}}).status_code == 422

    # Abschluss braucht Ergebnis, Erklärung und Unterschrift
    r = client.post(f"/api/inspections/{iid}/close")
    assert r.status_code == 400 and "Unterschrift" in r.json()["detail"]
    client.patch(f"/api/inspections/{iid}", json={"header": {"ergebnis": "maengel", "konform": "nein"}})
    assert client.post(f"/api/inspections/{iid}/sign", json={"role": "pruefer", "name": "Max", "image": "x"}
                       ).status_code == 400
    r = client.post(f"/api/inspections/{iid}/sign", json={"role": "pruefer", "name": "Max Monteur",
                                                         "place": "Wolnzach", "image": _png()})
    assert r.status_code == 200, r.text
    assert r.json()["signatures"]["pruefer"]["name"] == "Max Monteur"
    r = client.post(f"/api/inspections/{iid}/close")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "abgeschlossen" and r.json()["summary"]["fails"] == 0

    # abgeschlossen: keine Änderungen, Schnappschuss bleibt trotz Änderung der Legende
    assert client.put(f"/api/inspections/{iid}/measurements/{f1}",
                      json={"values": {"zs": "1"}}).status_code == 409
    client.patch(f"/api/circuits/{f2}", json={"description": "Backofen"})
    snap = client.get(f"/api/inspections/{iid}").json()
    assert snap["rows"][2]["circuit"]["description"] == "Herd"
    # Monteur darf nicht wieder öffnen
    assert client.post(f"/api/inspections/{iid}/reopen").status_code == 403
    assert client.delete(f"/api/inspections/{iid}").status_code == 403

    # Projektleiter öffnet wieder → Unterschriften verfallen
    client.login("leitung@demo.local", demo["password"])
    r = client.post(f"/api/inspections/{iid}/reopen")
    assert r.status_code == 200 and r.json()["signatures"] == {} and r.json()["status"] == "entwurf"
    assert r.json()["rows"][2]["circuit"]["description"] == "Backofen"

    # Folgeprotokoll übernimmt Kopfdaten
    r = client.post(f"/api/distributions/{did}/inspections", json={"copy_from": iid})
    assert r.status_code == 201
    assert r.json()["header"]["kunden_nr"] == "K-1" and r.json()["header"]["anlass"] == "wiederholung"
    assert "ergebnis" not in r.json()["header"] and r.json()["rows"][2]["values"] == {}
    items = client.get(f"/api/distributions/{did}/inspections").json()["items"]
    assert len(items) == 2

    hist = client.get(f"/api/distributions/{did}/history").json()
    assert {"inspection", "measurement"} <= {h["entity_type"] for h in hist}


def test_protocol_permissions_and_tenancy(client, demo):
    did = _setup(client, demo)
    _circuits(client, did)
    iid = client.post(f"/api/distributions/{did}/inspections", json={}).json()["id"]
    client.login("leser@demo.local", demo["password"])
    assert client.get(f"/api/inspections/{iid}").status_code == 200
    assert client.post(f"/api/distributions/{did}/inspections", json={}).status_code == 403
    assert client.patch(f"/api/inspections/{iid}", json={"header": {"pruefer": "x"}}).status_code == 403
    client.login("admin@fremd.local", demo["password"])
    assert client.get(f"/api/inspections/{iid}").status_code == 404
    assert client.get(f"/api/distributions/{did}/inspections").status_code == 404
    assert client.post(f"/api/distributions/{demo['other_distribution_id']}/inspections", json={}).status_code == 201


def test_protocol_limits_settings(client, demo):
    client.login("admin@demo.local", demo["password"])
    cid = client.get("/api/auth/me").json()["company_id"]
    r = client.get(f"/api/companies/{cid}/protocol-limits")
    assert r.status_code == 200 and r.json()["limits"]["rcd_ta_max"] == 300
    r = client.put(f"/api/companies/{cid}/protocol-limits", json={"rcd_ta_max": 200, "zs_factor": 0.67})
    assert r.status_code == 200 and r.json()["limits"]["rcd_ta_max"] == 200
    assert client.put(f"/api/companies/{cid}/protocol-limits", json={"rcd_imess_min": 1.5}).status_code == 400
    assert client.put(f"/api/companies/{cid}/protocol-limits", json={"zs_factor": 3}).status_code == 422
    # wirkt im Protokoll
    did = _setup(client, demo, "admin@demo.local")
    fi = _circuits(client, did)[0]
    iid = client.post(f"/api/distributions/{did}/inspections", json={}).json()["id"]
    m = client.put(f"/api/inspections/{iid}/measurements/{fi}", json={"values": {"rcd_ta": "250"}}).json()
    assert m["evaluation"]["rcd_ta"]["status"] == "fail"
    r = client.put(f"/api/companies/{cid}/protocol-limits", json={"reset": True})
    assert r.json()["custom"] == []
    client.login("monteur@demo.local", demo["password"])
    assert client.get(f"/api/companies/{cid}/protocol-limits").status_code == 403


def test_header_defaults_from_project_and_company(client, demo):
    client.login("leitung@demo.local", demo["password"])
    pid = client.get("/api/projects").json()[0]["id"]
    proj = client.get(f"/api/projects/{pid}").json()
    did = proj["distributions"][0]["id"]
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    h, dflt = insp["header"], insp["defaults"]
    assert h["objekt"] == proj["name"] and h["objekt_adresse"].startswith(proj["street"])
    assert h["auftrag_nr"] == proj["number"] and h["auftraggeber"].startswith(proj["customer"])
    assert h["beauftragter"] == "Demo Elektro GmbH" == dflt["beauftragter"]
    r = client.patch(f"/api/inspections/{insp['id']}", json={"header": {"objekt_adresse": "Weg 1, 12345 Ort"}})
    assert r.status_code == 200 and r.json()["header"]["objekt_adresse"] == "Weg 1, 12345 Ort"
    assert client.get(f"/api/inspections/{insp['id']}/protocol.pdf").status_code == 200


def test_protocol_protection_override(client, demo):
    """Hauptschalter 63 A in der Legende, im Protokoll aber die Vorsicherung 35 A gG."""
    client.login("leitung@demo.local", demo["password"])
    pid = client.get("/api/projects").json()[0]["id"]
    did = client.get(f"/api/projects/{pid}").json()["distributions"][0]["id"]
    c = client.post(f"/api/distributions/{did}/circuits",
                    json={"bmk": "-Q9", "description": "Hauptschalter", "device_type": "Hauptschalter",
                          "rated_current": "63"}).json()
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    url = f"/api/inspections/{insp['id']}/measurements/{c['id']}"
    row = client.put(url, json={"values": {"zs": "1,5"}}).json()
    assert row["evaluation"]["zs"]["status"] not in ("ok", "fail")  # ohne Absicherung kein Grenzwert
    r = client.patch(f"/api/circuits/{c['id']}", json={"protocol_rated_current": "35"})
    assert r.status_code == 200 and r.json()["protocol_rated_current"] == "35"
    full = client.get(f"/api/inspections/{insp['id']}").json()
    row = next(x for x in full["rows"] if x["circuit"]["id"] == c["id"])
    assert row["circuit"]["rated_current"] == "63" and row["circuit"]["protocol_rated_current"] == "35"
    ev = row["evaluation"]["zs"]
    assert ev["status"] == "fail" and "gG 35" in ev["limit"]  # 1,5 Ω > U₀ / Ia(gG 35)
    pdf = client.get(f"/api/inspections/{insp['id']}/protocol.pdf")
    assert pdf.status_code == 200
