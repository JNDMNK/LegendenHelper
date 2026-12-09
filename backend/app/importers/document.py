"""Verteilerpläne aus Dokumenten lesen: PDF-Textebene und Texterkennung (OCR).

Beide Wege liefern Wörter mit Position in einem gemeinsamen Koordinatensystem („Planrahmen“: PDF-Punkte,
y nach oben, so ausgerichtet, dass die Kopfzeile „qmm | Symb | Str.-Nr. | Zielbezeichnung“ waagerecht
liegt). Die Layout-Analyse ist für beide Quellen identisch:

* Zielfelder: Zeilen in der Spalte „Zielbezeichnung“ mit Str.-Nr. und Querschnitt.
* Betriebsmittel: Betriebsmittelkennzeichen (BMK) im Schaltplanbereich; Bemessungswerte (B16, D02, 35A,
  40/0,03 …) werden dem nächstgelegenen BMK zugeordnet, Polzahl aus den Klemmennummern geschätzt.
* Reihen: Ein FI eröffnet eine Reihe, die folgenden Geräte erhalten ihn als „FI“. Seiten ohne eigenen FI
  erben ihn über Abgangsverweise („S. 2/7“ = Blatt 2, Spalte 7).

Die Ergebnisse sind Vorschläge – jede Zeile trägt Seite und Position, damit sie in der Prüfansicht neben
dem Plan kontrolliert und korrigiert werden kann.
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from pathlib import PurePath

from .base import ImportedBoard, ImportedRow, ImportError_, ImportResult, normalize_label, parse_char_current, residual_ma

MAX_PAGES = 60


# ---------------------------------------------------------------- Datenstrukturen
@dataclass
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    vertical: bool = False
    conf: float = 100.0
    down: bool | None = None  # nur senkrecht: Text läuft von oben nach unten (None = unbekannt)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def h(self) -> float:
        return (self.x1 - self.x0) if self.vertical else (self.y1 - self.y0)


@dataclass
class PageWords:
    index: int  # 0-basiert
    width: float  # Planrahmen in Punkt
    height: float
    rotation: int = 0  # Planrahmen → Anzeige: Drehung im Uhrzeigersinn (wie PDF /Rotate)
    words: list[Word] = field(default_factory=list)
    upright_from: list[Word] | None = None  # Originalwörter, falls der Plan in den Planrahmen gedreht wurde

    def to_display(self, x0: float, y0: float, x1: float, y1: float) -> list[float]:
        """Rechteck im Planrahmen → normierte Koordinaten (0..1, y nach unten) im angezeigten Seitenbild."""
        pts = []
        for x, y in ((x0, y0), (x1, y1)):
            u, v = x / self.width, 1 - y / self.height
            r = self.rotation % 360
            if r == 90:
                u, v = 1 - v, u
            elif r == 180:
                u, v = 1 - u, 1 - v
            elif r == 270:
                u, v = v, 1 - u
            pts.append((u, v))
        us, vs = [p[0] for p in pts], [p[1] for p in pts]
        return [round(max(0.0, min(us)), 4), round(max(0.0, min(vs)), 4),
                round(min(1.0, max(us)), 4), round(min(1.0, max(vs)), 4)]


# ---------------------------------------------------------------- PDF-Textebene
def pdf_page_count(data: bytes) -> int:
    import pypdfium2 as pdfium

    try:
        return len(pdfium.PdfDocument(data))
    except pdfium.PdfiumError as e:
        raise ImportError_("Die PDF-Datei ist beschädigt oder verschlüsselt.") from e


def pdf_words(data: bytes) -> list[PageWords]:
    """Wörter aller Seiten aus der Textebene (leer, wenn das PDF nur Bilder enthält)."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c

    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as e:
        raise ImportError_("Die PDF-Datei ist beschädigt oder verschlüsselt.") from e
    pages = []
    for pi in range(min(len(pdf), MAX_PAGES)):
        page = pdf[pi]
        rot = page.get_rotation() % 360
        w, h = page.get_size()
        if rot in (90, 270):
            w, h = h, w
        tp = page.get_textpage()
        words: list[Word] = []
        cur: dict | None = None

        def flush():
            nonlocal cur
            if cur and cur["t"].strip():
                down = (cur["first"][1] + cur["first"][3]) > (cur["last"][1] + cur["last"][3]) if cur["v"] and len(cur["t"]) > 1 else None
                words.append(Word(cur["t"], *cur["box"], vertical=cur["v"], down=down))
            cur = None

        for i in range(tp.count_chars()):
            ch = tp.get_text_range(i, 1)
            if not ch.strip() or ch in "￾￿":
                flush()
                continue
            l, b, r, t = tp.get_charbox(i)
            vert = abs(math.sin(pdfium_c.FPDFText_GetCharAngle(tp.raw, i))) > 0.7
            if cur and cur["v"] == vert and _adjacent(cur, (l, b, r, t), vert):
                bx = cur["box"]
                cur["t"] += ch
                cur["box"] = [min(bx[0], l), min(bx[1], b), max(bx[2], r), max(bx[3], t)]
                cur["last"] = (l, b, r, t)
            else:
                flush()
                cur = {"t": ch, "box": [l, b, r, t], "first": (l, b, r, t), "last": (l, b, r, t), "v": vert}
        flush()
        pages.append(_upright(PageWords(pi, w, h, rot, _dedupe(words))))
    return pages


