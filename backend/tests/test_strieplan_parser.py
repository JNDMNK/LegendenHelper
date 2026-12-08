"""StriePlan-Parser mit synthetischen Projektdateien."""
import io
import zipfile

import pytest

from app.importers import ImportError_, find_adapter
from app.importers.base import parse_char_current, residual_ma
from app.importers.strieplan import parse_strieplan
from tests import strieplan_factory as f


def _rows(board):
    return {r.source_key: r for r in board.rows}


def test_detects_adapter():
    data = f.sample_project()
    assert find_adapter("Projekt.e-design", data).kind == "strieplan"
    with pytest.raises(ImportError_):
        find_adapter("plan.docx", b"PK\x03\x04")


def test_boards_and_project_data():
    res = parse_strieplan(f.sample_project())
    assert [b.name for b in res.boards] == ["UV-EG", "UV-OG"]
    assert res.project["customer"] == "Testkunde GmbH"
    assert res.project["number"] == "000001"


def test_devices_circuits_and_fi_mapping():
    b = parse_strieplan(f.sample_project()).boards[0]
    rows = _rows(b)
    assert b.rails == ["Einspeisung", "FI1", "FI2"]

    q1 = rows["-Q1"]
    assert (q1.device_type, q1.rated_current, q1.poles, q1.category) == ("Hauptschalter", "63", "4", "schalter")
    assert q1.description == "Einspeisung" and q1.cable_cross_section == "5x16"

    fi1 = rows["FI1"]
    assert (fi1.device_type, fi1.rated_current, fi1.rcd_residual_ma, fi1.poles) == ("RCD", "40", "30", "3+N")
    assert fi1.description == "FI-Kreis 1"

    f1 = rows["-F1"]
    assert (f1.device_type, f1.characteristic, f1.rated_current, f1.poles) == ("LS", "B", "16", "1")
    assert f1.rcd_ref == "FI1" and f1.rail == "FI1"
    assert f1.description == "Licht Flur" and f1.cable_cross_section == "3x1,5"
    assert rows["-F3"].poles == "3" and rows["-F3"].description == "Herd"
    assert rows["-F4"].rcd_ref == "FI2"

    f20 = rows["-F20"]
    assert (f20.device_type, f20.characteristic, f20.rated_current, f20.rcd_residual_ma, f20.poles) == \
        ("RCBO", "B", "16", "30", "1+N")
    assert f20.rcd_ref == ""
    assert f20.raw["kennung"] == "Q2SFILS"


def test_categories_hide_terminals_and_spd():
    b = parse_strieplan(f.sample_project()).boards[0]
    cats = {}
    for r in b.rows:
        cats.setdefault(r.category, []).append(r)
    assert len(cats["ueberspannung"]) == 3
    assert {r.bmk for r in cats["klemme"]} == {"X0/L1", "X1/1", "X1/2"}
    # Überspannungsableiter ohne BMK erhalten eindeutige Schlüssel
    keys = [r.source_key for r in cats["ueberspannung"]]
    assert len(set(keys)) == 3


def test_variant_changes_are_visible_to_diff():
    a = _rows(parse_strieplan(f.sample_project(1)).boards[0])
    b = _rows(parse_strieplan(f.sample_project(2)).boards[0])
    assert "-F5" in a and "-F5" not in b
    assert "-F6" in b and "-F6" not in a
    assert a["-F3"].characteristic == "B" and b["-F3"].characteristic == "C"
    assert b["-F20"].description == "Außensteckdose Terrasse"


def test_rejects_broken_files():
    with pytest.raises(ImportError_):
        parse_strieplan(b"kein zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xml", "<x/>")
    with pytest.raises(ImportError_, match="pdc"):
        parse_strieplan(buf.getvalue())


def test_value_helpers():
    assert parse_char_current("B16") == ("B", "16")
    assert parse_char_current("C 6") == ("C", "6")
    assert parse_char_current("35A") == ("", "35")
    assert parse_char_current("NH00") == ("", "") or parse_char_current("NH00")[1] == "00"
    assert residual_ma("0,03") == "30"
    assert residual_ma("0,3") == "300"
    assert residual_ma("30mA") == "30"
    assert residual_ma("") == ""
