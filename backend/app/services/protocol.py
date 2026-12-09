"""Messprotokoll: Felder, Checklisten, Umrechnung (Ik = U₀ / Zs) und Grenzwertprüfung.

Messwerte werden als Text gespeichert, so wie sie eingegeben wurden („0,45“, „>999“). Für Prüfung und Umrechnung
werden sie in Zahlen gewandelt. Die Grenzwerte sind je Firma einstellbar; Standardwerte nach DIN VDE 0100-600.
Die Prüfung ist eine Hilfe für die Prüfperson und ersetzt deren Bewertung nicht.
"""
from __future__ import annotations

import math
import re

# ---------------------------------------------------------------- Messwerte je Stromkreis
# key: (Bezeichnung, Einheit)
VALUE_FIELDS: dict[str, tuple[str, str]] = {
    "riso_wo": ("Riso ohne Verbraucher", "MΩ"),
    "riso_w": ("Riso mit Verbraucher", "MΩ"),
    "riso_u": ("Messspannung Riso", "V"),
    "rpe": ("Schutzleiter RPE / Rlo", "Ω"),
    "zs": ("Schleifenimpedanz Zs L-PE", "Ω"),
    "ik_lpe": ("Kurzschlussstrom Ik L-PE", "A"),
    "zn": ("Netzimpedanz Zi L-N", "Ω"),
    "ik_ln": ("Kurzschlussstrom Ik L-N", "A"),
    "rcd_in": ("RCD IΔn", "mA"),
    "rcd_imess": ("RCD Auslösestrom", "mA"),
    "rcd_ta": ("RCD Auslösezeit tA", "ms"),
    "rcd_ul": ("Berührungsspannung UL", "V"),
}
CHOICE_FIELDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "rcd_test": ("RCD-Prüftaste / Auslösung", ("io", "nio")),
    "rotary": ("Drehfeld", ("rechts", "links", "")),
    "result": ("Bewertung", ("io", "nio")),
}
TEXT_FIELDS = {"remark": "Bemerkung"}
ALL_VALUE_KEYS = set(VALUE_FIELDS) | set(CHOICE_FIELDS) | set(TEXT_FIELDS)

_NUM = re.compile(r"^\s*([<>]?)\s*(\d+(?:[.,]\d+)?)\s*$")


def parse_num(v) -> tuple[float | None, str]:
    """„0,45“ → (0.45, ""), „>999“ → (999.0, ">"), sonst (None, "")."""
    if v is None:
        return None, ""
    if isinstance(v, (int, float)):
        return float(v), ""
    m = _NUM.match(str(v))
    if not m:
        return None, ""
    return float(m.group(2).replace(",", ".")), m.group(1)


def normalize_value(key: str, v) -> str:
    """Eingabe prüfen und normiert speichern (Komma als Dezimaltrenner). Wirft ValueError."""
    if v is None:
        return ""
    s = str(v).strip()
    if key in TEXT_FIELDS:
        return s[:500]
    if key in CHOICE_FIELDS:
        if s not in CHOICE_FIELDS[key][1] and s != "":
            raise ValueError(f"Ungültiger Wert für {CHOICE_FIELDS[key][0]}.")
        return s
    if s == "":
        return ""
    num, prefix = parse_num(s)
    if num is None or num < 0 or num > 1e7:
        raise ValueError(f"{VALUE_FIELDS[key][0]}: bitte eine Zahl eingeben (z. B. 0,45 oder >999).")
    return prefix + fmt(num)


def fmt(x: float, digits: int = 3) -> str:
    if x == 0:
        return "0"
    if x >= 100:
        s = f"{x:.0f}" if abs(x - round(x)) < 1e-9 or x >= 1000 else f"{x:.1f}"
    else:
        dec = max(0, digits - 1 - int(math.floor(math.log10(abs(x)))))
        s = f"{x:.{dec}f}"
        if "." in s:
            s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


# ---------------------------------------------------------------- Grenzwerte
# Ia (Abschaltstrom in 0,4 s) für gG-Sicherungen nach DIN VDE 0636, Richtwerte – in den Einstellungen änderbar
GG_IA_04S = {"2": 16, "4": 32, "6": 47, "10": 82, "13": 110, "16": 107, "20": 145, "25": 180, "32": 265, "35": 310,
             "40": 330, "50": 470, "63": 550, "80": 840, "100": 1050, "125": 1450}