def _upright(page: PageWords) -> PageWords:
    """Plan mit gedrehter Schrift (z. B. über „Microsoft Print To PDF“ gedruckt: Querformat ohne /Rotate) in den
    Planrahmen drehen, sodass die Kopfzeile „… Zielbezeichnung“ waagerecht liegt."""
    if any(not w.vertical and w.text.lower().startswith("zielbez") for w in page.words):
        return page
    head = next((w for w in page.words if w.vertical and w.down is not None and w.text.lower().startswith("zielbez")),
                None)
    if head is None:
        return page
    W, H = page.width, page.height
    out = []
    for w in page.words:
        if head.down:  # 90° gegen den Uhrzeigersinn: (x, y) → (H − y, x)
            box = (H - w.y1, w.x0, H - w.y0, w.x1)
        else:  # 90° im Uhrzeigersinn: (x, y) → (y, W − x)
            box = (w.y0, W - w.x1, w.y1, W - w.x0)
        out.append(Word(w.text, *box, vertical=not w.vertical, conf=w.conf))
    return PageWords(page.index, H, W, (page.rotation + (90 if head.down else 270)) % 360, out, page.words)


def _adjacent(cur: dict, box: tuple, vert: bool) -> bool:
    l, b, r, t = box
    pl, pb, pr, pt = cur["last"]
    if not vert:
        size = max(t - b, pt - pb, 1)
        return abs(b - pb) < max(2.0, size * 0.35) and -1.5 < l - pr < size * 0.45 + 1
    bx = cur["box"]
    size = max(r - l, pr - pl, 1)
    overlap = min(r, bx[2]) - max(l, bx[0])
    gap = min(abs(b - pt), abs(pb - t))  # Text kann auf- oder abwärts laufen
    return overlap > -0.6 and gap < size * 0.6 + 2


def _dedupe(words: list[Word]) -> list[Word]:
    """Doppelt gedruckte Texte (Fettdruck-Imitation) nur einmal behalten."""
    out: list[Word] = []
    seen: set = set()
    for w in words:
        k = (w.text, round(w.x0), round(w.y0))
        if k not in seen:
            seen.add(k)
            out.append(w)
    return out


def text_char_count(pages: list[PageWords]) -> int:
    return sum(len(w.text) for p in pages for w in p.words)


# ---------------------------------------------------------------- Texterkennung (OCR)
def tesseract_available() -> bool:
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
        return True
    except Exception:  # noqa: BLE001 – fehlendes Binary, falscher Pfad …
        return False


def load_images(data: bytes, kind: str, dpi: int = 300) -> list:
    """Seiten als PIL-Bilder in Anzeige-Ausrichtung (PDF gerendert, Fotos nach EXIF gedreht)."""
    from PIL import Image, ImageOps

    if kind == "pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(data)
        return [pdf[i].render(scale=dpi / 72).to_pil() for i in range(min(len(pdf), MAX_PAGES))]
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    return [img]


def ocr_page(img, index: int, dpi: float) -> PageWords:
    """Ein Seitenbild erkennen. Die Drehung (0/90/270°), unter der die meisten Kennzeichen lesbar sind,
    wird an einer verkleinerten Kopie bestimmt."""
    import pytesseract

    def run(im, scale_dpi):
        d = pytesseract.image_to_data(im, lang=_ocr_lang(), config="--psm 11", output_type=pytesseract.Output.DICT)
        return d, im.size, scale_dpi

    small = img.copy()
    small.thumbnail((1800, 1800))
    best, best_rot = -1, 0
    for rot in (0, 90, 270):
        im = small.rotate(rot, expand=True) if rot else small
        d, _, _ = run(im, 0)
        score = sum(2 if _BMK.match(t.strip()) or _rating_kind(t.strip()) else 0 for t in d["text"])
        score += sum(25 for t in d["text"] if t.strip().lower().startswith("zielbez"))
        if score > best:
            best, best_rot = score, rot
    big = img
    if max(big.size) > 7000:
        big = big.copy()
        big.thumbnail((7000, 7000))
        dpi = dpi * big.size[0] / img.size[0]
    im = big.rotate(best_rot, expand=True) if best_rot else big
    d, (wp, hp), _ = run(im, dpi)
    k = 72.0 / dpi
    words = []
    for i, t in enumerate(d["text"]):
        t = (t or "").strip()
        conf = float(d["conf"][i])
        if not t or conf < 30:
            continue
        x, y, w, h = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
        words.append(Word(_ocr_fix(t), x * k, (hp - y - h) * k, (x + w) * k, (hp - y) * k, conf=conf))
    return PageWords(index, wp * k, hp * k, best_rot, words)


