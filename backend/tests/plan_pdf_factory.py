"""Erzeugt synthetische Verteilerplan-PDFs im StriePlan-Layout (ohne Kundendaten) für die Tests.

Blatt 1 (PDF-Seite 2): waagerechte Gerätebeschriftung, Einspeisung + FI.
Blatt 2 (PDF-Seite 3, /Rotate 90): senkrechte (gedrehte) Beschriftung, Abgangsverweis auf den FI von Blatt 1,
Zielfeld über zwei Zeilen und eine über zwei Zeilen gesetzte FI/LS-Bemessung („B16/“ + „0,03“).
"""
from __future__ import annotations

W, H = 595, 842


class _Page:
    def __init__(self, rotate: int = 0):
        self.rotate = rotate
        self.ops: list[str] = []

    def text(self, x: float, y: float, s: str, size: float = 7, vertical: bool = False) -> None:
        esc = s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        m = f"0 1 -1 0 {x:.1f} {y:.1f}" if vertical else f"1 0 0 1 {x:.1f} {y:.1f}"
        self.ops.append(f"BT /F1 {size} Tf {m} Tm ({esc}) Tj ET")

    def line(self, x0, y0, x1, y1) -> None:
        self.ops.append(f"{x0} {y0} m {x1} {y1} l S")


def _header(p: _Page, sheet: int) -> None:
    p.text(140, 780, "VERTEILUNG", 8)
    p.text(357, 780, "qmm", 6)
    p.text(376, 780, "Symb", 6)
    p.text(401, 784, "Str.", 6)
    p.text(402, 776, "Nr.", 6)
    p.text(447, 780, "Zielbezeichnung", 8)
    p.line(20, 770, 575, 770)
    p.text(540, 60, f"Bl. {sheet}", 6, vertical=True)  # Schriftfeld (gedreht wie im Original)


def _ruler(p: _Page, starts: dict[int, float]) -> None:
    for col, y in starts.items():
        p.text(48, y, str(col), 6, vertical=True)


def _target(p: _Page, y: float, nr: str, text: str, qmm: str = "", more: str = "") -> None:
    if qmm:
        p.text(359, y, qmm, 6)
    p.text(404, y, nr, 7)
    p.text(427, y, text, 7)
    if more:
        p.text(427, y - 10, more, 7)


def _terminals(p: _Page, x: float, y: float, poles: list[str]) -> None:
    for i, t in enumerate(poles):
        p.text(x, y - 11 * i, t, 6)


def sheet1() -> _Page:
    p = _Page()
    _header(p, 1)
    _ruler(p, {1: 44, 2: 200, 3: 300, 4: 420, 5: 560})
    # Hauptschalter
    p.text(61, 100, "63A", 7)
    p.text(115, 122, "Q1", 7)
    _terminals(p, 105, 140, ["1", "3", "5", "N"])
    _target(p, 120, "0", "Einspeisung", "5x16")
    # Überspannungsableiter
    p.text(115, 240, "F001", 7)
    _target(p, 238, "0", "Überspannungsschutz")
    # Vorsicherung
    p.text(61, 318, "D02", 7)
    p.text(61, 308, "35A", 7)
    p.text(115, 345, "F01", 7)
    _terminals(p, 105, 360, ["1", "3", "5"])
    # FI mit Abgangspunkt zu Blatt 2
    p.text(150, 430, "40/0,03", 7)
    p.text(209, 470, "FI/1", 7)
    _terminals(p, 199, 480, ["1", "3", "5", "N"])
    _target(p, 466, "1", "FI-Kreis 1")
    p.text(250, 500, "FI1", 6, vertical=True)
    p.text(262, 500, "S.", 6, vertical=True)
    p.text(262, 512, "2/1", 6, vertical=True)
    # Klemmleiste
    p.text(333, 600, "X0", 7)
    return p


def sheet2() -> _Page:
    p = _Page(rotate=90)
    _header(p, 2)
    _ruler(p, {1: 44, 2: 210, 3: 330, 4: 450, 5: 570})
    # Einspeisung über Abgangsverweis von Blatt 1, Spalte 4 (FI/1)
    p.text(250, 70, "S.", 6, vertical=True)
    p.text(250, 82, "1/4", 6, vertical=True)
    rows = [
        (150, "F1", "B16", ["1", "N"], ("1", "Licht Küche", "3x1,5", "")),
        (270, "F2", "B16", ["1", "N"], ("2", "Steckdosen Bad", "3x2,5", "und Flur")),
        (400, "F3", "C16", ["1", "3", "5"], ("3", "Herd", "5x2,5", "")),
    ]
    for y, bmk, rating, poles, tgt in rows:
        p.text(90, y - 60, rating, 7, vertical=True)
        p.text(138, y - 10, bmk, 7, vertical=True)
        _terminals(p, 116, y + 6, poles)
        _target(p, y - 4, tgt[0], tgt[1], tgt[2], tgt[3])
    # FI/LS über zwei Zeilen
    p.text(61, 535, "B16/", 7)
    p.text(61, 525, "0,03", 7)
    p.text(115, 548, "F4", 7)
    _terminals(p, 105, 560, ["1", "N"])
    _target(p, 546, "4", "Außensteckdose", "3x2,5")
    return p


def cover() -> _Page:
    p = _Page()
    p.text(140, 716, "Schaltung Verteilerplan", 16)
    for y, k, v in [(628, "Kunde:", "Musterkunde GmbH"), (588, "Projekt:", "Musterhaus"),
                    (544, "Projekt-Nr.:", "4711"), (420, "Verteilung:", "UV Muster")]:
        p.text(105, y, k, 10)
        p.text(229, y, v, 10)
    return p


def plan_pdf(pages: list[_Page] | None = None) -> bytes:
    pages = pages if pages is not None else [cover(), sheet1(), sheet2()]
    objs: list[bytes] = []

    def add(b: str | bytes) -> int:
        objs.append(b.encode("latin-1") if isinstance(b, str) else b)
        return len(objs)

    add("<< /Type /Catalog /Pages 2 0 R >>")
    add("")  # Platzhalter Pages
    font = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    kids = []
    for pg in pages:
        stream = "\n".join(["0.5 w"] + pg.ops).encode("latin-1")
        c = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        rot = f" /Rotate {pg.rotate}" if pg.rotate else ""
        kids.append(add(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}]{rot} "
                        f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {c} 0 R >>"))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def scan_png(page_index: int = 1, dpi: int = 300) -> bytes:
    """Eine Planseite als Bild „eingescannt“ (für OCR-Tests)."""
    import io

    import pypdfium2 as pdfium

    img = pdfium.PdfDocument(plan_pdf())[page_index].render(scale=dpi / 72).to_pil().convert("L")
    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(dpi, dpi))
    return buf.getvalue()


def image_only_pdf() -> bytes:
    """PDF ohne Textebene (nur ein Bild) – muss auf OCR umgeleitet werden."""
    import io

    from PIL import Image

    img = Image.open(io.BytesIO(scan_png(1, 150))).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PDF", resolution=150)
    return buf.getvalue()