DEFAULT_LIMITS: dict = {
    "u0": 230,              # Spannung gegen Erde in V
    "riso_min": 1.0,        # MΩ (Stromkreise bis 500 V, Messspannung 500 V)
    "rpe_max": 1.0,         # Ω (Durchgängigkeit Schutzleiter, Richtwert)
    "zs_factor": 1.0,       # Korrekturfaktor für Leitererwärmung (z. B. 0,67); 1 = ohne Abschlag
    "rcd_ta_max": 300,      # ms bei IΔn (allgemeine RCD)
    "rcd_imess_min": 0.5,   # × IΔn
    "rcd_imess_max": 1.0,   # × IΔn
    "ul_max": 50,           # V
    "drop_max": 4.0,        # % Spannungsfall
    "ia_factor": {"B": 5, "C": 10, "D": 20, "K": 14, "Z": 3},
    "gg_ia": GG_IA_04S,
}


def limits_for(company_settings: dict | None) -> dict:
    custom = (company_settings or {}).get("protocol_limits") or {}
    out = {**DEFAULT_LIMITS, **{k: v for k, v in custom.items() if k in DEFAULT_LIMITS}}
    out["ia_factor"] = {**DEFAULT_LIMITS["ia_factor"], **(custom.get("ia_factor") or {})}
    out["gg_ia"] = {**DEFAULT_LIMITS["gg_ia"], **(custom.get("gg_ia") or {})}
    return out


def u0_from(net_voltage: str, default: float) -> float:
    """„230/400“ → 230, „400“ → 230 (Drehstrom), sonst Vorgabe."""
    nums = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", net_voltage or "")]
    if not nums:
        return float(default)
    u = min(nums)
    return round(u / math.sqrt(3)) if len(nums) == 1 and u >= 380 else u


# ---------------------------------------------------------------- Stromkreis-Daten
def _rated(circuit) -> float | None:
    return parse_num(re.sub(r"[^\d,.]", "", circuit.rated_current or ""))[0]


def _residual_ma(circuit, values: dict) -> float | None:
    n = parse_num(values.get("rcd_in"))[0]
    if n is None:
        n = parse_num(re.sub(r"[^\d,.]", "", circuit.rcd_residual_ma or ""))[0]
        if n is not None and n < 1:  # „0,03“ in A
            n *= 1000
    return n


def is_rcd(circuit) -> bool:
    return circuit.device_type in ("RCD", "RCBO")


def rcd_protected(circuit) -> bool:
    return is_rcd(circuit) or bool((circuit.rcd_ref or "").strip())


class _ProtocolView:
    """Stromkreis mit der abweichenden Absicherung fürs Messprotokoll (ohne Art: Sicherung gG)."""

    def __init__(self, circuit, rated: str, ch: str):
        self._c = circuit
        self.rated_current = rated
        self.characteristic = ch
        self.device_type = "LS" if len(ch) == 1 and ch.upper() in "BCDKZ" else "Sicherung"

    def __getattr__(self, name):
        return getattr(self._c, name)


def protocol_view(circuit):
    """Für Anzeige und Grenzwerte: Absicherung aus dem Messprotokoll-Feld, falls gesetzt (RCDs ausgenommen)."""
    rated = (getattr(circuit, "protocol_rated_current", "") or "").strip()
    if not rated or circuit.device_type == "RCD":
        return circuit
    return _ProtocolView(circuit, rated, (getattr(circuit, "protocol_characteristic", "") or "").strip())


def trip_current(circuit, limits: dict) -> tuple[float | None, str]:
    """Abschaltstrom Ia des Überstromschutzes und Herleitung."""
    In = _rated(circuit)
    if In is None:
        return None, ""
    ch = (circuit.characteristic or "").strip().upper()
    if circuit.device_type in ("LS", "RCBO", "Leistungsschalter") or ch in limits["ia_factor"]:
        f = limits["ia_factor"].get(ch[:1]) if ch else None
        if f:
            return In * f, f"{ch[:1]}{fmt(In)}: Ia = {f} × In = {fmt(In * f)} A"
        return None, ""
    if circuit.device_type in ("D0", "Neozed", "NH", "Sicherung", "Diazed") or ch.startswith(("GG", "D0", "NH")):
        ia = limits["gg_ia"].get(fmt(In))
        if ia:
            return float(ia), f"gG {fmt(In)} A: Ia(0,4 s) = {ia} A"
    return None, ""


