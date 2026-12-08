"""Import von ABB-StriePlan-Projekten (``.e-design``, StriePlan 5.x).

Aufbau der Datei (siehe docs/ROADMAP.md): ZIP mit ``xml`` und ``pdc``; ``pdc`` ist ein weiteres ZIP mit der
Projekt-``.ini`` und je Verteiler einer ``.slp`` (Stromlaufplan, MFC-CArchive-Serialisierung).

Der Stromlaufplan wird nicht vollständig deserialisiert. Wir lesen die Symbolsätze, die in jeder Version
gleich aufgebaut sind::

    CString Beschreibung, CString Kennung, CString Norm ("DIN"), CString Kategorie, CString Unterkategorie,
    CString Darstellung, CString Kennbuchstabe, CString Bemessung 1, CString Bemessung 2,
    BYTE, WORD, CString Symboldatei (*.sym), BYTE, 4×INT32 Rechteck, BYTE, CString BMK, …

Die angezeigten Texte eines Symbols (z. B. Querschnitt, Str.-Nr. und Zielbezeichnung bei ``ZIELPOS``)
stehen als CStriText-Objekte unmittelbar davor. Stromkreise ergeben sich aus der Lage der Symbole auf der
Seite: Ein Zielfeld (``ZIELPOS``) gehört zu den Geräten, die horizontal darüber liegen.
"""
from __future__ import annotations

import configparser
import io
import re
import zipfile
from dataclasses import dataclass, field

from .base import (
    ImportedBoard,
    ImportedRow,
    ImportError_,
    ImportResult,
    normalize_label,
    parse_char_current,
    residual_ma,
)

MAX_ENTRIES = 1000
MAX_TOTAL_UNCOMPRESSED = 300 * 1024 * 1024
MAX_MEMBER = 100 * 1024 * 1024

