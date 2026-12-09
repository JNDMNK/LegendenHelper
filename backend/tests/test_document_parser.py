"""PDF-Textebene und OCR: Layout-Analyse an synthetischen StriePlan-PDFs."""
import pytest

from app.importers import document as D
from app.importers.base import ImportError_
from tests import plan_pdf_factory as f


@pytest.fixture(scope="module")
def result():
    return D.parse_pdf_text(f.plan_pdf(), "Musterplan.pdf")


def _rows(res):
    return {r.source_key: r for r in res.boards[0].rows}


def test_project_and_board_from_cover(result):
    assert result.source == "pdf_text"
    assert result.project == {"customer": "Musterkunde GmbH", "name": "Musterhaus", "number": "4711"}
    b = result.boards[0]
    assert b.name == "UV Muster" and b.rails == ["Einspeisung", "FI/1"]


def test_devices_ratings_and_descriptions(result):
    rows = _rows(result)
    assert "FI1" not in rows  # Beschriftung des Abgangspunkts ist kein Gerät
    q1 = rows["Q1"].fields()
    assert (q1["device_type"], q1["rated_current"], q1["poles"], q1["description"], q1["cable_cross_section"]) == (
        "Hauptschalter", "63", "3+N", "Einspeisung", "5x16")
    assert rows["F001"].category == "ueberspannung"
    f01 = rows["F01"].fields()
    assert (f01["device_type"], f01["characteristic"], f01["rated_current"]) == ("D0", "D02", "35")
    fi = rows["FI/1"].fields()
    assert (fi["device_type"], fi["rated_current"], fi["rcd_residual_ma"], fi["poles"]) == ("RCD", "40", "30", "3+N")
    assert rows["X0"].category == "klemme"


def test_rotated_page_with_vertical_labels_inherits_rcd(result):
    rows = _rows(result)
    f1, f2, f3 = (rows[k].fields() for k in ("F1", "F2", "F3"))
    assert (f1["characteristic"], f1["rated_current"], f1["description"], f1["cable_cross_section"]) == (
        "B", "16", "Licht Küche", "3x1,5")
    assert f2["description"] == "Steckdosen Bad und Flur"  # Zielfeld über zwei Zeilen
    assert f3["poles"] == "3" and f3["characteristic"] == "C"
    # Seite wird über den Abgangsverweis „S. 1/4“ vom FI auf Blatt 1 gespeist
    assert all(rows[k].rail == "FI/1" and rows[k].fields()["rcd_ref"] == "FI/1" for k in ("F1", "F2", "F3"))
    f4 = rows["F4"].fields()  # „B16/“ + „0,03“ über zwei Zeilen
    assert (f4["device_type"], f4["characteristic"], f4["rated_current"], f4["rcd_residual_ma"]) == ("RCBO", "B", "16", "30")
    assert f4["rcd_ref"] == ""


def test_rows_carry_page_and_position_for_review(result):
    rows = _rows(result)
    assert rows["Q1"].raw["seite"] == 2 and rows["F1"].raw["seite"] == 3
    x0, y0, x1, y1 = rows["F1"].raw["bbox"]
    assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
    # Seite 3 ist um 90° gedreht: die Spalten laufen in der Anzeige von links nach rechts
    xs = [rows[k].raw["bbox"][0] for k in ("F1", "F2", "F3", "F4")]
    assert xs == sorted(xs)


def test_printed_landscape_plan_matches_upright():
    """Über „Microsoft Print To PDF“ gedruckt: Querformat mit gedrehter Schrift liefert dieselben Zeilen."""
    upright = _rows(D.parse_pdf_text(f.plan_pdf([f.sheet1()]), "a.pdf"))
    printed = _rows(D.parse_pdf_text(f.plan_pdf([f.printed(f.sheet1())]), "a.pdf"))
    assert upright.keys() == printed.keys()
    for k, r in upright.items():
        assert printed[k].fields() == r.fields(), k
        assert printed[k].rail == r.rail and printed[k].category == r.category
    # Markierung in der Prüfansicht liegt an derselben Stelle der (quer angezeigten) Seite
    bx = printed["Q1"].raw["bbox"]
    assert 0 <= bx[0] < bx[2] <= 1 and 0 <= bx[1] < bx[3] <= 1


def test_printed_plan_with_upstream_fuse_crossref_and_title_block():
    res = D.parse_pdf_text(f.plan_pdf([f.printed(f.sheet1()), f.printed(f.sheet_vorsicherung())]), "druck.pdf")
    assert res.boards[0].name == "UV 7"  # „Gepr. von: HW  Verteilung: UV 7  Auf.-Nr.:“
    rows = _rows(res)
    assert "FI/2#2" not in rows  # ◇-Querverweis „FI/2“ über „S. 9/0“ ist kein zweiter FI
    f11 = rows["F11"]
    assert f11.rail == "FI/2" and f11.fields()["rcd_ref"] == "" and f11.fields()["description"] == "Vorsicherung FI/2"
    assert (f11.fields()["characteristic"], f11.fields()["rated_current"]) == ("D02", "40")
    fi = rows["FI/2"].fields()
    assert fi["device_type"] == "RCD" and fi["description"] == ""  # Zielfeld gehört zur Vorsicherung
    assert rows["1P1"].category == "messung"
    f12 = rows["F12"].fields()
    assert (f12["rcd_ref"], f12["description"], f12["cable_cross_section"]) == ("FI/2", "Steckdose Hof", "5x2,5")


def test_pdf_without_text_layer_is_rejected_for_text_mode():
    with pytest.raises(ImportError_):
        D.parse_pdf_text(f.image_only_pdf(), "scan.pdf")


def test_broken_pdf():
    with pytest.raises(ImportError_):
        D.parse_pdf_text(b"%PDF-1.4 kaputt", "x.pdf")


def test_ocr_fixes():
    assert D._ocr_fix("FO1") == "F01" and D._ocr_fix("Fl/1") == "FI/1" and D._ocr_fix("FI1") == "FI1"
    assert D._ocr_fix("B1O") == "B10" and D._ocr_fix("Q1") == "Q1"


@pytest.mark.skipif(not D.tesseract_available(), reason="Tesseract nicht installiert")
def test_ocr_reads_scanned_plan():
    res = D.parse_ocr(f.scan_png(1), "png", "scan.png")
    rows = _rows(res)
    assert {"Q1", "FI/1"} <= set(rows)
    assert rows["FI/1"].fields()["description"] == "FI-Kreis 1"
    assert rows["Q1"].raw["quelle"] == "ocr" and "konfidenz" in rows["Q1"].raw
    assert "Texterkennung" in res.boards[0].warnings[0]