def _ocr_fix(t: str) -> str:
    """Typische Verwechslungen der Texterkennung in Kennzeichen/Bemessungen korrigieren."""
    t = t.strip("|[](){}'\"‚‘’“”")
    t = re.sub(r"^(-?\d{0,2})F[lI1|]/", r"\1FI/", t)  # „Fl/1“ → „FI/1“
    if re.fullmatch(r"-?\d{0,2}[A-Z]{1,2}[0-9OoIl]{1,3}", t) and not re.match(r"-?\d{0,2}(FI|RCD)\d", t):  # „FO1“ → „F01“, „Fl“ → „F1“
        m = re.match(r"(-?\d{0,2}[A-Z]{1,2}?)([0-9OoIl]{1,3})$", t)
        if m:
            t = m.group(1) + m.group(2).replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1")
    if re.fullmatch(r"[BCDK][0-9OoIl]{1,3}", t):  # „B1O“ → „B10“
        t = t[0] + t[1:].replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1")
    return t


def _ocr_lang() -> str:
    try:
        import pytesseract

        return "deu" if "deu" in pytesseract.get_languages(config="") else "eng"
    except Exception:  # noqa: BLE001
        return "eng"


# ---------------------------------------------------------------- Muster
_BMK = re.compile(r"^-?\d{0,2}(?:FI|RCD|[FQKPHSXTE])/?\d{1,3}(?:[./]\d{1,2})?$")
_AP = re.compile(r"^S\.?(\d{1,3})/(\d{1,2})\S*$")
_SIZE = re.compile(r"^(D0[1-3]|DI{2,3}|NH\s?0{1,3}|NH[1-4])$", re.I)
_RCBO = re.compile(r"^([BCDK])(\d{1,3})/(0[.,]\d{1,3}|\d{2,3}mA)A?$", re.I)
_RCD = re.compile(r"^(\d{1,3})A?/(0[.,]\d{1,3}|\d{2,3}mA)A?$", re.I)
_CHARCUR = re.compile(r"^([BCDKZ])(\d{1,3}(?:[.,]\d)?)A?$")
_CURRENT = re.compile(r"^(\d{1,3}(?:[.,]\d)?)A$", re.I)
_RESID = re.compile(r"^(0[.,]\d{1,3}A|\d{2,3}mA)$", re.I)
_QMM = re.compile(r"^\d{1,2}\s?[x×]\s?\d{1,3}(?:[.,]\d)?$|^\d{1,3}(?:[.,]\d)?$", re.I)
_POLE_NUM = re.compile(r"^[1-8]$")


def _rating_kind(t: str) -> str | None:
    if _SIZE.match(t):
        return "size"
    if _RCBO.match(t):
        return "rcbo"
    if _RCD.match(t):
        return "rcd"
    if _CHARCUR.match(t):
        return "charcur"
    if _CURRENT.match(t):
        return "current"
    if _RESID.match(t):
        return "resid"
    return None


def _letter(bmk: str) -> str:
    s = bmk.lstrip("-").lstrip("0123456789")
    if s.upper().startswith(("FI", "RCD")):
        return "FI"
    return s[:1].upper()


# ---------------------------------------------------------------- Layout-Analyse
@dataclass
class _Target:
    text: str
    strnr: str
    qmm: str
    y0: float
    y1: float


@dataclass
class _Dev:
    word: Word
    page: PageWords
    ratings: dict = field(default_factory=dict)  # Art → Word
    target: _Target | None = None
    poles: str = ""
    rail: str | None = None
    upstream: bool = False  # Vorsicherung vor einem FI (kein „FI“-Bezug)
    fields: dict = field(default_factory=dict)
    category: str = "sonstiges"

    @property
    def bmk(self) -> str:
        return self.word.text


@dataclass
class _PageLayout:
    page: PageWords
    header: Word | None
    devices: list[_Dev]
    aps: list[tuple[Word, int, int]]  # (Wort, Blatt, Spalte)
    ruler: list[tuple[int, float]]  # (Spaltennummer, Position)
    order_axis: str  # "y" (StriePlan-Rahmen) oder "x"
    ap_labels: list[str] = field(default_factory=list)  # Beschriftungen von Abgangspunkten, z. B. „FI1“

    def pos(self, w: Word) -> float:
        return w.cy if self.order_axis == "y" else w.cx


