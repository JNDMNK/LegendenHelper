"""Erzeugt synthetische StriePlan-Projekte (``.e-design``) für Tests.

Die Binärstruktur der Symbolsätze entspricht der echter StriePlan-5.x-Dateien (siehe app/importers/strieplan.py),
die Inhalte sind frei erfunden. So lassen sich Import und Re-Import testen, ohne Kundendateien einzuchecken.
"""
from __future__ import annotations

import io
import uuid
import zipfile
from dataclasses import dataclass, field


def _cstr(s: str) -> bytes:
    b = s.encode("cp1252")
    if len(b) >= 0xFF:
        return b"\xff" + len(b).to_bytes(2, "little") + b
    return bytes([len(b)]) + b


def _i32(n: int) -> bytes:
    return int(n).to_bytes(4, "little", signed=True)


def _text(t: str, x: int, y: int) -> bytes:
    """CStriText: Text, Position, Schriftattribute, LOGFONT mit 32-Byte-Schriftname."""
    return (b"\x00" * 8 + _cstr(t) + _i32(x) + _i32(y) + b"\x21\x00\x00\x00\x31\x00\x00\x00\x01\x00\x01\x00"
            + b"\x01\x00\x00\x00\x00\x00\x2e\x00\x00\x00\x7c\xfc\x00\x00\x2c\x01\x00\x00\x00\x01\x03\x02\x01"
            + b"\x20" + b"Arial".ljust(32, b"\x00") + b"\x00" * 24)


@dataclass
class Sym:
    code: str
    desc: str
    x: int
    y: int
    w: int = 100
    h: int = 100
    bmk: str = ""
    r1: str = ""
    r2: str = ""
    cat: str = ""
    sub: str = ""
    letter: str = ""
    texts: list[str] = field(default_factory=list)
    article: tuple[str, str, str] = ("", "", "")

    def encode(self) -> bytes:
        out = bytearray()
        for i, t in enumerate(self.texts):
            out += _text(t, self.x, self.y - 40 * (i + 1))
        out += b"\x00\x00\x00\x40\x06\x5e\x01"
        for s in (self.desc, self.code, "DIN", self.cat, self.sub, "Schaltplan, 3-polig", self.letter, self.r1, self.r2):
            out += _cstr(s)
        out += b"\x02\xcd\x00" + _cstr(self.code.upper() + ".sym") + b"\x00"
        out += _i32(self.x) + _i32(self.y) + _i32(self.x + self.w) + _i32(self.y + self.h)
        out += b"\x01" + _cstr(self.bmk)
        out += b"\x00" * 44 + b"\x0a\x00\x00\x00" + b"\xff" * 12 + b"\x00" * 16
        for a in self.article:
            out += _cstr(a) if a else b"\x00"
        out += b"\x00" * 22 + _cstr(str(uuid.uuid4())) + b"\x00" * 40
        return bytes(out)


# ---------------------------------------------------------------- Bausteine
def mainswitch(x: int, bmk: str, amps: str) -> Sym:
    return Sym("Q4HLASD", "Lastschalter 4 pol. Drehgriff", x, 850, w=250, bmk=bmk, r1=f"{amps}A", cat="Hauptschalter",
               sub="Lastschalter", letter="Q", texts=[bmk, f"{amps}A"])


def nh(x: int, bmk: str, size: str, amps: str) -> Sym:
    return Sym("Q3HSLTS", "Sicherungslasttrennschalter 3 pol.", x, 350, bmk=bmk, r1=size, r2=f"{amps}A" if amps else "",
               cat="Schutzeinrichtungen", sub="Sicherungsschalter", letter="Q", texts=[bmk, size])


def rcd(x: int, bmk: str, amps: str = "40", idn: str = "0,03", poles: int = 4) -> Sym:
    return Sym(f"Q{poles}SFI", f"FI-Schalter {poles} pol. (RCD)", x, 750, w=220, bmk=bmk, r1=f"{amps}/{idn}",
               cat="Schutzeinrichtungen", sub="Fehlerstrom-Schutzschalter", letter="Q", texts=[bmk, f"{amps}/{idn}"],
               article=(f"F20{poles} A-{amps}/{idn}", "2CSF000000R0000", "Musterhersteller"))


def mcb(x: int, bmk: str, rating: str, poles: int = 1) -> Sym:
    return Sym(f"F{poles}SLS", f"Sicherungsautomat {poles} pol.", x, 400, w=50 if poles == 1 else 150, bmk=bmk,
               r1=rating, cat="Schutzeinrichtungen", sub="Sicherungsautomaten", letter="F", texts=[rating, bmk],
               article=(f"S20{poles}-{rating}", "2CDS000000R0000", "Musterhersteller"))


def rcbo(x: int, bmk: str, rating: str, idn: str = "0,03") -> Sym:
    return Sym("Q2SFILS", "FI-Schalter 2 pol. mit Sicherungsautomat (RCBO)", x, 400, w=60, bmk=bmk, r1=rating, r2=idn,
               cat="Schutzeinrichtungen", sub="Fehlerstrom-Schutzschalter", letter="F", texts=[bmk, rating])