_PRINTABLE = re.compile(rb"^[\x20-\x7e\xa0-\xff]+$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_QMM = re.compile(r"^\d+\s*[x×]\s*\d+(?:[.,]\d+)?(?:\s*(?:mm²?|qmm))?$", re.I)
_NORM = b"\x03DIN"
_STRUCTURAL = {"VP", "ZIELPOS", "TEMPER", "R"}
NEW_PAGE_JUMP = 400  # Rücksprung der x-Koordinate, ab dem eine neue Seite beginnt


def looks_like_strieplan(filename: str, head: bytes) -> bool:
    return filename.lower().endswith(".e-design") and head[:2] == b"PK"


# ---------------------------------------------------------------- ZIP sicher lesen
def _read_zip(data: bytes) -> dict[str, bytes]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ImportError_("Die Datei ist kein gültiges StriePlan-Projekt (kein ZIP-Archiv).") from e
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ImportError_("Das Archiv enthält zu viele Dateien.")
    total = 0
    out: dict[str, bytes] = {}
    for info in infos:
        if info.is_dir():
            continue
        if info.file_size > MAX_MEMBER:
            raise ImportError_("Eine Datei im Archiv ist zu groß.")
        total += info.file_size
        if total > MAX_TOTAL_UNCOMPRESSED:
            raise ImportError_("Das Archiv ist entpackt zu groß.")
        with zf.open(info) as f:
            content = f.read(MAX_MEMBER + 1)
        if len(content) > MAX_MEMBER:
            raise ImportError_("Eine Datei im Archiv ist zu groß.")
        out[info.filename.replace("\\", "/")] = content
    return out


# ---------------------------------------------------------------- .slp lesen
@dataclass
class Symbol:
    offset: int
    desc: str
    code: str
    category: str
    subcategory: str
    representation: str
    letter: str
    rating1: str
    rating2: str
    symfile: str
    rect: tuple[int, int, int, int]
    bmk: str
    texts: list[str] = field(default_factory=list)
    article: list[str] = field(default_factory=list)
    page: int = 0

    @property
    def ucode(self) -> str:
        return self.code.upper()

    @property
    def x0(self) -> int:
        return min(self.rect[0], self.rect[2])

    @property
    def x1(self) -> int:
        return max(self.rect[0], self.rect[2])

    @property
    def y0(self) -> int:
        return min(self.rect[1], self.rect[3])

    @property
    def y1(self) -> int:
        return max(self.rect[1], self.rect[3])


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.d = data

    def cstring(self, p: int) -> tuple[bytes, int]:
        d = self.d
        if p >= len(d):
            raise IndexError
        n = d[p]
        if n == 0xFF:
            n = int.from_bytes(d[p + 1:p + 3], "little")
            p += 2
        if p + 1 + n > len(d):
            raise IndexError
        return d[p + 1:p + 1 + n], p + 1 + n

    def back_cstring(self, end: int, max_len: int) -> int | None:
        """Sucht rückwärts den Beginn eines CStrings, der genau bei ``end`` endet."""
        d = self.d
        for n in range(1, max_len + 1):
            q = end - 1 - n
            if q < 0:
                return None
            if d[q] == n and _PRINTABLE.match(d[q + 1:end]):
                return q
        return None


def _dec(b: bytes) -> str:
    return b.decode("cp1252", errors="replace").strip()


def _texts_in(gap: bytes) -> list[str]:
    """Angezeigte Texte (CStriText) in einem Bereich zwischen zwei Symbolsätzen."""
    out: list[str] = []
    i = 1
    while i < len(gap):
        n = gap[i]
        if 0 < n < 0x80 and n != 0x20 and gap[i - 1] == 0 and i + 1 + n <= len(gap):
            s = gap[i + 1:i + 1 + n]
            if _PRINTABLE.match(s) and not s.startswith(b" "):
                out.append(_dec(s))
                i += 1 + n
                continue
        i += 1
    return out


def parse_slp(data: bytes) -> list[Symbol]:
    r = _Reader(data)
    symbols: list[Symbol] = []
    for m in re.finditer(re.escape(_NORM), data):
        p = m.start()
        try:
            q_code = r.back_cstring(p, 40)
            if q_code is None:
                continue
            q_desc = r.back_cstring(q_code, 200)
            if q_desc is None:
                continue
            code = _dec(data[q_code + 1:p])
            desc = _dec(data[q_desc + 1:q_code])
            pos = p + len(_NORM)
            vals = []
            for _ in range(6):
                s, pos = r.cstring(pos)
                vals.append(_dec(s))
            pos += 3  # BYTE + WORD
            sym, pos = r.cstring(pos)
            if not sym.lower().endswith(b".sym"):
                continue
            pos += 1
            rect = tuple(int.from_bytes(data[pos + 4 * i:pos + 4 * i + 4], "little", signed=True) for i in range(4))
            pos += 17
            bmk, pos = r.cstring(pos)
        except IndexError:
            continue
        symbols.append(Symbol(
            offset=q_desc, desc=desc, code=code, category=vals[0], subcategory=vals[1], representation=vals[2],
            letter=vals[3], rating1=vals[4], rating2=vals[5], symfile=_dec(sym), rect=rect, bmk=_dec(bmk),
        ))
        symbols[-1]._end = pos  # type: ignore[attr-defined]

    # Texte vor jedem Symbol und Artikeldaten danach
    prev_end = 0
    for i, s in enumerate(symbols):
        texts = _texts_in(data[prev_end:s.offset])
        # Alles bis einschließlich der GUID gehört noch zum vorherigen Symbol
        last_uuid = max((k for k, t in enumerate(texts) if _UUID.match(t)), default=-1)
        if i > 0 and last_uuid >= 0:
            first_uuid = next(k for k, t in enumerate(texts) if _UUID.match(t))
            symbols[i - 1].article = [t for t in texts[:first_uuid] if t]
        s.texts = texts[last_uuid + 1:]
        prev_end = s._end  # type: ignore[attr-defined]

    # Seiten: die x-Koordinate springt zu Beginn einer neuen Seite nach links zurück
    page, last_x = 0, None
    for s in symbols:
        if s.ucode == "VP":
            s.page = page
            continue
        if last_x is not None and s.x0 < last_x - NEW_PAGE_JUMP:
            page += 1
        s.page = page
        last_x = s.x0
    return symbols


# ---------------------------------------------------------------- Klassifizierung
@dataclass
class _Dev:
    sym: Symbol
    category: str
    device_type: str
    characteristic: str = ""
    rated_current: str = ""
    poles: str = ""
    rcd_residual_ma: str = ""
    rcd_type: str = ""
    descriptions: list[str] = field(default_factory=list)
    cross_sections: list[str] = field(default_factory=list)
    rcd_ref: str = ""


def _poles(code: str, rcd: bool) -> str:
    m = re.search(r"\d", code)
    if not m:
        return ""
    n = m.group()
    if rcd:
        return {"2": "1+N", "4": "3+N"}.get(n, n)
    return n


def classify(s: Symbol) -> _Dev | None:
    c = s.ucode
    desc = s.desc.lower()
    if c in _STRUCTURAL or c.startswith("AP") or c == "VP":
        return None
    if s.letter.upper() == "X" or (c.startswith("X") and "klemme" in desc):
        if "steckdose" in desc:
            return None
        return _Dev(s, "klemme", "Klemme")
    if "hilfskontakt" in desc or "kontakt" in desc and s.letter.upper() == "K" and "schütz" not in desc:
        return None  # Kontakte gehören zu einem Gerät, sind selbst kein Gerät
    if "SFILS" in c or "rcbo" in desc:
        lsr, _, idn = s.rating1.partition("/")  # „C25/0,03“ oder „B16“ + „0,03“
        ch, a = parse_char_current(lsr)
        return _Dev(s, "schutz", "RCBO", ch, a, _poles(c, True), residual_ma(idn or s.rating2) or "30", "A")
    if c.endswith("SFI") or "fehlerstrom" in desc or "(rcd)" in desc:
        a, _, idn = s.rating1.partition("/")
        _, amp = parse_char_current(a + "A") if a else ("", "")
        return _Dev(s, "schutz", "RCD", "", amp, _poles(c, True), residual_ma(idn or s.rating2), "A")
    if "SLS" in c or "sicherungsautomat" in desc or "leitungsschutz" in desc:
        ch, a = parse_char_current(s.rating1)
        return _Dev(s, "schutz", "LS", ch, a, _poles(c, False))
    if "USP" in c or "überspannung" in desc:
        return _Dev(s, "ueberspannung", "Überspannungsschutz", poles=_poles(c, False))
    if "HSLTS" in c or "HSE" in c or "sicherung" in desc:
        size = s.rating1.strip()
        _, a = parse_char_current(s.rating2) if s.rating2 else ("", "")
        if not a and re.search(r"\d\s*A$", size, re.I):  # „35A“ ohne Baugröße
            _, a = parse_char_current(size)
        kind = "NH" if size.upper().startswith("NH") else "D0" if size.upper().startswith("D0") else "Sonstiges"
        if "lasttrenn" in desc and kind == "Sonstiges":
            kind = "Lasttrennschalter"
        return _Dev(s, "schutz", kind, size if kind in ("NH", "D0") else "", a, _poles(c, False))
    if "HLAS" in c or "lastschalter" in desc or "hauptschalter" in desc or "lasttrenn" in desc:
        _, a = parse_char_current(s.rating1)
        kind = "Hauptschalter" if "haupt" in (s.category + desc).lower() else "Lasttrennschalter"
        return _Dev(s, "schalter", kind, "", a, _poles(c, False))
    if "schütz" in desc:
        return _Dev(s, "schalter", "Schütz", poles=_poles(c, False))
    if "schaltuhr" in desc or "zeitsch" in desc or "treppenlicht" in desc:
        return _Dev(s, "schalter", "Schaltuhr")
    if "leuchtmelder" in desc or "meldeleuchte" in desc or s.letter.upper() == "H":
        return _Dev(s, "melde", "Sonstiges")
    if "taster" in desc or "druckschalter" in desc or s.category.lower().startswith("bedien"):
        return _Dev(s, "taster", "Sonstiges")
    if s.category.lower().startswith("schutz"):
        return _Dev(s, "schutz", "Sonstiges")
    return None


def _zielpos_fields(texts: list[str]) -> tuple[str, str, str]:
    """Texte eines Zielfelds → (Querschnitt, Str.-Nr., Zielbezeichnung)."""
    t = [x for x in texts if x and not _UUID.match(x)]
    qmm = ""
    if t and _QMM.match(t[0]):
        qmm = t.pop(0).replace(" ", "")
    nr = t.pop(0) if t else ""
    return qmm, nr, " ".join(t).strip()


def _ap_label(s: Symbol) -> str:
    """Beschriftung eines Anschlusspunkts, z. B. „FI1“ (ohne Seitenverweis „S. 1/1“)."""
    labels = [t for t in s.texts if t and not t.startswith("S.") and t != s.bmk]
    return labels[-1] if labels else ""


def build_board(key: str, name: str, symbols: list[Symbol], meta: dict | None = None) -> ImportedBoard:
    board = ImportedBoard(key=key, name=name, meta=meta or {})
    pages: dict[int, list[Symbol]] = {}
    for s in symbols:
        pages.setdefault(s.page, []).append(s)

    devices: list[_Dev] = []
    page_feed: dict[int, str] = {}
    for page, syms in pages.items():
        page_devs: list[_Dev] = []
        for s in syms:
            if s.ucode.startswith("AP") and not page_devs and page not in page_feed:
                page_feed[page] = _ap_label(s)  # Einspeisung der Seite (von einem FI auf einer anderen Seite)
                continue
            dev = classify(s)
            if dev:
                page_devs.append(dev)
        # Zielfelder den Geräten darüber zuordnen
        for z in (s for s in syms if s.ucode == "ZIELPOS"):
            qmm, _nr, target = _zielpos_fields(z.texts)
            above = [d for d in page_devs if d.category != "klemme" and d.sym.x1 > z.x0 and d.sym.x0 < z.x1
                     and d.sym.y0 <= z.y0]
            for d in above:
                if target and target not in d.descriptions:
                    d.descriptions.append(target)
                if qmm and qmm not in d.cross_sections:
                    d.cross_sections.append(qmm)
        # vorgeschalteter FI auf derselben Seite (liegt horizontal überlappend darüber)
        rcds = [d for d in page_devs if d.device_type == "RCD"]
        for d in page_devs:
            if d.device_type in ("RCD", "RCBO") or d.category == "klemme":
                continue
            up = [r for r in rcds if r.sym.x1 > d.sym.x0 and r.sym.x0 < d.sym.x1 and r.sym.y1 <= d.sym.y0]
            if up:
                d.rcd_ref = up[-1].sym.bmk
        devices.extend(page_devs)

    # Folgeseiten ohne eigenen Anschlusspunkt setzen den Abschnitt der vorherigen Seite fort
    last = ""
    for page in sorted(pages):
        if page in page_feed and page_feed[page]:
            last = page_feed[page]
        elif last:
            page_feed[page] = last

    # FI-Bezeichnungen der Seiten-Einspeisung auf die BMK des FI abbilden („FI1“ → „FI/1“)
    rcd_by_norm = {normalize_label(d.sym.bmk): d.sym.bmk for d in devices if d.device_type == "RCD" and d.sym.bmk}
    for page, label in page_feed.items():
        page_feed[page] = rcd_by_norm.get(normalize_label(label), label)
    for d in devices:
        if not d.rcd_ref and d.device_type not in ("RCD", "RCBO") and d.category != "klemme":
            feed = page_feed.get(d.sym.page, "")
            if normalize_label(feed) in rcd_by_norm or feed.upper().startswith("FI"):
                d.rcd_ref = feed

    # Reihen: Abschnitte des Stromlaufplans nach Einspeisung
    seen_keys: dict[str, int] = {}
    for d in devices:
        feed = page_feed.get(d.sym.page, "")
        rail = feed or "Einspeisung"
        if rail not in board.rails:
            board.rails.append(rail)
        base = d.sym.bmk or f"{d.sym.code}"
        n = seen_keys.get(base, 0)
        seen_keys[base] = n + 1
        source_key = base if n == 0 else f"{base}#{n + 1}"
        board.rows.append(ImportedRow(
            source_key=source_key,
            rail=rail,
            category=d.category,
            bmk=d.sym.bmk,
            rcd_ref=d.rcd_ref,
            description=" / ".join(d.descriptions),
            device_type=d.device_type,
            characteristic=d.characteristic,
            rated_current=d.rated_current,
            poles=d.poles,
            rcd_residual_ma=d.rcd_residual_ma,
            rcd_type=d.rcd_type,
            cable_cross_section=d.cross_sections[0] if d.cross_sections else "",
            raw={
                "kennung": d.sym.code, "beschreibung": d.sym.desc, "bemessung": [d.sym.rating1, d.sym.rating2],
                "seite": d.sym.page + 1, "artikel": d.sym.article[:4],
            },
        ))
    if not board.rows:
        board.warnings.append("Im Stromlaufplan wurden keine Geräte erkannt.")
    return board


# ---------------------------------------------------------------- Projekt
def _read_ini(raw: bytes) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str  # Groß-/Kleinschreibung der Schlüssel erhalten
    text = raw.decode("cp1252", errors="replace")
    try:
        cp.read_string(text)
    except configparser.Error as e:
        raise ImportError_("Die Projektdatei (.ini) des StriePlan-Projekts ist beschädigt.") from e
    return cp


def parse_strieplan(data: bytes) -> ImportResult:
    outer = _read_zip(data)
    pdc = outer.get("pdc")
    if pdc is None:
        raise ImportError_("Die Datei enthält keine StriePlan-Projektdaten (pdc fehlt).")
    inner = _read_zip(pdc)
    ini_name = next((n for n in inner if n.lower().endswith(".ini")), None)
    if not ini_name:
        raise ImportError_("Die StriePlan-Projektdatei (.ini) fehlt.")
    cp = _read_ini(inner[ini_name])
    prj = dict(cp["PROJECT"]) if cp.has_section("PROJECT") else {}
    names = [n.strip() for n in prj.get("SwitchBoards", "").split(",") if n.strip()]
    slps = {n: c for n, c in inner.items() if n.lower().endswith(".slp")}
    if not names:  # Fallback: Verteiler aus den Dateinamen
        stem = ini_name.rsplit("/", 1)[-1][:-4]
        names = [n.rsplit("/", 1)[-1][len(stem) + 1:-4] for n in slps if n.rsplit("/", 1)[-1].startswith(stem + "_")]

    result = ImportResult(
        source="strieplan",
        boards=[],
        project={
            "name": prj.get("PrjName", ""),
            "number": prj.get("PrjNumber", ""),
            "date": prj.get("PrjDate", ""),
            "customer": prj.get("Cust_Company", ""),
            "customer_street": prj.get("Cust_Street", ""),
            "customer_zip": prj.get("Cust_PostCode", ""),
            "customer_city": prj.get("Cust_Town", ""),
        },
    )
    for name in names:
        slp = next((c for n, c in slps.items() if n.rsplit("/", 1)[-1].lower().endswith(f"_{name}.slp".lower())), None)
        sect = dict(cp[name]) if cp.has_section(name) else {}
        meta = {
            "description": sect.get("SB_Description", ""),
            "diagram": sect.get("SB_DiagramNum", ""),
            "place": sect.get("SB_Place", ""),
            "net_type": sect.get("SB_NetType", ""),
            "current": sect.get("SB_Current", ""),
        }
        if slp is None:
            b = ImportedBoard(key=name, name=name, meta=meta)
            b.warnings.append("Zu diesem Verteiler ist kein Stromlaufplan enthalten.")
            result.boards.append(b)
            continue
        result.boards.append(build_board(name, name, parse_slp(slp), meta))
    if not result.boards:
        raise ImportError_("In der Datei wurden keine Verteiler gefunden.")
    return result