def analyze(pages: list[PageWords], *, source: str, filename: str) -> ImportResult:
    layouts = [_layout(p) for p in pages]
    if not any(lo.devices for lo in layouts):
        warnings = ["Im Plan wurden keine Betriebsmittelkennzeichen erkannt. Bitte die Zeilen in der Prüfansicht "
                    "von Hand ergänzen oder eine andere Auswertung (OCR/KI) wählen."]
    else:
        warnings = []
    if not any(lo.header for lo in layouts if lo.devices):
        if any(lo.devices for lo in layouts):
            warnings.append("Kein StriePlan-Zielfeld („Zielbezeichnung“) erkannt – Bezeichnungen fehlen, bitte prüfen.")
    _assign_rails(layouts)
    meta = _document_meta(pages)
    name = meta.get("board") or PurePath(filename).stem or "Verteilung"
    rows: list[ImportedRow] = []
    rails: list[str] = []
    seen: dict[str, int] = {}
    for lo in layouts:
        for d in sorted(lo.devices, key=lambda d: lo.pos(d.word)):
            _fill(d)
            rail = d.rail or "Einspeisung"
            if rail not in rails:
                rails.append(rail)
            key = d.bmk
            if key in seen:
                seen[key] += 1
                key = f"{key}#{seen[key]}"
            else:
                seen[key] = 1
            w = d.word
            raw = {
                "seite": lo.page.index + 1,
                "bbox": lo.page.to_display(w.x0, w.y0, w.x1, w.y1),
                "kennung": d.bmk,
                "bemessung": " ".join(r.text for r in d.ratings.values()),
                "ziel": d.target.text if d.target else "",
                "str_nr": d.target.strnr if d.target else "",
                "quelle": source,
            }
            if source == "ocr":
                raw["konfidenz"] = round(min([w.conf] + [r.conf for r in d.ratings.values()]))
            rows.append(ImportedRow(source_key=key, rail=rail, category=d.category, raw=raw, **d.fields))
    board = ImportedBoard(key=name, name=name, rails=rails, rows=rows,
                          meta={"pages": len(pages), "source": source}, warnings=warnings)
    return ImportResult(source=source, boards=[board], project=meta.get("project", {}), warnings=[])


def _layout(page: PageWords) -> _PageLayout:
    words = page.words
    header = next((w for w in words if not w.vertical and w.text.lower().startswith("zielbez")), None)
    targets: list[_Target] = []
    area_words = words
    if header:
        hy = header.cy
        line = [w for w in words if not w.vertical and abs(w.cy - hy) < header.h * 1.6]
        qmm = next((w for w in line if w.text.lower() == "qmm"), None)
        strw = next((w for w in line if w.text.lower().startswith(("str", "nr"))), None)
        ziel_x = header.x0 - 25
        str_x = (strw.x0 - 6) if strw else ziel_x - 50
        qmm_x = (qmm.x0 - 8) if qmm else str_x - 45
        content = [w for w in words if w.cy < hy - header.h * 0.8]
        targets = _targets(content, ziel_x, str_x, qmm_x, header)
        area_words = [w for w in content if w.x1 < qmm_x - 2]
    devs, aps, nums, ratings, rulers = [], [], [], [], []
    area_words = _merge_ap_refs(area_words)
    for w in area_words:
        t = w.text.strip().rstrip(",;:")
        m = _AP.match(t)
        if m:
            aps.append((w, int(m.group(1)), int(m.group(2))))
        elif _BMK.match(t):
            w.text = t
            devs.append(_Dev(w, page))
        elif _rating_kind(t):
            w.text = t
            ratings.append(w)
        elif re.fullmatch(r"\d{1,2}", t) and w.x1 < 56 and w.x0 < 52:
            rulers.append(w)
        elif _POLE_NUM.match(t) or t == "N":
            nums.append(w)
    ruler = sorted((int(w.text), w.cy) for w in rulers) if header else []
    nums = [w for w in nums if w.x1 >= 26]
    devs, labels = _drop_ap_labels(devs, aps)
    _assign_ratings(devs, ratings)
    for d in devs:
        d.target = _nearest_target(d.word, targets)
        d.poles = _poles(d, nums, devs)
    return _PageLayout(page, header, devs, aps, ruler, "y" if header else "x", labels)


