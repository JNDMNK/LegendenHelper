"""Gemeinsame Datenstrukturen aller Import-Adapter (StriePlan, PDF, OCR, KI, …).

Ein Adapter liefert ein ``ImportResult`` mit einem oder mehreren Verteilern (``ImportedBoard``) und deren
Legendenzeilen (``ImportedRow``). Alles Weitere – Vorschau, Diff, Übernahme – ist adapterunabhängig.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

# Kategorien steuern, was standardmäßig in der Legende landet
CATEGORY_LABELS = {
    "schutz": "Schutzorgane",
    "schalter": "Schalter",
    "ueberspannung": "Überspannungsableiter",
    "melde": "Meldeleuchten",
    "taster": "Taster / Bediengeräte",
    "klemme": "Klemmen",
    "messung": "Messgeräte / Wandler",
    "sonstiges": "Sonstiges",
}
# Standard: nur Schutzorgane und Schalter sichtbar; Klemmen werden gar nicht übernommen
DEFAULT_VISIBLE = {"schutz", "schalter"}
DEFAULT_IMPORTED = {"schutz", "schalter", "ueberspannung", "melde", "taster", "sonstiges"}

# Auswahllisten der Legende (auch Vorgabe für die KI-Auswertung)
DEVICE_TYPES = [
    "LS", "RCD", "RCBO", "NH", "D0", "Hauptschalter", "Lasttrennschalter", "Schütz", "Schaltuhr",
    "Überspannungsschutz", "Klemme", "Sonstiges",
]
POLES = ["", "1", "1+N", "2", "3", "3+N", "4"]
RCD_TYPES = ["", "A", "F", "B", "B+", "AC", "EV"]

# Felder, die ein Import setzt (und beim erneuten Import abgleicht)
IMPORT_FIELDS = [
    "bmk", "rcd_ref", "description", "device_type", "characteristic", "rated_current", "poles",
    "rcd_residual_ma", "rcd_type", "cable_cross_section",
]


@dataclass
class ImportedRow:
    source_key: str
    rail: str
    category: str
    bmk: str = ""
    rcd_ref: str = ""
    description: str = ""
    device_type: str = "Sonstiges"
    characteristic: str = ""
    rated_current: str = ""
    poles: str = ""
    rcd_residual_ma: str = ""
    rcd_type: str = ""
    cable_cross_section: str = ""
    raw: dict = field(default_factory=dict)  # Rohdaten aus der Quelle (Kennung, Artikel, …)

    def fields(self) -> dict:
        return {k: getattr(self, k) for k in IMPORT_FIELDS}

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ImportedBoard:
    key: str  # stabiler Schlüssel innerhalb der Quelle (z. B. Verteilername)
    name: str
    rails: list[str] = field(default_factory=list)
    rows: list[ImportedRow] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ImportResult:
    source: str  # z. B. "strieplan"
    boards: list[ImportedBoard]
    project: dict = field(default_factory=dict)  # Projektdaten aus der Quelle (nur Vorschlag)
    warnings: list[str] = field(default_factory=list)


ROW_KEYS = {"source_key", "rail", "category", "raw", *IMPORT_FIELDS}


def result_to_dict(r: ImportResult) -> dict:
    return {"source": r.source, "project": r.project, "warnings": r.warnings, "boards": [
        {"key": b.key, "name": b.name, "rails": b.rails, "meta": b.meta, "warnings": b.warnings,
         "rows": [row.to_dict() for row in b.rows]} for b in r.boards]}


def result_from_dict(d: dict) -> ImportResult:
    boards = []
    for b in d.get("boards", []):
        rows = [ImportedRow(**{k: v for k, v in row.items() if k in ROW_KEYS}) for row in b.get("rows", [])]
        boards.append(ImportedBoard(key=b["key"], name=b["name"], rails=list(b.get("rails", [])), rows=rows,
                                    meta=dict(b.get("meta", {})), warnings=list(b.get("warnings", []))))
    return ImportResult(source=d.get("source", ""), boards=boards, project=dict(d.get("project", {})),
                        warnings=list(d.get("warnings", [])))


def unique_keys(rows: list[ImportedRow]) -> None:
    """source_key aus dem BMK ableiten, Dubletten mit „#n“ kennzeichnen (stabil für den Re-Import)."""
    seen: dict[str, int] = {}
    for i, r in enumerate(rows, 1):
        base = (r.bmk or "").strip() or r.source_key.split("#")[0] or f"Zeile {i}"
        if base in seen:
            seen[base] += 1
            r.source_key = f"{base}#{seen[base]}"
        else:
            seen[base] = 1
            r.source_key = base


class ImportError_(Exception):
    """Fachlicher Importfehler mit deutscher Meldung."""


# ---------------------------------------------------------------- Werte aufbereiten
_CHAR_IN = re.compile(r"^\s*([A-Za-z]{1,2})\s*(\d+(?:[.,]\d+)?)\s*A?\s*$")
_AMP = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*A\s*$", re.I)


def parse_char_current(value: str) -> tuple[str, str]:
    """„B16“ → („B“, „16“); „16A“ → („“, „16“)."""
    m = _CHAR_IN.match(value or "")
    if m:
        return m.group(1).upper() if len(m.group(1)) == 1 else m.group(1), m.group(2).replace(".", ",")
    m = _AMP.match(value or "")
    if m:
        return "", m.group(1).replace(".", ",")
    return "", ""


def residual_ma(value: str) -> str:
    """„0,03“ (A) → „30“; „30mA“ → „30“; „300“ → „300“."""
    v = (value or "").strip().lower().replace(" ", "")
    if not v:
        return ""
    try:
        if v.endswith("ma"):
            return _fmt(float(v[:-2].replace(",", ".")))
        n = float(v.rstrip("a").replace(",", "."))
    except ValueError:
        return ""
    return _fmt(n * 1000 if n < 5 else n)


def _fmt(n: float) -> str:
    return str(int(n)) if abs(n - round(n)) < 1e-9 else str(n).replace(".", ",")


def normalize_label(value: str) -> str:
    return re.sub(r"[\s/\-_.]", "", value or "").upper()
