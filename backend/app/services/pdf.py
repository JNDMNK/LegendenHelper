"""PDF-Export im Layout der Firmenvorlagen: Legende (Verteilungsbeschriftung) und Prüfprotokoll.

Gezeichnet wird mit ReportLab direkt auf A4 (Koordinaten in mm, von oben gemessen), damit Raster, Zeilenzahl je
Blatt (Legende 22/30, Protokoll 10/32) und Spalten exakt der Vorlage entsprechen. Kein Browser nötig – wenig RAM.
"""
from __future__ import annotations

import base64
import io
import math
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

PAGE_W, PAGE_H = A4
LEGEND_FIRST, LEGEND_NEXT = 22, 30
PROTO_FIRST, PROTO_NEXT = 10, 32

# ---------------------------------------------------------------- Schriften
_FONT_DIRS = ["/usr/share/fonts/truetype", "/usr/share/fonts", "/usr/local/share/fonts"]
_CANDIDATES = {
    "legend": [("crosextra/Carlito-Regular.ttf", "crosextra/Carlito-Bold.ttf")],
    "proto": [("liberation/LiberationSans-Regular.ttf", "liberation/LiberationSans-Bold.ttf")],
    "fallback": [("dejavu/DejaVuSans.ttf", "dejavu/DejaVuSans-Bold.ttf")],
}
_registered: dict[str, tuple[str, str]] = {}


def _find(rel: str) -> Path | None:
    for d in _FONT_DIRS:
        p = Path(d) / rel
        if p.exists():
            return p
    name = Path(rel).name
    for d in _FONT_DIRS:
        hits = list(Path(d).rglob(name)) if Path(d).exists() else []
        if hits:
            return hits[0]
    return None


def fonts(kind: str) -> tuple[str, str]:
    """(normal, fett) – Carlito für die Legende, Liberation Sans fürs Protokoll, sonst DejaVu, sonst Helvetica."""
    if kind in _registered:
        return _registered[kind]
    for key in (kind, "fallback"):
        for reg, bold in _CANDIDATES[key]:
            r, b = _find(reg), _find(bold)
            if r and b:
                n, nb = f"LH-{key}", f"LH-{key}-Bold"
                if n not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(n, str(r)))
                    pdfmetrics.registerFont(TTFont(nb, str(b)))
                _registered[kind] = (n, nb)
                return n, nb
    _registered[kind] = ("Helvetica", "Helvetica-Bold")
    return _registered[kind]


# ---------------------------------------------------------------- Zeichenhilfen
class Sheet:
    def __init__(self, c: canvas.Canvas, kind: str):
        self.c = c
        self.font, self.bold = fonts(kind)

    @staticmethod
    def Y(y: float) -> float:
        return PAGE_H - y * mm

    def line(self, x0, y0, x1, y1, w=0.5):
        self.c.setLineWidth(w)
        self.c.line(x0 * mm, self.Y(y0), x1 * mm, self.Y(y1))

    def h(self, x0, x1, y, w=0.5):
        self.line(x0, y, x1, y, w)

    def v(self, x, y0, y1, w=0.5):
        self.line(x, y0, x, y1, w)

    def rect(self, x0, y0, x1, y1, w=1.2):
        self.c.setLineWidth(w)
        self.c.rect(x0 * mm, self.Y(y1), (x1 - x0) * mm, (y1 - y0) * mm)

    def text(self, x, y, s, size=8.0, bold=False, align="left", maxw: float | None = None, min_size=4.5):
        """Text mit Grundlinie bei y (mm). Wird verkleinert, bis er in maxw (mm) passt."""
        s = "" if s is None else str(s)
        if not s:
            return
        font = self.bold if bold else self.font
        if maxw:
            while size > min_size and pdfmetrics.stringWidth(s, font, size) > maxw * mm:
                size -= 0.25
            while len(s) > 1 and pdfmetrics.stringWidth(s, font, size) > maxw * mm:
                s = s[:-2] + "…"
        self.c.setFont(font, size)
        if align == "center":
            self.c.drawCentredString(x * mm, self.Y(y), s)
        elif align == "right":
            self.c.drawRightString(x * mm, self.Y(y), s)
        else:
            self.c.drawString(x * mm, self.Y(y), s)

    def cell(self, x0, x1, y0, y1, s, size=8.0, bold=False, align="left", pad=1.0):
        """Text vertikal zentriert in einer Zelle."""
        base = (y0 + y1) / 2 + size * 0.352 * 0.35
        x = {"left": x0 + pad, "center": (x0 + x1) / 2, "right": x1 - pad}[align]
        self.text(x, base, s, size, bold, align, maxw=(x1 - x0) - 2 * pad)

    def wrap(self, x, y, s, size, maxw, lines=2, bold=False, leading=1.15):
        """Einfacher Zeilenumbruch (max. ``lines`` Zeilen)."""
        font = self.bold if bold else self.font
        words, out, cur = str(s or "").split(), [], ""
        for w in words:
            t = f"{cur} {w}".strip()
            if pdfmetrics.stringWidth(t, font, size) <= maxw * mm or not cur:
                cur = t
            else:
                out.append(cur)
                cur = w
        if cur:
            out.append(cur)
        if len(out) > lines:
            out = out[: lines - 1] + [" ".join(out[lines - 1:])]
        for i, ln in enumerate(out):
            self.text(x, y + i * size * 0.352 * leading, ln, size, bold, maxw=maxw)

    def box(self, x, y, checked=False, s=3.0):
        """Ankreuzkästchen, (x, y) = linke obere Ecke in mm."""
        self.c.setLineWidth(0.6)
        self.c.rect(x * mm, self.Y(y + s), s * mm, s * mm)
        if checked:
            self.c.setLineWidth(0.9)
            self.c.line((x + 0.5) * mm, self.Y(y + 0.5), (x + s - 0.5) * mm, self.Y(y + s - 0.5))
            self.c.line((x + 0.5) * mm, self.Y(y + s - 0.5), (x + s - 0.5) * mm, self.Y(y + 0.5))

    def image(self, data: bytes | None, x0, y0, x1, y1, align="right"):
        if not data:
            return False
        try:
            img = ImageReader(io.BytesIO(data))
            iw, ih = img.getSize()
        except Exception:  # noqa: BLE001 – kaputtes Bild nicht den Export abbrechen lassen
            return False
        bw, bh = (x1 - x0) * mm, (y1 - y0) * mm
        scale = min(bw / iw, bh / ih)
        w, h = iw * scale, ih * scale
        x = x0 * mm + {"left": 0, "center": (bw - w) / 2, "right": bw - w}[align]
        y = self.Y(y1) + (bh - h) / 2
        self.c.drawImage(img, x, y, w, h, mask="auto")
        return True


def month_year(v: str | None) -> str:
    """„2030-03“ (auch „2030-03-15“) → „03/2030“."""
    v = str(v or "").strip()
    if len(v) >= 7 and v[4] == "-" and v[:4].isdigit() and v[5:7].isdigit():
        return f"{v[5:7]}/{v[:4]}"
    return v


