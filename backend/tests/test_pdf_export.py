"""PDF-Export: Legende und Prüfprotokoll (Seitenzahl, Inhalt, Rechte)."""
import io

import pypdfium2 as pdfium

from app.services import pdf


def _text(data: bytes) -> list[str]:
    doc = pdfium.PdfDocument(data)
    return [doc[i].get_textpage().get_text_bounded() for i in range(len(doc))]


def test_page_counts():
    assert pdf.legend_pages(0) == 1 and pdf.legend_pages(22) == 1 and pdf.legend_pages(23) == 2
    assert pdf.legend_pages(52) == 2 and pdf.legend_pages(53) == 3
    assert pdf.proto_pages(10) == 1 and pdf.proto_pages(11) == 2 and pdf.proto_pages(43) == 3


def _setup(client, demo):
    client.login("monteur@demo.local", demo["password"])
    pid = client.get("/api/projects").json()[0]["id"]
    did = client.get(f"/api/projects/{pid}").json()["distributions"][0]["id"]
    for i in range(25):
        body = {"bmk": f"-F{i + 1}", "description": f"Stromkreis Ä{i + 1}", "characteristic": "B", "rated_current": "16",
                "poles": "1+N", "rcd_ref": "-FI1"}
        assert client.post(f"/api/distributions/{did}/circuits", json=body).status_code == 201
    client.post(f"/api/distributions/{did}/circuits", json={"bmk": "-X9", "description": "versteckt", "hidden": True})
    return did


def test_legend_pdf(client, demo):
    did = _setup(client, demo)
    r = client.get(f"/api/distributions/{did}/legend.pdf?download=true")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("attachment;")
    pages = _text(r.content)
    assert len(pages) == 2
    assert "L E G E N D E" in pages[0] and "Stromkreis Ä1" in pages[0] and "-F22" in pages[0]
    assert "-F23" in pages[1] and "-F25" in pages[1] and "versteckt" not in "".join(pages)
    # Leser darf exportieren, Fremdfirma nicht
    client.login("leser@demo.local", demo["password"])
    assert client.get(f"/api/distributions/{did}/legend.pdf").status_code == 200
    client.login("admin@fremd.local", demo["password"])
    assert client.get(f"/api/distributions/{did}/legend.pdf").status_code == 404


def test_protocol_pdf(client, demo):
    did = _setup(client, demo)
    insp = client.post(f"/api/distributions/{did}/inspections", json={}).json()
    cid = insp["rows"][0]["circuit"]["id"]
    client.put(f"/api/inspections/{insp['id']}/measurements/{cid}", json={"values": {"zs": "0,46", "riso_wo": ">999"}})
    client.patch(f"/api/inspections/{insp['id']}", json={"header": {"kunden_nr": "K-77", "ergebnis": "keine_maengel"}})
    r = client.get(f"/api/inspections/{insp['id']}/protocol.pdf")
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].startswith("inline;")
    pages = _text(r.content)
    assert len(pages) == pdf.proto_pages(len(insp["rows"])) >= 2
    assert "Prüfprotokoll" in pages[0] and "K-77" in pages[0] and "ENTWURF" in pages[0]
    assert "500" in pages[0] and ">999" in pages[0]  # Ik aus Zs berechnet
    assert "Folgeblatt" in pages[1]
    client.login("admin@fremd.local", demo["password"])
    assert client.get(f"/api/inspections/{insp['id']}/protocol.pdf").status_code == 404