def _merge_ap_refs(words: list[Word]) -> list[Word]:
    """„S.“ und „2/7“ (durch Leerzeichen getrennt) zu einem Verweis „S.2/7“ zusammenfassen."""
    refs = [w for w in words if re.fullmatch(r"\d{1,3}/\d{1,2}", w.text.strip())]
    out, used = [], set()
    for w in words:
        if w.text.strip() in ("S.", "S", "Bl.") and id(w) not in used:
            nxt = min((r for r in refs if id(r) not in used and _box_gap(w, r) < 8), key=lambda r: _box_gap(w, r),
                      default=None)
            if nxt is not None:
                used.add(id(nxt))
                out.append(Word(f"S.{nxt.text.strip()}", min(w.x0, nxt.x0), min(w.y0, nxt.y0), max(w.x1, nxt.x1),
                                max(w.y1, nxt.y1), w.vertical, min(w.conf, nxt.conf)))
                continue
        out.append(w)
    out = [w for w in out if id(w) not in used]
    # Bemessung über zwei Zeilen: „B16/“ + „0,03“ → „B16/0,03“
    tails = [w for w in out if _RESID.match(w.text.strip() + ("A" if not w.text.strip().lower().endswith(("a", "ma")) else ""))]
    for w in list(out):
        if re.fullmatch(r"[BCDK]?\d{1,3}A?/", w.text.strip()):
            t = min((x for x in tails if x in out and _box_gap(w, x) < 6), key=lambda x: _box_gap(w, x), default=None)
            if t is not None:
                out.remove(t)
                w.text = w.text.strip() + t.text.strip()
                w.x0, w.y0, w.x1, w.y1 = min(w.x0, t.x0), min(w.y0, t.y0), max(w.x1, t.x1), max(w.y1, t.y1)
    return out


def _targets(content: list[Word], ziel_x: float, str_x: float, qmm_x: float, header: Word) -> list[_Target]:
    tw = [w for w in content if not w.vertical and ziel_x <= w.x0 <= header.x1 + 60]
    lines: list[list[Word]] = []
    for row in _rows(tw):
        for w in row:
            if lines and lines[-1][-1] in row and 0 <= w.x0 - lines[-1][-1].x1 < 15:
                lines[-1].append(w)
            else:
                lines.append([w])
    # Querschnitt kann quer zur Zeile gedruckt sein („5x10“ unter den Klemmen)
    side = [w for w in content if (not w.vertical or (w.x0 < str_x and _QMM.match(w.text.replace(" ", ""))))
            and qmm_x <= w.x0 < ziel_x]
    out: list[_Target] = []
    taken: set[int] = set()  # quer gedruckter Querschnitt gehört nur zur obersten Zeile, die er überdeckt
    for ln in sorted(lines, key=lambda ln: -ln[0].cy):
        cy = ln[0].cy
        h = max(w.h for w in ln)
        same = [w for w in side if abs(w.cy - cy) < h * 0.8
                or (w.vertical and id(w) not in taken and w.y0 - 2 <= cy <= w.y1 + 2)]
        taken.update(id(w) for w in same if w.vertical)
        nr = " ".join(w.text for w in same if w.x0 >= str_x)
        qm = " ".join(w.text for w in same if w.x0 < str_x)
        text = " ".join(w.text for w in ln)
        y0, y1 = min(w.y0 for w in ln), max(w.y1 for w in ln)
        prev = out[-1] if out else None
        # Fortsetzungszeile (ohne eigene Str.-Nr.) direkt unter einem Zielfeld anhängen
        if prev and not nr and not qm and 0 <= prev.y0 - y1 < h * 1.2:
            prev.text = f"{prev.text} {text}"
            prev.y0 = y0
            continue
        out.append(_Target(text, nr, qm.replace(" ", "") if _QMM.match(qm.replace(" ", "")) else "", y0, y1))
    return out


def _rows(words: list[Word]) -> list[list[Word]]:
    """Waagerechte Wörter zu Textzeilen gruppieren (oben → unten, je Zeile links → rechts)."""
    rows: list[list[Word]] = []
    for w in sorted(words, key=lambda w: -w.cy):
        if rows and abs(rows[-1][0].cy - w.cy) < max(2.5, w.h * 0.45):
            rows[-1].append(w)
        else:
            rows.append([w])
    return [sorted(r, key=lambda w: w.x0) for r in rows]


def _nearest_target(w: Word, targets: list[_Target]) -> _Target | None:
    best, bd = None, 26.0
    for t in targets:
        d = 0.0 if t.y0 <= w.cy <= t.y1 else min(abs(w.cy - t.y0), abs(w.cy - t.y1))
        if d < bd:
            best, bd = t, d
    return best


def _box_gap(a: Word, b: Word) -> float:
    gx = max(0.0, max(a.x0, b.x0) - min(a.x1, b.x1))
    gy = max(0.0, max(a.y0, b.y0) - min(a.y1, b.y1))
    return gx + gy


def _overlap_ratio(a: Word, b: Word) -> float:
    """Überdeckung zweier Boxen quer zu ihrem Abstand (0..1, bezogen auf die kleinere Ausdehnung)."""
    ox = min(a.x1, b.x1) - max(a.x0, b.x0)
    oy = min(a.y1, b.y1) - max(a.y0, b.y0)
    if ox >= oy:  # nebeneinander in y-Richtung → Überdeckung in x
        return max(0.0, ox) / max(1e-6, min(a.x1 - a.x0, b.x1 - b.x0))
    return max(0.0, oy) / max(1e-6, min(a.y1 - a.y0, b.y1 - b.y0))


