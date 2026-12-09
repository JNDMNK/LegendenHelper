"""Fotos: Ablage, Verkleinerung (EXIF-Drehung übernehmen, Metadaten wie GPS entfernen), Vorschaubilder."""
from __future__ import annotations

import io
import uuid
from pathlib import Path

from fastapi import HTTPException, status
from PIL import Image, ImageOps, UnidentifiedImageError

from ..config import get_settings

MAX_PX = 2000
THUMB_PX = 480


def photo_dir(company_id: uuid.UUID) -> Path:
    d = get_settings().upload_dir / str(company_id) / "photos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def thumb_path(company_id: uuid.UUID, stored_name: str) -> Path:
    return photo_dir(company_id) / f"{Path(stored_name).stem}-t.jpg"


def _open(data: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Das Bild ist beschädigt oder ungültig.") from e
    img = ImageOps.exif_transpose(img)  # Handyfotos richtig herum
    if img.mode != "RGB":
        bg = Image.new("RGB", img.size, (255, 255, 255))
        rgba = img.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[-1])
        img = bg
    return img


def _jpeg(img: Image.Image, max_px: int, quality: int) -> bytes:
    img = img.copy()
    img.thumbnail((max_px, max_px), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=quality, optimize=True, progressive=True)  # ohne EXIF
    return out.getvalue()


def store_photo(company_id: uuid.UUID, data: bytes) -> tuple[str, int, int, int]:
    """Speichert verkleinertes JPEG + Vorschau. Liefert (stored_name, Breite, Höhe, Bytes)."""
    img = _open(data)
    full = _jpeg(img, MAX_PX, 82)
    name = f"{uuid.uuid4().hex}.jpg"
    (photo_dir(company_id) / name).write_bytes(full)
    thumb_path(company_id, name).write_bytes(_jpeg(img, THUMB_PX, 75))
    w, h = Image.open(io.BytesIO(full)).size
    return name, w, h, len(full)


def read_photo(company_id: uuid.UUID, stored_name: str, thumb: bool = False) -> bytes | None:
    p = photo_dir(company_id) / stored_name
    if not p.is_file():
        return None
    if not thumb:
        return p.read_bytes()
    t = thumb_path(company_id, stored_name)
    if not t.is_file():  # z. B. nach Import eines Archivs
        t.write_bytes(_jpeg(Image.open(p), THUMB_PX, 75))
    return t.read_bytes()


def delete_photo_files(company_id: uuid.UUID, stored_name: str) -> None:
    for p in (photo_dir(company_id) / stored_name, thumb_path(company_id, stored_name)):
        p.unlink(missing_ok=True)