def spd(x: int) -> Sym:
    return Sym("F1USPA", "Überspannungsableiter 1 pol.", x, 950, w=20, letter="F", texts=["1", "2"])


def terminal(x: int, bmk: str) -> Sym:
    return Sym("XR", "Reihenklemme", x, 1400, w=50, bmk=bmk, letter="X", texts=[bmk.split("/")[-1]])


def target(x: int, nr: str, label: str = "", qmm: str = "") -> Sym:
    texts = ([qmm] if qmm else []) + [nr] + ([label] if label else [])
    return Sym("zielpos", "Zielbeschriftungsabfrage", x - 4, 1600, w=104, h=500, letter="O", texts=texts)


def ap(x: int, label: str, ref: str) -> Sym:
    return Sym("AP1", "Anschlußpunkt", x, 1100, w=80, bmk=ref, letter="J", texts=[label, ref])


def vp(x: int) -> Sym:
    return Sym("vp", "Logischerverbindungspunkt", x, 1025, w=50, h=50)


# ---------------------------------------------------------------- Dateien
def slp(pages: list[list[Sym]]) -> bytes:
    out = bytearray(b"\x00\x00\xff\xff\x01\x00\x05\x00CPage\xff\xff\x01\x00\x08\x00CSchiene" + b"\x00" * 64)
    for page in pages:
        out += b"\x00" * 32
        for s in page:
            out += s.encode()
    return bytes(out)


def ini(project: dict, boards: list[str]) -> bytes:
    lines = []
    for b in boards:
        lines += [f"[{b}]", "SB_ProjectMode=0", f"SB_Description={b}", f"SB_DiagramNum=T_{b}", "SB_Place=", ""]
    lines += ["[PROJECT]", f"PrjName={project.get('name', 'Testprojekt')}", f"PrjNumber={project.get('number', '000001')}",
              "PrjDate=01.01.2026", f"Cust_Company={project.get('customer', 'Testkunde GmbH')}",
              "Cust_Street=Teststraße 1", "Cust_PostCode=12345", "Cust_Town=Teststadt",
              "SwitchBoards=" + ",".join(boards) + ",", ""]
    return "\r\n".join(lines).encode("cp1252")


def e_design(boards: dict[str, list[list[Sym]]], project: dict | None = None, stem: str = "000001_Test") -> bytes:
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{stem}.ini", ini(project or {}, list(boards)))
        z.writestr(f"{stem}.str", b"\x00" * 64)
        for name, pages in boards.items():
            z.writestr(f"{stem}_{name}.slp", slp(pages))
            z.writestr(f"{stem}_{name}.cad", b"\x00" * 64)
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xml", b'<?xml version="1.0"?><ABB_LP_Design_SW version="2.0"/>')
        z.writestr("pdc", inner.getvalue())
    return outer.getvalue()


# ---------------------------------------------------------------- Beispielprojekt
def sample_board(variant: int = 1) -> list[list[Sym]]:
    """UV mit Hauptschalter, Überspannungsschutz, 2 FI und je einer Seite mit LS. ``variant=2`` simuliert eine
    geänderte Planung (Bezeichnung geändert, ein Stromkreis entfernt, einer neu, Absicherung geändert)."""
    p1 = [
        mainswitch(300, "-Q1", "63"), terminal(375, "X0/L1"), target(450, "0", "Einspeisung", "5x16"),
        spd(840), spd(940), spd(1040), target(1046, "0", "Überspannungsschutz"),
        rcd(1530, "FI1"), vp(1575), ap(1610, "FI1", "S. 2/0"), target(1596, "1", "FI-Kreis 1"),
        rcd(1980, "FI2"), ap(2060, "FI2", "S. 3/0"), target(2046, "2", "FI-Kreis 2"),
        rcbo(2400, "-F20", "B16"), target(2400, "20", "Außensteckdose" if variant == 1 else "Außensteckdose Terrasse", "3x2,5"),
    ]
    p2 = [ap(410, "FI1", "S. 1/1"),
          mcb(800, "-F1", "B16"), terminal(825, "X1/1"), target(796, "1", "Licht Flur", "3x1,5"),
          mcb(1250, "-F2", "B16"), terminal(1275, "X1/2"), target(1246, "2", "Steckdosen Küche", "3x2,5"),
          mcb(1700, "-F3", "C16" if variant == 2 else "B16", 3), target(1696, "3", "Herd", "5x2,5")]
    p3 = [ap(410, "FI2", "S. 1/2"),
          mcb(800, "-F4", "B16"), target(796, "4", "Bad", "3x2,5")]
    if variant == 1:
        p3.append(mcb(1250, "-F5", "B10"))
        p3.append(target(1246, "5", "Reserve", "3x1,5"))
    else:
        p3.append(mcb(1700, "-F6", "B16"))
        p3.append(target(1696, "6", "Wallbox Steuerung", "3x1,5"))
    return [p1, p2, p3]


def sample_project(variant: int = 1) -> bytes:
    return e_design({"UV-EG": sample_board(variant), "UV-OG": [[rcd(500, "FI1"), target(500, "1", "FI OG")],
                                                               [ap(410, "FI1", "S. 1/1"), mcb(800, "-F1", "B16"),
                                                                target(796, "1", "Licht OG", "3x1,5")]]})