def _drop_ap_labels(devs: list[_Dev], aps: list) -> tuple[list[_Dev], list[str]]:
    """Beschriftungen von Abgangspunkten („FI1“ neben „S. 2/1“) sind keine eigenen Geräte."""
    out, labels = [], []
    for d in devs:
        twin = any(o is not d and normalize_label(o.bmk) == normalize_label(d.bmk) and "/" in o.bmk and "/" not in d.bmk
                   for o in devs)
        near_ap = any(_box_gap(d.word, a[0]) < 18 for a in aps)
        # Querverweis-Symbol (◇ mit Kennung) unmittelbar neben bzw. über „S. x/y“, Kanten fluchten
        on_ap = any(_box_gap(d.word, a[0]) < 15 and _overlap_ratio(d.word, a[0]) > 0.5 for a in aps)
        if twin or on_ap or (near_ap and _letter(d.bmk) == "FI" and "/" not in d.bmk):
            labels.append(d.bmk)
            continue
        out.append(d)
    return out, labels


def _assign_ratings(devs: list[_Dev], ratings: list[Word]) -> None:
    pairs = []
    has_fi = any(_letter(d.bmk) == "FI" for d in devs)
    for d in devs:
        if _letter(d.bmk) in ("X", "P", "H", "S", "K"):
            continue
        for r in ratings:
            if r.cx > d.word.x1 + 8 and not d.word.vertical:
                continue
            g = _box_gap(d.word, r)
            kind = _rating_kind(r.text)
            if kind in ("rcd", "resid"):
                if _letter(d.bmk) == "FI":
                    g *= 0.7
                elif has_fi:
                    continue
            if r.cy > d.word.cy + 2:  # Bemessung steht im Plan vor (unterhalb) dem Kennzeichen
                g += 60
            if g < 140:
                pairs.append((g, id(d), d, r, kind))
    used: set[int] = set()
    for _, _, d, r, kind in sorted(pairs, key=lambda p: (p[0], p[1])):
        if id(r) in used or kind in d.ratings:
            continue
        if kind in ("charcur", "rcbo") and ({"charcur", "rcbo", "size"} & set(d.ratings)):
            continue
        d.ratings[kind] = r
        used.add(id(r))


def _poles(d: _Dev, nums: list[Word], devs: list[_Dev]) -> str:
    w = d.word
    found: set[str] = set()
    for n in nums:
        if not (w.x0 - 75 <= n.cx <= w.x1 + 4):
            continue
        if abs(n.cy - w.cy) > 45:
            continue
        # gehört die Nummer zu einem näheren Gerät?
        if any(o is not d and o.word.x0 - 75 <= n.cx <= o.word.x1 + 4 and _box_gap(o.word, n) < _box_gap(w, n)
               for o in devs):
            continue
        found.add(n.text)
    odd = len({x for x in found if x in "1357"})
    if not odd:
        return ""
    if "N" in found:
        return {1: "1+N", 3: "3+N"}.get(odd, str(odd))
    return str(odd)


# ---------------------------------------------------------------- Reihen / FI-Zuordnung
def _is_rcd(d: _Dev) -> bool:
    return _letter(d.bmk) == "FI" and "rcbo" not in d.ratings and "charcur" not in d.ratings or (
        _letter(d.bmk) == "F" and "rcd" in d.ratings)


def _assign_rails(layouts: list[_PageLayout]) -> None:
    by_page = {lo.page.index + 1: lo for lo in layouts}
    offset = _sheet_offset(layouts)
    feeds: dict[int, str | None] = {}
    rcds = {normalize_label(d.bmk): (d.bmk, lo.page.index) for lo in layouts for d in lo.devices if _is_rcd(d)}
    for lo in layouts:  # Abgangsverweise auf eine FI-Spalte → Seite wird von diesem FI gespeist
        feed = None
        for lab in lo.ap_labels:  # Abgangspunkt mit FI-Beschriftung („FI1“ → „FI/1“ auf anderer Seite)
            hit = rcds.get(normalize_label(lab))
            if hit and hit[1] != lo.page.index:
                feed = hit[0]
        for _, sheet, col in ([] if feed else lo.aps):
            q = by_page.get(sheet + offset) if offset is not None else None
            if not q or q is lo:
                continue
            rcd = _rcd_in_column(q, col)
            if rcd:
                feed = rcd.bmk
                break
        feeds[lo.page.index] = feed
    first, prev = True, None
    for lo in layouts:
        if not lo.devices:
            continue
        cur = feeds.get(lo.page.index)
        if not cur:
            if first:
                cur = "Einspeisung"
            elif prev and _letter(prev) != "FI" and not (lo.aps or any(_is_rcd(d) for d in lo.devices)):
                cur = prev  # Fortsetzung der Sammelschiene ohne eigenen FI und ohne Verweis
            else:
                cur = f"Seite {lo.page.index + 1}"
        first = False
        devs = sorted(lo.devices, key=lambda d: lo.pos(d.word))
        for i, d in enumerate(devs):
            if _is_rcd(d):
                cur = d.bmk
                if any(o.upstream and o.rail == d.bmk for o in devs[:i]):
                    d.target = None  # Zielfeld beschreibt die Vorsicherung („Vorsicherung FI/1“), nicht den FI
            else:
                # Vorsicherung eines FI: steht vor ihm im selben Zielfeld → gehört in seine Reihe, aber nicht hinter ihn
                nxt = next((o for o in devs[i + 1:] if _is_rcd(o)), None)
                if nxt and d.target is not None and nxt.target is d.target:
                    d.rail, d.upstream = nxt.bmk, True
                    continue
            d.rail = cur
        prev = cur