# ---------------------------------------------------------------- Umrechnung und Prüfung
def derive(values: dict, u0: float) -> dict:
    """Ik = U₀ / Zs (und umgekehrt), wenn nur einer der beiden Werte gemessen wurde."""
    out: dict[str, str] = {}
    for z, ik in (("zs", "ik_lpe"), ("zn", "ik_ln")):
        zv = parse_num(values.get(z))[0]
        iv = parse_num(values.get(ik))[0]
        if zv and iv is None:
            out[ik] = fmt(u0 / zv)
        elif iv and zv is None:
            out[z] = fmt(u0 / iv)
    return out


def _res(status: str, limit: str = "", msg: str = "") -> dict:
    return {"status": status, "limit": limit, "msg": msg}


def evaluate(circuit, values: dict, limits: dict, u0: float) -> dict:
    """Je Messwert: ok | fail | info, mit Grenzwert. Gesamtstatus unter „_row“."""
    v = {**values, **derive(values, u0)}
    ev: dict[str, dict] = {}

    for key in ("riso_wo", "riso_w"):
        num, prefix = parse_num(v.get(key))
        if num is not None:
            lim = limits["riso_min"]
            ok = num >= lim or prefix == ">"
            ev[key] = _res("ok" if ok else "fail", f"≥ {fmt(lim)} MΩ")

    num, _ = parse_num(v.get("rpe"))
    if num is not None:
        lim = limits["rpe_max"]
        ev["rpe"] = _res("ok" if num <= lim else "fail", f"≤ {fmt(lim)} Ω")

    zs, zs_prefix = parse_num(v.get("zs"))
    if zs is not None:
        ia, how = trip_current(circuit, limits)
        idn = _residual_ma(circuit, values)
        candidates = []
        if ia:
            zmax = u0 / ia * float(limits["zs_factor"])
            candidates.append((zmax, f"≤ {fmt(zmax)} Ω ({how}" + (
                f", Faktor {fmt(float(limits['zs_factor']))}" if float(limits["zs_factor"]) != 1 else "") + ")"))
        if rcd_protected(circuit) and idn:
            zmax = float(limits["ul_max"]) / (idn / 1000)
            candidates.append((zmax, f"≤ {fmt(zmax)} Ω (RCD {fmt(idn)} mA: UL / IΔn)"))
        if candidates:
            ok = [c for c in candidates if zs <= c[0] and zs_prefix != ">"]
            best = ok[0] if ok else candidates[0]
            ev["zs"] = _res("ok" if ok else "fail", best[1])
            if "ik_lpe" in v:
                ev["ik_lpe"] = _res("ok" if ok else "fail", f"≥ {fmt(u0 / best[0])} A")
        else:
            ev["zs"] = _res("info", "", "Kein Grenzwert: Charakteristik/Nennstrom des Schutzorgans fehlen.")

    idn = _residual_ma(circuit, values)
    imess, _ = parse_num(v.get("rcd_imess"))
    if imess is not None:
        if idn:
            lo, hi = idn * float(limits["rcd_imess_min"]), idn * float(limits["rcd_imess_max"])
            ev["rcd_imess"] = _res("ok" if lo <= imess <= hi else "fail", f"{fmt(lo)} … {fmt(hi)} mA")
        else:
            ev["rcd_imess"] = _res("info", "", "IΔn unbekannt.")
    ta, _ = parse_num(v.get("rcd_ta"))
    if ta is not None:
        lim = float(limits["rcd_ta_max"])
        ev["rcd_ta"] = _res("ok" if ta <= lim else "fail", f"≤ {fmt(lim)} ms")
    ul, _ = parse_num(v.get("rcd_ul"))
    if ul is not None:
        lim = float(limits["ul_max"])
        ev["rcd_ul"] = _res("ok" if ul <= lim else "fail", f"≤ {fmt(lim)} V")
    if v.get("rcd_test") == "nio":
        ev["rcd_test"] = _res("fail", "", "RCD löst nicht aus.")
    if v.get("rotary") == "links":
        ev["rotary"] = _res("fail", "", "Linksdrehfeld")
    if v.get("result") == "nio":
        ev["result"] = _res("fail", "", "Als „nicht in Ordnung“ bewertet.")

    fails = [k for k, r in ev.items() if r["status"] == "fail"]
    measured = any(str(values.get(k) or "").strip() for k in VALUE_FIELDS) or bool(values.get("rcd_test"))
    ev["_row"] = _res("fail" if fails else ("ok" if measured else "empty"), "", ", ".join(fails))
    return ev


