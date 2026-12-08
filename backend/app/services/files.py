"""Datei-Uploads: Typprüfung anhand des Inhalts (Magic Bytes), Größenlimit, sichere Ablage."""
from __future__ import annotations

import io
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from PIL import Image, UnidentifiedImageError

from ..config import get_settings

# Erkennung anhand der ersten Bytes – Dateiendung und Content-Type des Clients sind nicht vertrauenswürdig
_SIGNATURES: list[tuple[str, bytes]] = [
    ("png", b"\x89PNG\r\n\x1a\n"),
    ("jpeg", b"\xff\xd8\xff"),
    ("pdf", b"%PDF-"),
    ("zip", b"PK\x03\x04"),
    ("webp", b"RIFF"),
]


def sniff_type(head: bytes) -> str | None:
    for kind, sig in _SIGNATURES:
        if head.startswith(sig):
            if kind == "webp" and head[8:12] != b"WEBP":
                continue
            return kind
    return None


@dataclass
class CheckedUpload:
    data: bytes
    kind: str
    filename: str


async def read_checked(file: UploadFile, allowed: set[str], max_mb: int | None = None) -> CheckedUpload:
    limit = (max_mb or get_settings().max_upload_mb) * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"Datei zu groß (max. {limit // 1048576} MB).")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Die Datei ist leer.")
    kind = sniff_type(data[:16])
    if kind not in allowed:
        names = ", ".join(sorted(k.upper() for k in allowed))
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"Dateityp nicht erlaubt. Erlaubt: {names}.")
    name = Path(file.filename or "datei").name[:200]
    return CheckedUpload(data=data, kind=kind, filename=name)


def normalize_logo(data: bytes, max_px: int = 1200) -> bytes:
    """Bild prüfen und als PNG neu kodieren (entfernt Metadaten/eingebettete Inhalte)."""
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Das Bild ist beschädigt oder ungültig.") from e
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    img.thumbnail((max_px, max_px))
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def company_template_dir(company_id: uuid.UUID) -> Path:
    d = get_settings().template_dir / str(company_id)
    d.mkdir(parents=True, exist_ok=True)
    return d
