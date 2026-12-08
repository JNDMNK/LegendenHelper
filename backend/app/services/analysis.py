"""Auswertung hochgeladener Pläne (PDF/Bild) im Hintergrund: Textebene, Texterkennung oder KI.

Die Auswertung kann – je nach Weg – Sekunden bis Minuten dauern und läuft deshalb in einem Arbeits-Thread.
Der Status steht in ``ImportFile.meta`` („processing“ → „ready“/„error“); die Oberfläche fragt ihn ab.
"""
from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from ..core.security import decrypt_secret
from ..db import SessionLocal, set_tenant, system_session
from ..importers import ai as ai_adapter
from ..importers import document as doc
from ..importers.base import ImportError_, ImportResult
from ..models import Company, ImportFile
from . import importing as svc

log = logging.getLogger(__name__)

METHODS = {"auto": "Automatisch", "text": "PDF-Textebene", "ocr": "Texterkennung (OCR)", "ai": "KI-Auswertung"}
SYNC = False  # Tests: Auswertung direkt im Request ausführen
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="plan-import")


# ---------------------------------------------------------------- Einstellungen
def ai_settings(company: Company | None) -> dict:
    s = (company.settings or {}) if company else {}
    return {"enabled": bool(s.get("ai_enabled")), "model": s.get("ai_model") or ai_adapter.DEFAULT_MODEL,
            "key_set": bool(s.get("ai_key_enc"))}


def ai_ready(company: Company | None) -> bool:
    st = ai_settings(company)
    return st["enabled"] and st["key_set"]


def available_methods(company: Company | None) -> dict:
    return {"auto": True, "text": True, "ocr": doc.tesseract_available(), "ai": ai_ready(company)}


# ---------------------------------------------------------------- Auswertung
def analyze_document(data: bytes, file_type: str, filename: str, method: str, company: Company | None,
                     progress=None) -> tuple[ImportResult, str]:
    """Liefert (Ergebnis, tatsächlich verwendeter Weg)."""
    if method == "ai":
        if not ai_ready(company):
            raise ImportError_("Die KI-Auswertung ist für diese Firma nicht eingeschaltet oder es fehlt der API-Schlüssel.")
        s = company.settings or {}
        key = decrypt_secret(s.get("ai_key_enc", "")) or ""
        if progress:
            progress("KI wertet den Plan aus …")
        return ai_adapter.parse_ai(data, file_type, filename, api_key=key, model=s.get("ai_model") or ""), "ai"
    if method == "ocr":
        return doc.parse_ocr(data, file_type, filename, progress), "ocr"
    if method == "text":
        if file_type != "pdf":
            raise ImportError_("Bilder haben keine Textebene – bitte Texterkennung (OCR) oder KI wählen.")
        return doc.parse_pdf_text(data, filename), "pdf_text"
    # automatisch: Textebene, sonst Texterkennung
    if file_type == "pdf":
        try:
            res = doc.parse_pdf_text(data, filename)
            if res.boards and res.boards[0].rows:
                return res, "pdf_text"
            reason = "In der Textebene wurden keine Betriebsmittel erkannt"
        except ImportError_ as e:
            reason = str(e).split(" – ")[0]
        if not doc.tesseract_available():
            raise ImportError_(f"{reason}. Die Texterkennung ist auf diesem Server nicht installiert"
                               + (" – bitte die KI-Auswertung verwenden." if ai_ready(company) else "."))
        res = doc.parse_ocr(data, file_type, filename, progress)
        res.boards[0].warnings.insert(0, f"{reason} – automatisch auf Texterkennung umgeschaltet.")
        return res, "ocr"
    if not doc.tesseract_available():
        raise ImportError_("Die Texterkennung ist auf diesem Server nicht installiert"
                           + (" – bitte die KI-Auswertung verwenden." if ai_ready(company) else "."))
    return doc.parse_ocr(data, file_type, filename, progress), "ocr"


def submit(import_id: uuid.UUID, company_id: uuid.UUID, method: str) -> None:
    if SYNC:
        run(import_id, company_id, method)
    else:
        _executor.submit(run, import_id, company_id, method)


def _update(db, imp: ImportFile, **meta) -> None:
    imp.meta = {**(imp.meta or {}), **meta}
    db.commit()


def run(import_id: uuid.UUID, company_id: uuid.UUID, method: str) -> None:
    db = SessionLocal()
    set_tenant(db, company_id)
    try:
        imp = db.get(ImportFile, import_id)
        if imp is None:
            return
        company = db.get(Company, company_id)
        try:
            data = svc.file_path(imp).read_bytes()
            result, kind = analyze_document(data, imp.meta.get("file_type", "pdf"), imp.filename, method, company,
                                            progress=lambda m: _update(db, imp, progress=m))
            imp.kind = kind
            svc.save_result(imp, result)
            meta = {k: v for k, v in (imp.meta or {}).items() if k not in ("error", "progress", "edited")}
            imp.meta = {**meta, "status": "ready", "kind": kind, "project": result.project,
                        "warnings": result.warnings, "boards": svc.board_summaries(result)}
        except ImportError_ as e:
            imp.meta = {**(imp.meta or {}), "status": "error", "error": str(e), "progress": ""}
        except Exception:  # noqa: BLE001 – unerwartete Fehler nicht im Thread verlieren
            log.exception("Auswertung von Import %s fehlgeschlagen", import_id)
            imp.meta = {**(imp.meta or {}), "status": "error", "progress": "",
                        "error": "Die Datei konnte nicht ausgewertet werden. Bitte einen anderen Weg (OCR/KI) wählen."}
        db.commit()
    finally:
        db.close()


def recover_stale() -> None:
    """Nach einem Neustart: abgebrochene Auswertungen als fehlgeschlagen markieren."""
    with system_session() as db:
        for imp in db.scalars(select(ImportFile)):
            if (imp.meta or {}).get("status") == "processing":
                imp.meta = {**imp.meta, "status": "error", "progress": "",
                            "error": "Die Auswertung wurde durch einen Neustart unterbrochen. Bitte erneut starten."}