def _ddmmyyyy(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return date.fromisoformat(str(iso)[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return str(iso)


def data_url_bytes(url: str | None) -> bytes | None:
    if not url or "," not in url:
        return None
    try:
        return base64.b64decode(url.split(",", 1)[1])
    except ValueError:
        return None


# ---------------------------------------------------------------- Daten
@dataclass
class CompanyInfo:
    name: str
    street: str = ""
    zip_city: str = ""
    logo: bytes | None = None


@dataclass
class LegendData:
    company: CompanyInfo
    objekt: str
    objekt_adresse: list[str]
    ag: str
    ag_adresse: list[str]
    uv: str
    proj_nr: str
    zaehler_nr: str
    zaehlerstand: str
    standort: str
    raum: str
    monteur: str
    datum: str
    bemerkung: str
    rows: list[dict] = field(default_factory=list)  # fi, f, bez, pol, typ, max_a


def _logo_or_name(s: Sheet, co: CompanyInfo, x0, y0, x1, y1):
    # knapper Rand, damit das Logo die Fläche möglichst ausfüllt
    if not s.image(co.logo, x0 + 0.7, y0 + 0.7, x1 - 0.7, y1 - 0.7):
        s.cell(x0, x1, y0, y1, co.name, 13, bold=True, align="right", pad=2)


# ---------------------------------------------------------------- Legende
_LX0, _LX1 = 17.8, 184.4
_LC = [17.8, 35.3, 53.5, 135.9, 148.8, 163.2, 184.4]  # FI | F | Bezeichnung | pol. | Typ | max. A


def _legend_table(s: Sheet, key_y: float, head_y: float, top_rows: float, n_rows: int, rows: list[dict]):
    # Kurzzeichen
    s.h(_LX0, _LX1, key_y, 0.8)
    mid = (key_y + head_y) / 2
    s.h(_LX0, _LX1, mid, 0.4)
    s.v(53.5, key_y, head_y, 0.4)
    s.v(135.9, key_y, head_y, 0.4)
    for x, y, t in [(18.3, key_y, "Q  =  Hauptschalter"), (18.3, mid, "S  =  Schalter"),
                    (54.0, key_y, "FI  =  Fehlerstromschutzschalter"),
                    (54.0, mid, "F  =  Sicherung (Leitungsschutzschalter)"),
                    (136.4, key_y, "K  =  Schütz, Relais"), (136.4, mid, "t  =  Schaltuhr, Zeitrelais")]:
        s.cell(x - 0.5, x + 80, y, y + (head_y - key_y) / 2, t, 9, pad=0.5)
    # Spaltenkopf
    s.h(_LX0, _LX1, head_y, 1.0)
    for (a, b), t in zip(zip(_LC, _LC[1:]), ["FI", "F", "Bezeichnung", "pol.", "Typ", "max. A"]):
        s.cell(a, b, head_y, top_rows, t, 11, bold=True, align="center")
    s.h(_LX0, _LX1, top_rows, 1.0)
    rh = (273.7 - top_rows) / n_rows if n_rows == LEGEND_FIRST else (274.6 - top_rows) / n_rows
    for i in range(n_rows):
        y0 = top_rows + i * rh
        if i:
            s.h(_LX0, _LX1, y0, 0.4)
        if i < len(rows):
            r = rows[i]
            s.cell(_LC[0], _LC[1], y0, y0 + rh, r.get("fi", ""), 9, align="center")
            s.cell(_LC[1], _LC[2], y0, y0 + rh, r.get("f", ""), 9, bold=True, align="center")
            s.cell(_LC[2], _LC[3], y0, y0 + rh, r.get("bez", ""), 9)
            s.cell(_LC[3], _LC[4], y0, y0 + rh, r.get("pol", ""), 9, align="center")
            s.cell(_LC[4], _LC[5], y0, y0 + rh, r.get("typ", ""), 9, align="center")
            s.cell(_LC[5], _LC[6], y0, y0 + rh, r.get("max_a", ""), 9, align="center")
    bottom = top_rows + n_rows * rh
    for x in _LC[1:-1]:
        s.v(x, head_y, bottom, 0.5)
    return bottom


def _legend_first(s: Sheet, d: LegendData, page: int, total: int, rows: list[dict]):
    top, bottom = 18.9, 273.7
    # Titelzeile
    s.h(_LX0, _LX1, 40.6, 1.0)
    s.text(19.5, 32.5, "L E G E N D E", 15, bold=True)
    s.text(90.5, 31.5, "Verteilungsbeschriftung", 9, bold=True)
    _logo_or_name(s, d.company, 124, top, _LX1, 40.6)  # links davon endet „Verteilungsbeschriftung“ (≈ 122 mm)
    # Objekt / AG
    for y in (48.9, 56.5):
        s.h(_LX0, 112.8, y, 0.4)
    s.v(35.3, 40.6, 63.7, 0.5)
    s.v(90.0, 40.6, 94.2, 1.0)
    s.v(112.8, 40.6, 63.7, 0.5)
    s.text(18.5, 46.6, "Objekt:", 11, bold=True)
    s.text(18.5, 54.0, "Adresse:", 8.5, bold=True)
    s.cell(35.3, 90.0, 40.6, 48.9, d.objekt, 9.5)
    for i, ln in enumerate(d.objekt_adresse[:2]):
        s.cell(35.3, 90.0, 48.9 + i * 7.6, 56.5 + i * 7.2, ln, 9)
    s.text(90.7, 46.6, "AG:", 11, bold=True)
    s.text(90.7, 54.0, "Adresse:", 8.5, bold=True)
    s.cell(112.8, _LX1, 40.6, 48.9, d.ag, 9.5)
    for i, ln in enumerate(d.ag_adresse[:2]):
        s.cell(112.8, _LX1, 48.9 + i * 7.6, 56.5 + i * 7.2, ln, 9)
    # HV/UV, Proj.-Nr., Zähler
    s.h(_LX0, _LX1, 63.7, 1.0)
    s.h(35.3, 90.0, 71.6, 0.4)
    s.v(35.3, 63.7, 94.2, 0.5)
    s.v(135.9, 63.7, 94.2, 0.5)
    s.text(18.5, 69.0, "HV / UV :", 8.5, bold=True)
    s.text(18.5, 76.6, "Proj.-Nr :", 8.5, bold=True)
    s.cell(35.3, 90.0, 63.7, 71.6, d.uv, 10, bold=True)
    s.cell(35.3, 90.0, 71.6, 78.9, d.proj_nr, 9.5)
    s.text(90.7, 69.8, "Zähler-Nr.:", 8.5, bold=True)
    s.cell(90.0, 135.9, 71.6, 78.9, d.zaehler_nr, 9.5)
    s.text(136.6, 69.8, "Zählerstand:", 8.5, bold=True)
    s.cell(135.9, _LX1, 71.6, 78.9, d.zaehlerstand, 9.5)
    # Standort / Monteur / Blatt / Datum
    s.h(_LX0, _LX1, 78.9, 1.0)
    s.h(35.3, 90.0, 86.8, 0.4)
    s.h(135.9, 163.2, 86.8, 0.4)
    s.v(148.8, 86.8, 94.2, 0.4)
    s.v(163.2, 78.9, 94.2, 0.5)
    s.text(18.5, 84.6, "Standort:", 8.5, bold=True)
    s.text(18.5, 92.2, "Raum:", 8.5, bold=True)
    s.cell(35.3, 90.0, 78.9, 86.8, d.standort, 9.5)
    s.cell(35.3, 90.0, 86.8, 94.2, d.raum, 9.5)
    s.text(90.7, 84.6, "Monteur:", 8.5, bold=True)
    s.cell(90.0, 135.9, 86.8, 94.2, d.monteur, 9.5)
    s.cell(135.9, 163.2, 78.9, 86.8, "Blatt / Ges.:", 8.5, bold=True, align="center")
    s.cell(135.9, 148.8, 86.8, 94.2, str(page), 12, align="center")
    s.cell(148.8, 163.2, 86.8, 94.2, str(total), 12, align="center")
    s.text(163.9, 84.6, "Datum:", 8.5, bold=True)
    s.cell(163.2, _LX1, 86.8, 94.2, d.datum, 9)
    # Zusatzbemerkung
    s.h(_LX0, _LX1, 94.2, 1.0)
    s.h(_LX0, _LX1, 102.0, 0.4)
    s.text(18.5, 99.6, "Zusatzbemerkung:", 8.5)
    s.cell(_LX0, _LX1, 102.0, 109.6, d.bemerkung.replace("\n", " "), 9)
    _legend_table(s, 109.6, 120.0, 126.7, LEGEND_FIRST, rows)
    s.rect(_LX0, top, _LX1, bottom, 1.6)


def _legend_next(s: Sheet, d: LegendData, page: int, total: int, rows: list[dict]):
    top, bottom = 18.9, 274.6
    s.v(137.1, top, 54.7, 1.0)
    s.h(_LX0, 137.1, 26.1, 0.4)
    s.h(_LX0, 137.1, 33.0, 0.4)
    s.text(18.5, 24.0, "Zusatzbemerkung:", 8.5, bold=True)
    s.wrap(18.5, 30.8, d.bemerkung.replace("\n", " "), 9, 117, lines=2)
    _logo_or_name(s, d.company, 137.1, top, _LX1, 39.7)
    s.h(_LX0, _LX1, 39.7, 1.0)
    s.v(71.8, 39.7, 54.7, 0.5)
    s.v(164.3, 39.7, 54.7, 0.5)
    s.h(137.1, 164.3, 46.6, 0.4)
    s.v(149.3, 46.6, 54.7, 0.4)
    s.text(18.5, 44.5, "UV / HV:", 8.5, bold=True)
    s.cell(17.8, 71.8, 46.0, 54.7, d.uv, 10, bold=True)
    s.text(72.5, 44.5, "Monteur:", 8.5, bold=True)
    s.cell(71.8, 137.1, 46.0, 54.7, d.monteur, 9.5)
    s.cell(137.1, 164.3, 39.7, 46.6, "Blatt / Ges.:", 8.5, bold=True, align="center")
    s.cell(137.1, 149.3, 46.6, 54.7, str(page), 12, align="center")
    s.cell(149.3, 164.3, 46.6, 54.7, str(total), 12, align="center")
    s.text(165.0, 44.5, "Datum:", 8.5, bold=True)
    s.cell(164.3, _LX1, 46.6, 54.7, d.datum, 9)
    _legend_table(s, 54.7, 66.5, 74.1, LEGEND_NEXT, rows)
    s.rect(_LX0, top, _LX1, bottom, 1.6)


def legend_pages(n: int) -> int:
    return 1 + max(0, math.ceil((n - LEGEND_FIRST) / LEGEND_NEXT))


def render_legend(d: LegendData) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Legende {d.uv}")
    c.setAuthor(d.company.name)
    total = legend_pages(len(d.rows))
    s = Sheet(c, "legend")
    _legend_first(s, d, 1, total, d.rows[:LEGEND_FIRST])
    rest = d.rows[LEGEND_FIRST:]
    for p in range(2, total + 1):
        c.showPage()
        s = Sheet(c, "legend")
        _legend_next(s, d, p, total, rest[:LEGEND_NEXT])
        rest = rest[LEGEND_NEXT:]
    c.showPage()
    c.save()
    return buf.getvalue()


# ---------------------------------------------------------------- Prüfprotokoll
_PX0, _PX1 = 12.9, 195.7
# Nr | Ziel | Typ | Leiter | Art/Char | In | Ik L-PE | Ik L-N | Riso ohne | mit | In/Art | IΔn | Imess | tA | UL | Fehlercode
_PC = [12.9, 20.3, 60.2, 70.6, 85.2, 99.9, 107.3, 118.4, 129.7, 137.1, 144.5, 151.6, 159.0, 166.4, 180.9, 188.3, 195.7]
_ROW_KEYS = ["nr", "ziel", "typ", "leiter", "art", "in", "ik_lpe", "ik_ln", "riso_wo", "riso_w", "rcd_inart",
             "rcd_in", "rcd_imess", "rcd_ta", "rcd_ul", "fehler"]


@dataclass
class ProtocolData:
    company: CompanyInfo
    number: str
    header: dict
    uv: str
    rows: list[dict]
    signatures: dict
    closed: bool
    photos: list[tuple[bytes, str]] = field(default_factory=list)  # (JPEG, Bildunterschrift) als Anlage


def _proto_title(s: Sheet, d: ProtocolData, follow: bool, page: int, total: int, y_nr: float, y_ag: float,
                 y_obj: float, y_anl: float, y_end: float):
    h = d.header
    s.text(14.5, 13.5, "Prüfung elektrischer Anlagen", 15.5, bold=True)
    s.text(14.5, 22.3, "Prüfprotokoll (Folgeblatt)" if follow else "Prüfprotokoll", 10.5, bold=True)
    s.v(118.4, 5.1, y_end, 0.6)
    _logo_or_name(s, d.company, 120, 5.1, _PX1 - 1, y_nr)
    s.h(_PX0, _PX1, y_nr, 0.9)
    s.v(70.6, y_nr, y_obj, 0.6)
    s.text(14, y_nr + 4.8, "Nr.", 11, bold=True)
    s.cell(22, 70.6, y_nr, y_ag, d.number, 10)
    s.text(71.5, y_nr + 4.5, f"Blatt   {page}   von   {total}", 9)
    s.text(119.2, y_nr + 4.8, "Kunden Nr.:", 9)
    s.cell(138, _PX1, y_nr, y_ag, h.get("kunden_nr", ""), 9)
    s.h(_PX0, _PX1, y_ag, 0.6)
    s.text(14, y_ag + 4.6, "Auftraggeber", 9)
    ag = str(h.get("auftraggeber", "") or "")
    if pdfmetrics.stringWidth(ag, s.font, 8) <= 35 * mm:
        s.text(35, y_ag + 4.6, ag, 8)
    else:  # Name und Adresse zweizeilig
        s.wrap(35, y_ag + 2.7, ag, 6.5, 35, lines=2, leading=1.05)
    s.text(71.5, y_ag + 4.6, "Auftrag Nr.:", 9)
    s.cell(90, 118.4, y_ag, y_obj, h.get("auftrag_nr", ""), 9)
    s.text(119.2, y_ag + 4.6, "Auftragnehmer", 9)
    s.h(_PX0, _PX1, y_obj, 0.6)
    s.text(14, y_obj + 4.2, "Objekt:", 9)
    obj, obj_addr = str(h.get("objekt", "") or ""), str(h.get("objekt_adresse", "") or "")
    if obj_addr:  # Name neben der Beschriftung, Adresse darunter
        s.text(27, y_obj + 4.2, obj, 9, maxw=90)
        s.text(27, y_obj + 8.9, obj_addr, 9, maxw=90)
    else:
        s.wrap(14, y_obj + 8.3, obj, 9, 102, lines=2)
    s.h(_PX0, 118.4, y_anl, 0.6)
    s.text(14, y_anl + 3.4, "Anlage:", 9)
    s.cell(27, 118.4, y_anl, y_end, h.get("anlage", ""), 8.5)
    co = d.company
    lines = [x for x in (co.name, co.street, co.zip_city) if x]
    mid = (y_obj + y_end) / 2 - (len(lines) - 1) * 2.4
    for i, ln in enumerate(lines):
        s.text(157, mid + i * 4.8 + 1.2, ln, 10, align="center", maxw=74)


def _proto_table_head(s: Sheet, y0: float, y1: float, messen_y: float, uv: str):
    s.h(_PX0, _PX1, messen_y, 0.9)
    s.text(14, messen_y + 3.7, "Messen", 9, bold=True)
    s.text(61, messen_y + 3.7, f"Stromkreisverteiler Nr.:  {uv}", 9, maxw=130)
    s.h(_PX0, _PX1, y0, 0.9)
    r = (y1 - y0) / 4
    groups = [(12.9, 60.2, "Stromkreis"), (60.2, 85.2, "Leitung/Kabel"), (85.2, 129.7, "Überstrom-Schutzeinrichtung"),
              (129.7, 144.5, "Riso (MΩ)"), (144.5, 188.3, "Fehlerstrom-Schutzeinrtg. (RCD/FI)"), (188.3, 195.7, "Feh-")]
    for a, b, t in groups:
        s.cell(a, b, y0, y0 + r, t, 6, bold=True, align="center", pad=0.3)
    s.h(60.2, 129.7, y0 + r, 0.3)
    s.h(144.5, 188.3, y0 + r, 0.3)
    labels = [
        ["", "Nr.", ""], ["", "Zielbezeichnung", ""], ["Typ", "", ""], ["Leiter", "Anz. Quers.", "(mm²)"],
        ["Art", "Charakterist.", ""], ["In", "(A)", ""], ["TN-Netz", "Ik(A)", "L-PE"], ["TT-Netz", "Ik(A)", "L-N"],
        ["Verbraucher", "", "ohne"], ["", "", "mit"], ["In/Art", "(A)", ""], ["IΔn", "(mA)", ""], ["Imess", "(mA)", "(s/IΔn)"],
        ["Ausl.-Zeit", "tA", "(ms)"], ["UL…V", "Umess", "(V)"], ["lerco.", "siehe", "auch 7"],
    ]
    for i, (a, b) in enumerate(zip(_PC, _PC[1:])):
        for j, t in enumerate(labels[i]):
            if i == 8 and j == 0:
                s.cell(129.7, 144.5, y0 + r, y0 + 2 * r, t, 5.5, align="center", pad=0.2)
                continue
            if i == 9 and j == 0:
                continue
            if i in (6, 7):  # Ik-Spalten: vierzeilig, damit Messart und Netzform lesbar bleiben
                if j == 0:
                    lines = (["Schleife", "L-PE", "TN-Netz", "Ik (A)"] if i == 6 else ["Netz", "L-N", "TT-Netz", "Ik (A)"])
                    top, step = y0 + r, (y1 - y0 - r) / 4
                    for k, ln in enumerate(lines):
                        s.text((a + b) / 2, top + step * (k + 0.72), ln, 5.0, bold=(k < 2), align="center", maxw=b - a - 0.4)
                continue
            s.cell(a, b, y0 + (j + 1) * r, y0 + (j + 2) * r, t, 5.5, bold=(i == 15 and j == 0), align="center", pad=0.2)
    s.h(_PX0, _PX1, y1, 0.9)
    return r


def _proto_rows(s: Sheet, y0: float, n: int, rh: float, rows: list[dict]):
    for i in range(n):
        y = y0 + i * rh
        if i:
            s.h(_PX0, _PX1, y, 0.4)
        if i < len(rows):
            r = rows[i]
            for k, (a, b) in enumerate(zip(_PC, _PC[1:])):
                val = r.get(_ROW_KEYS[k], "")
                s.cell(a, b, y, y + rh, val, 7.5, align="left" if k == 1 else "center", pad=0.6)
    return y0 + n * rh


def _proto_vlines(s: Sheet, y_head: float, y_bottom: float, head_rows: float):
    for i, x in enumerate(_PC[1:-1], start=1):
        top = y_head
        # Spalten innerhalb einer Gruppe beginnen unter der Gruppenzeile
        if x in (70.6, 99.9, 107.3, 118.4, 151.6, 159.0, 166.4, 180.9):
            top = y_head + head_rows
        elif x == 137.1:  # Riso: „Verbraucher“ über ohne/mit
            top = y_head + 3 * head_rows
        s.v(x, top, y_bottom, 0.4)


def _proto_statements(s: Sheet, d: ProtocolData, y0: float, y_ort: float, y1: float):
    h = d.header
    s.h(_PX0, _PX1, y0, 0.9)
    s.v(107.3, y0, y1, 0.6)
    s.text(14, y0 + 3.8, "Auftraggeber:", 9, bold=True)
    s.text(14, y0 + 8.8, "Gemäß Übergabebericht elektrische Anlage", 8.5)
    s.text(14, y0 + 13.4, "vollständig übernommen", 8.5)
    s.box(83.2, y0 + 10.6, bool(h.get("ag_uebernommen")))
    s.text(14, y0 + 22.2, "Zustandsbericht erhalten", 8.5)
    s.box(83.2, y0 + 19.4, bool(h.get("ag_zustandsbericht")))
    s.text(108.3, y0 + 3.8, "Prüfer:", 9, bold=True)
    s.text(108.3, y0 + 8.8, "Die elektrische Anlage entspricht den anerkannten", 8.5)
    s.text(108.3, y0 + 13.4, "Regeln der Elektrotechnik.", 8.5)
    s.box(182.2, y0 + 10.6, h.get("konform") == "ja")
    s.text(108.3, y0 + 17.6, "Die elektrische Anlage entspricht nicht den", 8.5)
    s.text(108.3, y0 + 22.2, "anerkannten Regeln der Elektrotechnik.", 8.5)
    s.box(182.2, y0 + 19.4, h.get("konform") == "nein")
    s.h(_PX0, _PX1, y_ort, 0.6)
    for x0, role in ((_PX0, "auftraggeber"), (107.3, "pruefer")):
        sig = (d.signatures or {}).get(role) or {}
        s.text(x0 + 1.1, y_ort + 3.3, "Ort, Datum", 8)
        s.text(x0 + 48, y_ort + 3.3, "Unterschrift", 8)
        if sig:
            place = ", ".join(x for x in (sig.get("place", ""), _ddmmyyyy(sig.get("date"))) if x)
            s.text(x0 + 17, y_ort + 3.3, place, 7, maxw=30)
            s.image(data_url_bytes(sig.get("image")), x0 + 65, y_ort - 4.8, x0 + 87, y_ort + 4.2, align="left")


def _proto_first(s: Sheet, d: ProtocolData, total: int, rows: list[dict]):
    h = d.header
    chk = h.get("checks") or {}
    _proto_title(s, d, False, 1, total, 25.2, 31.8, 38.8, 51.2, 59.3)
    # Prüfung nach
    s.h(_PX0, _PX1, 59.3, 0.9)
    s.text(14, 63.0, "Prüfung nach :", 8.5, bold=True)
    std = set(h.get("pruefung_nach") or [])
    for lab, lx, bx, key in [("DIN VDE 0100 - 600", 35.8, 72.0, "vde0100_600"), ("DIN VDE 0105 - 100", 78.7, 108.5, "vde0105_100"),
                             ("BGV A3 / DGUV V3", 119.0, 147.7, "dguv_v3"), ("Betr.SichV", 152.3, 170.0, "betrsichv"),
                             ("E-Check", 174.2, 190.0, "echeck")]:
        s.text(lx, 63.0, lab, 8)
        s.box(bx, 60.3, key in std)
    s.h(_PX0, _PX1, 64.4, 0.4)
    for lab, lx, bx, key in [("Neuanlage", 13.8, 31.8, "neuanlage"), ("Erweiterung", 43.8, 72.2, "erweiterung"),
                             ("Änderung", 85.8, 104.0, "aenderung"), ("Instandsetzung", 119.0, 142.0, "instandsetzung"),
                             ("Wiederholungsprüfung", 152.3, 190.0, "wiederholung")]:
        s.text(lx, 68.0, lab, 8)
        s.box(bx, 65.4, h.get("anlass") == key)
    # Beginn / Ende / Beauftragter / Prüfer
    s.h(_PX0, _PX1, 69.5, 0.4)
    s.h(_PX0, 78.0, 74.5, 0.4)
    s.v(78.0, 69.5, 79.6, 0.4)
    s.v(144.5, 69.5, 79.6, 0.4)
    s.text(14, 73.1, f"Beginn der Prüfung:  {_ddmmyyyy(h.get('beginn'))}", 8)
    s.text(14, 78.2, f"Ende der Prüfung:  {_ddmmyyyy(h.get('ende'))}", 8)
    s.text(79, 72.6, "Beauftragter des Auftraggebers:", 8)
    s.text(79, 77.4, h.get("beauftragter", ""), 8, maxw=64)
    s.text(145.3, 72.6, "Prüfer:", 8)
    s.text(145.3, 77.4, h.get("pruefer", ""), 8.5, maxw=49)
    # Netz / Netzform
    s.h(_PX0, _PX1, 79.6, 0.4)
    s.text(14, 83.3, f"Netz   {h.get('netz_u', '')}  V", 8)
    s.text(78.7, 83.3, "Netzform:", 8)
    for lab, lx, bx in [("TN-C", 100.9, 111.3), ("TN-S", 119.0, 133.4), ("TN-C-S", 145.0, 158.6), ("TT", 167.0, 174.3),
                        ("IT", 181.7, 187.7)]:
        s.text(lx, 83.3, lab, 8)
        s.box(bx, 80.6, h.get("netzform") == lab)
    s.h(_PX0, _PX1, 84.7, 0.4)
    s.text(14, 88.4, f"Netzbetreiber:  {h.get('netzbetreiber', '')}", 8, maxw=180)
    # Besichtigen
    s.h(_PX0, _PX1, 89.8, 0.9)
    cols = [(12.9, 60.2, 70.6, 78.0), (78.0, 129.7, 137.1, 144.5), (144.5, 180.9, 188.3, 195.7)]
    besicht = [["auswahl_bm", "trenn_schalt", "brandabschottung", "gebaeudesystem_b", "kabel"],
               ["kennz_stromkreis", "kennz_npe", "leiterverbindungen", "schutz_ueberwachung", "basisschutz"],
               ["zugaenglichkeit", "schutzpotential", "zus_potential", "dokumentation", None]]
    labels = {
        "auswahl_bm": "Auswahl der Betriebsmittel", "trenn_schalt": "Trenn- und Schaltgeräte",
        "brandabschottung": "Brandabschottungen", "gebaeudesystem_b": "Gebäudesystemtechnik",
        "kabel": "Kabel, Leitungen, Stromschienen", "kennz_stromkreis": "Kennzeichnung Stromkreis, Betriebsmittel",
        "kennz_npe": "Kennzeichnung N- und PE-Leiter", "leiterverbindungen": "Leiterverbindungen",
        "schutz_ueberwachung": "Schutz- und Überwachungseinrichtungen",
        "basisschutz": "Basisschutz (Schutz geg. direkt. Berühren)", "zugaenglichkeit": "Zugänglichkeit",
        "schutzpotential": "Schutzpotentialausgleich", "zus_potential": "Zus.örtl.Potentialausgleich",
        "dokumentation": "Dokumentation",
    }
    rh = (118.4 - 89.8) / 6
    vals = chk.get("besichtigen", {})
    for ci, (a, b, c_, d_) in enumerate(cols):
        if ci == 0:
            s.text(a + 1.1, 89.8 + rh * 0.72, "Besichtigen", 8.5, bold=True)
        s.cell(b, c_, 89.8, 89.8 + rh, "i.O.", 7.5, align="center")
        s.cell(c_, d_, 89.8, 89.8 + rh, "n.i.O.", 7.5, align="center")
        for ri, key in enumerate(besicht[ci]):
            y = 89.8 + rh * (ri + 1)
            if key is None:
                s.text(a + 1.1, y + rh * 0.72, "siehe Ergänzungsblätter", 7.5)
                s.box(c_ - 6.2, y + 0.9, bool(h.get("ergaenzungsblaetter")))
                continue
            s.text(a + 1.1, y + rh * 0.72, labels[key], 7.5, maxw=b - a - 1.5)
            s.box(b + 2.2, y + 0.9, vals.get(key) == "io")
            s.box(c_ + 2.2, y + 0.9, vals.get(key) == "nio")
    for x in (60.2, 70.6, 78.0, 129.7, 137.1, 144.5, 180.9, 188.3):
        s.v(x, 89.8, 135.5, 0.4)
    # Erproben
    s.h(_PX0, _PX1, 118.4, 0.9)
    erh = (135.5 - 118.4) / 3
    ev = chk.get("erproben", {})
    s.text(14, 118.4 + erh * 0.72, "Erproben", 8.5, bold=True)
    s.cell(60.2, 70.6, 118.4, 118.4 + erh, "i.O.", 7.5, align="center")
    s.cell(70.6, 78.0, 118.4, 118.4 + erh, "n.i.O.", 7.5, align="center")
    s.text(79.1, 118.4 + erh * 0.72, "Funktion der Schutz-, Sicherheits- und", 7.5)
    erp = [[None, "funktion_anlage", "fi_schalter"], [None, "funktion_schutz", "drehrichtung"],
           ["rechtsdrehfeld", "spannungsfall_pruef", "gebaeudesystem_e"]]
    elab = {"funktion_anlage": "Funktionsprüfung der Anlage", "fi_schalter": "FI-Schutzschalter (RCD)",
            "funktion_schutz": "Überwachungseinrichtungen", "drehrichtung": "Drehrichtungen der Motoren",
            "rechtsdrehfeld": "Rechtsdrehfeld", "spannungsfall_pruef": "Überprüfung Spannungsfall",
            "gebaeudesystem_e": "Gebäudesystemtechnik"}
    for ci, (a, b, c_, d_) in enumerate(cols):
        for ri, key in enumerate(erp[ci]):
            if key is None:
                continue
            y = 118.4 + erh * ri
            s.text(a + 1.1, y + erh * 0.72, elab[key], 7.5, maxw=b - a - 1.5)
            s.box(b + 2.2, y + 1.0, ev.get(key) == "io")
            s.box(c_ + 2.2, y + 1.0, ev.get(key) == "nio")
    # Spannungsfall / Schutzleiter / RE
    s.h(_PX0, _PX1, 135.5, 0.9)
    s.v(78.0, 135.5, 140.5, 0.4)
    s.v(144.5, 135.5, 140.5, 0.4)
    s.text(14, 139.2, "Spannungsfall nachgewiesen", 8, bold=True)
    s.text(60, 139.2, f"{h.get('spannungsfall', '')}  %", 8, bold=True)
    s.text(79, 139.2, "Durchgängigkeit des Schutzleiters ≤ 1 Ω", 8, bold=True)
    s.box(139.6, 136.5, bool(h.get("schutzleiter_ok")))
    s.text(149, 139.2, "Erdungswiderstand: RE", 8, bold=True)
    s.text(192, 139.2, f"{h.get('erdung_re', '')}  Ω", 8, bold=True, align="right")
    # Potentialausgleich
    s.h(_PX0, _PX1, 140.5, 0.9)
    s.text(14, 144.3, "Durchgängigkeit Potentialausgleich (≤ 1 Ω nachgewiesen)", 8.5, bold=True)
    pv = chk.get("potentialausgleich", {})
    pot = [["fundamenterder", "haupterdungsschiene", "wasserzwischenzaehler"], ["hauptwasser", "hauptschutzleiter", "gasinnenleitung"],
           ["heizung", "klima", "aufzug"], ["edv", "telefon", "blitzschutz"], ["antenne", "gebaeudekonstruktion", "erdspiess"]]
    plab = {"fundamenterder": "Fundamenterder", "haupterdungsschiene": "Haupterdungsschiene",
            "wasserzwischenzaehler": "Wasserzwischenzähler", "hauptwasser": "Hauptwasserleitung",
            "hauptschutzleiter": "Hauptschutzleiter", "gasinnenleitung": "Gasinnenleitung", "heizung": "Heizungsanlage",
            "klima": "Klimaanlage", "aufzug": "Aufzugsanlage", "edv": "EDV-Anlage", "telefon": "Telefonanlage",
            "blitzschutz": "Blitzschutzanlage", "antenne": "Antennenanlage/BK",
            "gebaeudekonstruktion": "Gebäudekonstruktion", "erdspiess": "Erdspieß"}
    prh = (160.8 - 145.7) / 3
    for ci, (lx, bx) in enumerate([(13.8, 54.5), (61.0, 94.5), (100.4, 120.3), (130.6, 153.8), (159.9, 190.0)]):
        for ri, key in enumerate(pot[ci]):
            y = 145.7 + prh * ri
            s.text(lx, y + prh * 0.75, plab[key], 7.5, maxw=bx - lx - 1)
            s.box(bx, y + 1.0, pv.get(key) == "ja")
    # Messgeräte
    s.h(_PX0, _PX1, 160.8, 0.9)
    s.h(_PX0, _PX1, 165.9, 0.3)
    for x in (60.2, 118.4, 159.0):
        s.v(x, 160.8, 171.0, 0.4)
    s.text(14, 164.4, "Verwendete Messgeräte", 7.5)
    s.text(14, 169.5, "nach VDE 0100 - 600", 7.5)
    s.text(61, 164.4, f"Fabrikat:  {h.get('geraet1_fabrikat', '')}", 7.5, maxw=56)
    s.text(61, 169.5, f"Typ:  {h.get('geraet1_typ', '')}", 7.5, maxw=56)
    s.text(160, 164.4, f"Fabrikat:  {h.get('geraet2_fabrikat', '')}", 7.5, maxw=35)
    s.text(160, 169.5, f"Typ:  {h.get('geraet2_typ', '')}", 7.5, maxw=35)
    head_r = _proto_table_head(s, 176.1, 196.4, 171.0, d.uv)
    bottom = _proto_rows(s, 196.4, PROTO_FIRST, (247.2 - 196.4) / PROTO_FIRST, rows)
    _proto_vlines(s, 176.1, bottom, head_r)
    # Prüfergebnis
    s.h(_PX0, _PX1, 247.2, 0.9)
    s.v(107.3, 247.2, 257.3, 0.4)
    s.v(159.0, 247.2, 257.3, 0.4)
    s.text(14, 251.2, "Prüfergebnis:", 8.5, bold=True)
    s.text(61, 251.2, "keine Mängel festgestellt", 8)
    s.box(102.2, 248.3, h.get("ergebnis") == "keine_maengel")
    s.text(61, 256.0, "Mängel festgestellt", 8)
    s.box(102.2, 253.2, h.get("ergebnis") == "maengel")
    s.text(108.3, 251.2, "Prüfplakette angebracht:", 8)
    s.text(145, 251.2, "ja", 8)
    s.box(153.5, 248.3, h.get("plakette") == "ja")
    s.text(145, 256.0, "nein", 8)
    s.box(153.5, 253.2, h.get("plakette") == "nein")
    s.text(164, 251.2, "Nächster Prüftermin:", 8)
    s.text(164, 256.0, month_year(h.get("naechster_termin")), 8.5, bold=True)
    _proto_statements(s, d, 257.3, 284.8, 289.2)
    s.rect(_PX0, 5.1, _PX1, 289.2, 1.4)


def _proto_next(s: Sheet, d: ProtocolData, page: int, total: int, rows: list[dict]):
    _proto_title(s, d, True, page, total, 25.4, 32.3, 39.0, 56.1, 60.2)
    head_r = _proto_table_head(s, 65.3, 85.8, 60.2, d.uv)
    bottom = _proto_rows(s, 85.8, PROTO_NEXT, (249.7 - 85.8) / PROTO_NEXT, rows)
    _proto_vlines(s, 65.3, bottom, head_r)
    _proto_statements(s, d, 249.7, 277.2, 281.5)
    s.rect(_PX0, 5.1, _PX1, 281.5, 1.4)


def _draft_mark(s: Sheet, closed: bool) -> None:
    """Nicht abgeschlossene Protokolle als Entwurf kennzeichnen."""
    if closed:
        return
    c = s.c
    c.saveState()
    c.setFillColorRGB(0.85, 0.15, 0.15, alpha=0.18)
    c.setFont(s.bold, 70)
    c.translate(PAGE_W / 2, PAGE_H / 2)
    c.rotate(45)
    c.drawCentredString(0, 0, "ENTWURF")
    c.restoreState()


def proto_pages(n: int) -> int:
    return 1 + max(0, math.ceil((n - PROTO_FIRST) / PROTO_NEXT))


def render_protocol(d: ProtocolData) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Prüfprotokoll {d.number} – {d.uv}")
    c.setAuthor(d.company.name)
    total = proto_pages(len(d.rows))
    s = Sheet(c, "proto")
    _proto_first(s, d, total, d.rows[:PROTO_FIRST])
    rest = d.rows[PROTO_FIRST:]
    for p in range(2, total + 1):
        _draft_mark(s, d.closed)
        c.showPage()
        s = Sheet(c, "proto")
        _proto_next(s, d, p, total, rest[:PROTO_NEXT])
        rest = rest[PROTO_NEXT:]
    _draft_mark(s, d.closed)
    c.showPage()
    _photo_pages(c, d)
    c.save()
    return buf.getvalue()


def _photo_pages(c: canvas.Canvas, d: ProtocolData) -> None:
    """Anlage „Fotodokumentation“: zwei Fotos je Seite mit Bildunterschrift."""
    photos = d.photos
    pages = math.ceil(len(photos) / 2)
    for p in range(pages):
        s = Sheet(c, "proto")
        s.text(14, 14, "Fotodokumentation", 13, bold=True)
        s.text(196, 14, f"Anlage zu Prüfprotokoll Nr. {d.number} · {d.uv} · Seite {p + 1}/{pages}", 8.5,
               align="right", maxw=120)
        s.h(14, 196, 17, 0.6)
        for i, (img, caption) in enumerate(photos[p * 2:p * 2 + 2]):
            y0 = 22 + i * 135
            s.image(img, 14, y0, 196, y0 + 120, align="center")
            s.wrap(14, y0 + 125, caption, 9, 182, lines=2)
        _draft_mark(s, d.closed)
        c.showPage()


# ---------------------------------------------------------------- QR-Aufkleber
@dataclass
class LabelData:
    url: str
    uv: str
    project: str
    place: str
    company: str


LABEL_FORMATS = {
    # Name: (Seitenbreite, Seitenhöhe, Spalten, Zeilen, Etikettbreite, -höhe, Rand links, Rand oben, Abstand x, y) in mm
    "a4": (210, 297, 3, 8, 70, 37, 0, 0, 0, 0),  # A4-Etikettenbogen 3 × 8 (70 × 37 mm)
    "a4-gross": (210, 297, 2, 4, 99.1, 67.7, 4.65, 13.1, 2.5, 0),  # 2 × 4 (99,1 × 67,7 mm)
    "rolle": (62, 40, 1, 1, 62, 40, 0, 0, 0, 0),  # Etikettendrucker, 62-mm-Rolle
}


def render_labels(labels: list[LabelData], fmt: str = "a4", skip: int = 0) -> bytes:
    """QR-Aufkleber für Verteilungen. ``skip`` lässt auf einem angebrochenen Bogen die ersten Felder frei."""
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing

    pw, ph, cols, rows, lw, lh, ml, mt, gx, gy = LABEL_FORMATS.get(fmt, LABEL_FORMATS["a4"])
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(pw * mm, ph * mm))
    c.setTitle("QR-Aufkleber")
    font, bold = fonts("proto")
    per_page = cols * rows
    slots = [None] * (skip % per_page if per_page > 1 else 0) + list(labels)
    for start in range(0, max(len(slots), 1), per_page):
        for i, lab in enumerate(slots[start:start + per_page]):
            if lab is None:
                continue
            col, row = i % cols, i // cols
            x0 = (ml + col * (lw + gx)) * mm
            top = ph * mm - (mt + row * (lh + gy)) * mm
            pad = 2.5 * mm
            qs = min(lh * mm - 2 * pad, lw * mm * 0.45)
            w = QrCodeWidget(lab.url, barLevel="M")
            b = w.getBounds()
            dr = Drawing(qs, qs, transform=[qs / (b[2] - b[0]), 0, 0, qs / (b[3] - b[1]), 0, 0])
            dr.add(w)
            renderPDF.draw(dr, c, x0 + pad, top - pad - qs)
            tx = x0 + pad * 1.6 + qs
            tw = x0 + lw * mm - pad - tx
            big = 11 if lh >= 35 else 9

            def fit(t: str, f: str, size: float) -> tuple[str, float]:
                while size > 5 and pdfmetrics.stringWidth(t, f, size) > tw:
                    size -= 0.25
                while len(t) > 1 and pdfmetrics.stringWidth(t, f, size) > tw:
                    t = t[:-2] + "…"
                return t, size

            y = top - pad - big * 0.9
            for txt, f, size in ((lab.uv, bold, big * 1.25), (lab.project, font, big * 0.8),
                                 (lab.place, font, big * 0.72)):
                if not txt:
                    continue
                t, sz = fit(txt, f, size)
                c.setFont(f, sz)
                c.drawString(tx, y, t)
                y -= sz * 1.25
            t, sz = fit("Scannen: Legende & Prüfprotokolle", font, big * 0.6)
            c.setFont(font, sz)
            c.drawString(tx, top - lh * mm + pad + sz * 1.3, t)
            if lab.company:
                t, sz = fit(lab.company, bold, big * 0.62)
                c.setFont(bold, sz)
                c.drawString(tx, top - lh * mm + pad, t)
        c.showPage()
    c.save()
    return buf.getvalue()


# ---------------------------------------------------------------- Mängelliste
@dataclass
class DefectListData:
    company: CompanyInfo
    title: str
    subtitle: list[str]
    groups: list[tuple[str, list[dict]]]  # (Verteilung, [{location, text, status, note, source, date}])
    generated: str


def render_defects(d: DefectListData) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(d.title)
    c.setAuthor(d.company.name)
    cols = [14, 22, 62, 140, 160, 196]  # Nr | Ort | Mangel | Status | Bemerkung … (Bemerkung unter dem Mangel)
    page = [1]

    def head(s: Sheet) -> float:
        _logo_or_name(s, d.company, 140, 8, 196, 26)
        s.text(14, 16, d.title, 15, bold=True, maxw=124)
        y = 22.0
        for line in d.subtitle:
            s.text(14, y, line, 9, maxw=124)
            y += 4.6
        y = max(y, 30.0)
        s.text(196, y, f"Stand {d.generated} · Seite {page[0]}", 8, align="right")
        return y + 4

    def table_head(s: Sheet, y: float) -> float:
        s.h(14, 196, y, 0.8)
        for x, t in zip(cols, ["Nr.", "Stromkreis / Prüfpunkt", "Mangel", "Status"]):
            s.text(x + 0.8, y + 4.2, t, 8.5, bold=True)
        s.h(14, 196, y + 6, 0.8)
        return y + 6

    s = Sheet(c, "proto")
    y = head(s)
    n = 0
    if not any(items for _g, items in d.groups):
        s.text(14, y + 10, "Keine Mängel vorhanden.", 10)
    for group, items in d.groups:
        if not items:
            continue
        if y > 255:
            c.showPage()
            page[0] += 1
            s = Sheet(c, "proto")
            y = head(s)
        s.text(14, y + 7, group, 11, bold=True, maxw=182)
        y = table_head(s, y + 9)
        for it in items:
            lines_text = _wrap_lines(s, it["text"], 8.5, cols[3] - cols[2] - 2)
            note = f"Bemerkung: {it['note']}" if it.get("note") else ""
            lines_note = _wrap_lines(s, note, 7.5, cols[3] - cols[2] - 2) if note else []
            loc = _wrap_lines(s, it["location"], 8.5, cols[2] - cols[1] - 2)[:3]
            hgt = max(len(lines_text) * 3.6 + len(lines_note) * 3.2, len(loc) * 3.6, 3.6) + 2.6
            if y + hgt > 282:
                c.showPage()
                page[0] += 1
                s = Sheet(c, "proto")
                y = table_head(s, head(s))
            n += 1
            s.text(cols[0] + 0.8, y + 4, str(n), 8.5)
            for i, ln in enumerate(loc):
                s.text(cols[1] + 0.8, y + 4 + i * 3.6, ln, 8.5)
            yy = y + 4
            for ln in lines_text:
                s.text(cols[2] + 0.8, yy, ln, 8.5)
                yy += 3.6
            for ln in lines_note:
                s.text(cols[2] + 0.8, yy, ln, 7.5)
                yy += 3.2
            st = "behoben" if it["status"] == "behoben" else "offen"
            s.text(cols[3] + 0.8, y + 4, st, 8.5, bold=st == "offen")
            if it.get("fixed"):
                s.text(cols[3] + 0.8, y + 7.6, it["fixed"], 7)
            y += hgt
            s.h(14, 196, y, 0.3)
    c.showPage()
    c.save()
    return buf.getvalue()


def _wrap_lines(s: Sheet, text: str, size: float, maxw: float) -> list[str]:
    out, cur = [], ""
    for w in str(text or "").split():
        t = f"{cur} {w}".strip()
        if pdfmetrics.stringWidth(t, s.font, size) <= maxw * mm or not cur:
            cur = t
        else:
            out.append(cur)
            cur = w
    if cur:
        out.append(cur)
    return out


# ---------------------------------------------------------------- Beschriftungsstreifen
POLE_MODULES = {"": 1, "1": 1, "1+N": 2, "2": 2, "3": 3, "3+N": 4, "4": 4}


def default_modules(device_type: str, poles: str) -> float:
    """Breite in Teilungseinheiten (TE), wenn nichts eingetragen ist: aus der Polzahl."""
    return float(POLE_MODULES.get(poles or "", 1))


def parse_modules(v: str | None) -> float | None:
    try:
        x = float(str(v or "").replace(",", ".").strip())
    except ValueError:
        return None
    return x if 0.5 <= x <= 24 else None


@dataclass
class StripCell:
    modules: float
    bmk: str = ""
    text: str = ""
    rating: str = ""
    blank: bool = False


@dataclass
class StripRail:
    name: str
    cells: list[StripCell]


def render_strips(title: str, rails: list[StripRail], pitch: float = 18.0, height: float = 12.0,
                  show_rating: bool = True) -> bytes:
    """Beschriftungsstreifen je Reihe (A4 quer, 1:1). Zu lange Reihen werden an Gerätegrenzen umbrochen."""
    pw, ph = 297.0, 210.0
    ml, mt, usable = 10.0, 14.0, 277.0
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(pw * mm, ph * mm))
    c.setTitle(f"Beschriftungsstreifen {title}")
    font, bold = fonts("proto")
    Y = lambda y: (ph - y) * mm  # noqa: E731

    def fit(t: str, f: str, size: float, w: float, min_size: float = 3.6) -> tuple[str, float]:
        while size > min_size and pdfmetrics.stringWidth(t, f, size) > w * mm:
            size -= 0.2
        while len(t) > 1 and pdfmetrics.stringWidth(t, f, size) > w * mm:
            t = t[:-2] + "…"
        return t, size

    def wrap2(t: str, f: str, size: float, w: float) -> list[str]:
        words, lines, cur = t.split(), [], ""
        for wd in words:
            nxt = f"{cur} {wd}".strip()
            if pdfmetrics.stringWidth(nxt, f, size) <= w * mm or not cur:
                cur = nxt
            else:
                lines.append(cur)
                cur = wd
        if cur:
            lines.append(cur)
        if len(lines) > 2:
            lines = [lines[0], " ".join(lines[1:])]
        return [fit(x, f, size, w)[0] for x in lines]

    # Segmente bilden: Reihe -> Stücke, die auf die Seitenbreite passen
    segments: list[tuple[str, list[StripCell]]] = []
    for r in rails:
        cur: list[StripCell] = []
        part = 1
        width = 0.0
        for cell in r.cells:
            w = cell.modules * pitch
            if cur and width + w > usable:
                segments.append((f"{r.name} (Teil {part})", cur))
                part, cur, width = part + 1, [], 0.0
            cur.append(cell)
            width += w
        if cur:
            segments.append((f"{r.name} (Teil {part})" if part > 1 else r.name, cur))

    seg_h = height + 7.0
    y = mt
    page_started = False

    def header():
        c.setFont(bold, 10)
        c.drawString(ml * mm, Y(8), f"Beschriftungsstreifen – {title}")
        c.setFont(font, 7)
        c.drawRightString((pw - ml) * mm, Y(8), f"Teilung {pitch:g} mm · Höhe {height:g} mm · Druck in Originalgröße "
                          "(„Tatsächliche Größe“, nicht „An Seite anpassen“)")

    for name, cells in segments or [("(keine Geräte)", [])]:
        if not page_started or y + seg_h > ph - 8:
            if page_started:
                c.showPage()
            header()
            page_started, y = True, mt
        c.setFont(font, 6.5)
        total = sum(x.modules for x in cells)
        c.drawString(ml * mm, Y(y + 3), f"{name} · {total:g} TE · {total * pitch:g} mm".strip(" ·"))
        top = y + 4.5
        x = ml
        c.setDash(2, 1.5)
        c.setLineWidth(0.3)
        c.rect(ml * mm, Y(top + height), total * pitch * mm, height * mm)
        c.setDash()
        for cell in cells:
            w = cell.modules * pitch
            c.setLineWidth(0.25)
            if x > ml:
                c.line(x * mm, Y(top), x * mm, Y(top + height))
            if not cell.blank:
                inner = w - 1.4
                cx = (x + w / 2) * mm
                big = min(7.5, height * 0.55)
                t, sz = fit(cell.bmk, bold, big, inner)
                c.setFont(bold, sz)
                c.drawCentredString(cx, Y(top + 1.0 + sz * 0.352), t)
                small = min(5.6, height * 0.4)
                lines = wrap2(cell.text, font, small, inner) if cell.text else []
                n_lines = len(lines)
                rating_h = (small * 0.352 + 0.6) if (show_rating and cell.rating) else 0
                avail = height - (1.0 + sz * 0.352 + 0.8) - rating_h - 0.6
                if n_lines * small * 0.352 * 1.15 > avail and n_lines > 1:
                    lines = [fit(" ".join(lines), font, small, inner)[0]]
                c.setFont(font, small)
                ly = top + 1.0 + sz * 0.352 + 0.8 + small * 0.352
                for ln in lines:
                    if ly > top + height - rating_h - 0.4:
                        break
                    c.drawCentredString(cx, Y(ly), ln)
                    ly += small * 0.352 * 1.15
                if rating_h:
                    t, s2 = fit(cell.rating, font, small, inner)
                    c.setFont(font, s2)
                    c.drawCentredString(cx, Y(top + height - 0.9), t)
            x += w
        y += seg_h
    c.showPage()
    c.save()
    return buf.getvalue()