def suggested_result(ev: dict) -> str:
    st = ev.get("_row", {}).get("status")
    return {"fail": "nio", "ok": "io"}.get(st, "")


# ---------------------------------------------------------------- Kopf: Besichtigen / Erproben / Potentialausgleich
CHECKS: list[dict] = [
    {"key": "besichtigen", "label": "Besichtigen", "items": [
        ("auswahl_bm", "Auswahl der Betriebsmittel"), ("trenn_schalt", "Trenn- und Schaltgeräte"),
        ("brandabschottung", "Brandabschottungen"), ("gebaeudesystem_b", "Gebäudesystemtechnik"),
        ("kabel", "Kabel, Leitungen, Stromschienen"), ("kennz_stromkreis", "Kennzeichnung Stromkreis, Betriebsmittel"),
        ("kennz_npe", "Kennzeichnung N- und PE-Leiter"), ("leiterverbindungen", "Leiterverbindungen"),
        ("schutz_ueberwachung", "Schutz- und Überwachungseinrichtungen"),
        ("basisschutz", "Basisschutz (Schutz gegen direktes Berühren)"), ("zugaenglichkeit", "Zugänglichkeit"),
        ("schutzpotential", "Schutzpotentialausgleich"), ("zus_potential", "Zusätzlicher örtlicher Potentialausgleich"),
        ("dokumentation", "Dokumentation"),
    ]},
    {"key": "erproben", "label": "Erproben", "items": [
        ("funktion_anlage", "Funktionsprüfung der Anlage"), ("fi_schalter", "FI-Schutzschalter (RCD)"),
        ("funktion_schutz", "Funktion der Schutz-, Sicherheits- und Überwachungseinrichtungen"),
        ("drehrichtung", "Drehrichtungen der Motoren"), ("rechtsdrehfeld", "Rechtsdrehfeld"),
        ("spannungsfall_pruef", "Überprüfung Spannungsfall"), ("gebaeudesystem_e", "Gebäudesystemtechnik"),
    ]},
    {"key": "potentialausgleich", "label": "Durchgängigkeit Potentialausgleich (≤ 1 Ω nachgewiesen)", "kind": "check",
     "items": [
         ("fundamenterder", "Fundamenterder"), ("haupterdungsschiene", "Haupterdungsschiene"),
         ("wasserzwischenzaehler", "Wasserzwischenzähler"), ("hauptwasser", "Hauptwasserleitung"),
         ("hauptschutzleiter", "Hauptschutzleiter"), ("gasinnenleitung", "Gasinnenleitung"),
         ("heizung", "Heizungsanlage"), ("klima", "Klimaanlage"), ("aufzug", "Aufzugsanlage"),
         ("edv", "EDV-Anlage"), ("telefon", "Telefonanlage"), ("blitzschutz", "Blitzschutzanlage"),
         ("antenne", "Antennenanlage/BK"), ("gebaeudekonstruktion", "Gebäudekonstruktion"), ("erdspiess", "Erdspieß"),
     ]},
]
CHECK_KEYS = {sec["key"]: {k for k, _ in sec["items"]} for sec in CHECKS}

STANDARDS = [("vde0100_600", "DIN VDE 0100-600"), ("vde0105_100", "DIN VDE 0105-100"),
             ("dguv_v3", "BGV A3 / DGUV V3"), ("betrsichv", "BetrSichV"), ("echeck", "E-Check")]
REASONS = [("neuanlage", "Neuanlage"), ("erweiterung", "Erweiterung"), ("aenderung", "Änderung"),
           ("instandsetzung", "Instandsetzung"), ("wiederholung", "Wiederholungsprüfung")]