def _rcd_in_column(lo: _PageLayout, col: int) -> _Dev | None:
    rcds = [d for d in lo.devices if _is_rcd(d)]
    if not rcds:
        return None
    if lo.ruler:
        starts = dict(lo.ruler)
        if col in starts:
            nxt = min((p for c, p in lo.ruler if c > col), default=math.inf)
            inside = [d for d in rcds if starts[col] - 4 <= lo.pos(d.word) < nxt]
            return inside[-1] if inside else None
    return rcds[-1] if len(rcds) == 1 else None


def _sheet_offset(layouts: list[_PageLayout]) -> int | None:
    """Blattnummer → PDF-Seite: Versatz, unter dem sich die Abgangsverweise gegenseitig bestätigen."""
    pages = {lo.page.index + 1: lo for lo in layouts}
    best, best_k = 0, None
    for k in range(0, 9):
        score = 0
        for lo in layouts:
            p = lo.page.index + 1
            for _, sheet, _ in lo.aps:
                q = pages.get(sheet + k)
                if q and q is not lo and any(s + k == p for _, s, _ in q.aps):
                    score += 1
        if score > best:
            best, best_k = score, k
    if best_k is None:  # keine Gegenverweise: Versatz mit den meisten FI-Treffern
        for k in range(0, 9):
            score = sum(1 for lo in layouts for _, s, c in lo.aps
                        if (q := pages.get(s + k)) and q is not lo and _rcd_in_column(q, c))
            if score > best:
                best, best_k = score, k
    return best_k


# ---------------------------------------------------------------- Felder ableiten
def _fill(d: _Dev) -> None:
    L = _letter(d.bmk)
    desc = d.target.text if d.target else ""
    low = desc.lower()
    r = {k: v.text for k, v in d.ratings.items()}
    f: dict = {"bmk": d.bmk, "description": desc, "poles": d.poles,
               "cable_cross_section": d.target.qmm if d.target else ""}
    cat, kind = "sonstiges", "Sonstiges"
    if L == "X":
        cat, kind = "klemme", "Klemme"
    elif any(s in low for s in ("überspann", "ueberspann", "ableiter", "spd", "dehn")):
        cat, kind = "ueberspannung", "Überspannungsschutz"
    elif "rcbo" in r or (L == "FI" and "charcur" in r):
        cat, kind = "schutz", "RCBO"
        if "rcbo" in r:
            m = _RCBO.match(r["rcbo"])
            f["characteristic"], f["rated_current"] = m.group(1).upper(), m.group(2)
            f["rcd_residual_ma"] = residual_ma(m.group(3))
        else:
            f["characteristic"], f["rated_current"] = parse_char_current(r["charcur"])
            f["rcd_residual_ma"] = residual_ma(r.get("resid", "")) or "30"
        f["rcd_type"] = "A"
    elif _is_rcd(d):
        cat, kind = "schutz", "RCD"
        if "rcd" in r:
            m = _RCD.match(r["rcd"])
            f["rated_current"], f["rcd_residual_ma"] = m.group(1), residual_ma(m.group(2))
        else:
            f["rated_current"] = parse_char_current(r.get("current", ""))[1]
            f["rcd_residual_ma"] = residual_ma(r.get("resid", ""))
        f["rcd_type"] = "A"
    elif L == "F":
        cat = "schutz"
        if "size" in r:
            size = r["size"].upper().replace(" ", "")
            kind = "NH" if size.startswith("NH") else "D0" if size.startswith("D0") else "Sonstiges"
            f["characteristic"] = size
            f["rated_current"] = parse_char_current(r.get("current", ""))[1]
        elif "charcur" in r:
            kind = "LS"
            f["characteristic"], f["rated_current"] = parse_char_current(r["charcur"])
        else:
            f["rated_current"] = parse_char_current(r.get("current", ""))[1]
    elif L == "Q":
        cat = "schalter"
        main = "haupt" in low or "einspeis" in low or normalize_label(d.bmk) in ("Q0", "Q1")
        kind = "Hauptschalter" if main else "Lasttrennschalter"
        f["rated_current"] = parse_char_current(r.get("current", r.get("charcur", "")))[1]
    elif L == "K":
        cat, kind = "schalter", "Schütz"
    elif L == "H":
        cat = "melde"
    elif L == "P":
        cat, kind = "messung", "Sonstiges"
    elif L == "S":
        cat = "taster"
    if d.rail and not d.upstream and d.rail != d.bmk and kind not in ("RCD", "RCBO", "Klemme") and _letter(d.rail) in ("FI", "F") \
            and not d.rail.startswith("Seite") and d.rail != "Einspeisung":
        f["rcd_ref"] = d.rail
    f["device_type"] = kind
    d.fields, d.category = f, cat