HEADER_TEXT = {
    "kunden_nr": 50, "auftrag_nr": 50, "auftraggeber": 300, "objekt": 500, "objekt_adresse": 300, "anlage": 300, "beginn": 20, "ende": 20,
    "beauftragter": 200, "pruefer": 200, "netz_u": 20, "netzform": 10, "netzbetreiber": 200, "spannungsfall": 20,
    "erdung_re": 20, "naechster_termin": 20, "maengel": 3000, "geraet1_fabrikat": 100, "geraet1_typ": 100,
    "geraet2_fabrikat": 100, "geraet2_typ": 100, "geraet1_id": 36, "geraet2_id": 36,
}
HEADER_BOOL = {"schutzleiter_ok", "ergaenzungsblaetter", "ag_uebernommen", "ag_zustandsbericht"}
HEADER_CHOICE = {
    "anlass": {k for k, _ in REASONS} | {""},
    "ergebnis": {"keine_maengel", "maengel", ""},
    "plakette": {"ja", "nein", ""},
    "konform": {"ja", "nein", ""},
}


def definition() -> dict:
    return {
        "values": {k: {"label": a, "unit": b} for k, (a, b) in VALUE_FIELDS.items()},
        "choices": {k: {"label": a, "options": list(b)} for k, (a, b) in CHOICE_FIELDS.items()},
        "checks": [{"key": s["key"], "label": s["label"], "kind": s.get("kind", "io"),
                    "items": [{"key": k, "label": lab} for k, lab in s["items"]]} for s in CHECKS],
        "standards": [{"key": k, "label": lab} for k, lab in STANDARDS],
        "reasons": [{"key": k, "label": lab} for k, lab in REASONS],
    }


def clean_header(data: dict) -> dict:
    """Kopfdaten prüfen; unbekannte Felder werden ignoriert. Wirft ValueError."""
    out: dict = {}
    for k, v in data.items():
        if k == "naechster_termin":
            from .due import normalize_month

            out[k] = normalize_month(v)  # nur Monat/Jahr: „JJJJ-MM“
        elif k in HEADER_TEXT:
            out[k] = str(v or "").strip()[: HEADER_TEXT[k]]
        elif k in HEADER_BOOL:
            out[k] = bool(v)
        elif k in HEADER_CHOICE:
            if (v or "") not in HEADER_CHOICE[k]:
                raise ValueError(f"Ungültiger Wert für „{k}“.")
            out[k] = v or ""
        elif k == "pruefung_nach":
            allowed = {s for s, _ in STANDARDS}
            out[k] = [s for s in (v or []) if s in allowed]
        elif k == "checks":
            checks = {}
            for sec, items in (v or {}).items():
                if sec not in CHECK_KEYS or not isinstance(items, dict):
                    continue
                kind = next(s.get("kind", "io") for s in CHECKS if s["key"] == sec)
                ok_vals = {"ja", ""} if kind == "check" else {"io", "nio", ""}
                for item, val in items.items():
                    if item in CHECK_KEYS[sec]:
                        if (val or "") not in ok_vals:
                            raise ValueError("Ungültiger Wert in der Checkliste.")
                        checks.setdefault(sec, {})[item] = val or ""
            out[k] = checks
    return out


def merge_header(old: dict, new: dict) -> dict:
    out = {**(old or {})}
    for k, v in new.items():
        if k == "checks":
            merged = {sec: {**(out.get("checks", {}).get(sec, {}))} for sec in CHECK_KEYS}
            for sec, items in v.items():
                merged[sec].update(items)
            out["checks"] = {s: i for s, i in merged.items() if i}
        else:
            out[k] = v
    return out


def header_problems(header: dict) -> list[str]:
    """Hinweise vor dem Abschluss (keine harte Sperre außer Ergebnis/Unterschrift)."""
    probs = []
    for sec in CHECKS:
        if sec.get("kind") == "check":
            continue
        vals = (header.get("checks") or {}).get(sec["key"], {})
        open_ = [lab for k, lab in sec["items"] if not vals.get(k)]
        if open_:
            probs.append(f"{sec['label']}: {len(open_)} Punkt(e) nicht bewertet")
        nio = [lab for k, lab in sec["items"] if vals.get(k) == "nio"]
        if nio:
            probs.append(f"{sec['label']}: nicht in Ordnung – " + ", ".join(nio))
    if not header.get("pruefung_nach"):
        probs.append("„Prüfung nach“ ist nicht angegeben")
    return probs