def _document_meta(pages: list[PageWords]) -> dict:
    """Deckblattangaben („Verteilung:“, „Kunde:“, „Projekt:“ …) aus waagerechten Textzeilen."""
    keys = {"verteilung": "board", "kunde": "customer", "projekt": "name", "projekt-nr.": "number",
            "projektnummer": "number", "ort": "place"}
    found: dict[str, str] = {}
    for p in pages[:3]:
        src = p.upright_from if p.upright_from is not None else p.words  # Schriftfeld ist nicht mitgedreht
        hw = sorted((w for w in src if not w.vertical), key=lambda w: (-round(w.cy / 3), w.x0))
        lines: list[list[Word]] = []
        for w in hw:
            if lines and abs(lines[-1][-1].cy - w.cy) < 3:
                lines[-1].append(w)
            else:
                lines.append([w])
        for ln in lines:
            ln.sort(key=lambda w: w.x0)
            # Schriftfelder haben mehrere „Schlüssel: Wert“-Paare in einer Zeile („Gepr. von: HW  Verteilung: UV 2“)
            for k, w in enumerate(ln):
                if not w.text.endswith(":") or k + 1 >= len(ln):
                    continue
                head = next((h for j in range(max(0, k - 2), k + 1)
                             if (h := _join_line(ln[j:k + 1]).rstrip(":").lower()) in keys), None)
                if head is None:
                    continue
                size = max(w.y1 - w.y0, 4)
                val = [ln[k + 1]]
                for nx in ln[k + 2:]:
                    if nx.text.endswith(":") or nx.x0 - val[-1].x1 > size * 2.5:
                        break
                    val.append(nx)
                if val[0].x0 - w.x1 <= size * 15:
                    found.setdefault(keys[head], _join_line(val))
    project = {k: v for k, v in found.items() if k in ("customer", "name", "number", "place")}
    return {"board": found.get("board", ""), "project": project}


def _join_line(ws: list[Word]) -> str:
    out = ""
    prev = None
    for w in ws:
        if prev is not None and w.x0 - prev.x1 < 1.2:
            out += w.text
        else:
            out += (" " if out else "") + w.text
        prev = w
    return out.strip()


# ---------------------------------------------------------------- Einstiegspunkte
def parse_pdf_text(data: bytes, filename: str = "plan.pdf") -> ImportResult:
    pages = pdf_words(data)
    if text_char_count(pages) < 40:
        raise ImportError_("Das PDF enthält keine (ausreichende) Textebene – bitte die Texterkennung (OCR) verwenden.")
    return analyze(pages, source="pdf_text", filename=filename)


def parse_ocr(data: bytes, kind: str, filename: str = "plan", progress=None) -> ImportResult:
    if not tesseract_available():
        raise ImportError_("Die Texterkennung (Tesseract) ist auf diesem Server nicht installiert.")
    dpi = 300
    images = load_images(data, kind, dpi=dpi)
    pages = []
    for i, img in enumerate(images):
        if progress:
            progress(f"Texterkennung Seite {i + 1} von {len(images)}")
        page_dpi = dpi if kind == "pdf" else _image_dpi(img)
        pages.append(ocr_page(img, i, page_dpi))
    res = analyze(pages, source="ocr", filename=filename)
    res.boards[0].warnings.insert(0, "Per Texterkennung gelesen – Werte bitte besonders sorgfältig prüfen.")
    return res


def _image_dpi(img) -> float:
    dpi = img.info.get("dpi", (0, 0))[0] if isinstance(img.info.get("dpi"), tuple) else 0
    if dpi and 72 <= dpi <= 1200:
        return float(dpi)
    # Fotos ohne Angabe: auf A4-Querformat (842 pt) normieren
    return max(img.size) / 842 * 72
