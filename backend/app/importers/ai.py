"""Optionale KI-Auswertung von Verteilerplänen (PDF oder Foto) über die Claude-API von Anthropic.

Nur aktiv, wenn ein Firmen-Admin sie in den Einstellungen einschaltet und einen eigenen API-Schlüssel
hinterlegt (verschlüsselt gespeichert). Der Plan wird dabei an Anthropic übertragen – das steht so auch
in der Oberfläche. Das Ergebnis ist ein Vorschlag und läuft durch dieselbe Prüfansicht wie alle Importe.
"""
from __future__ import annotations

import base64
import io
import json
import logging

from .base import (
    CATEGORY_LABELS,
    DEVICE_TYPES,
    POLES,
    RCD_TYPES,
    ImportedBoard,
    ImportedRow,
    ImportError_,
    ImportResult,
    unique_keys,
)

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5-5"
MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
# Modelle, die serverseitige Ausweichmodelle bei einer Ablehnung unterstützen
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1"}
MAX_PDF_BYTES = 30 * 1024 * 1024

SYSTEM = """Du liest Stromlaufpläne von Elektro-Unterverteilungen (z. B. aus ABB StriePlan, Hager, \
EPLAN oder handgezeichnet) und erstellst daraus die Legende der Verteilung.

Regeln:
- Eine Zeile je Betriebsmittel: Schutzorgane (LS, FI/RCD, FI/LS, Sicherungen NH/D0), Schalter \
(Haupt-, Lasttrennschalter, Schütze, Schaltuhren), Überspannungsableiter, Meldeleuchten, Taster, \
Zähler, Klemmen.
- bmk: Betriebsmittelkennzeichen exakt wie gedruckt (z. B. „-F1“, „1F3“, „FI/2“, „Q1“).
- description: Text aus dem Zielfeld („Zielbezeichnung“) bzw. die Beschriftung des Abgangs.
- rcd_ref: BMK des vorgeschalteten FI/RCD, sonst leer. Bei FI und FI/LS selbst leer.
- rail: Gruppe der Zeile – das BMK des speisenden FI (z. B. „FI/1“), sonst „Einspeisung“.
- characteristic: Auslösecharakteristik (B, C, D, K) bzw. bei Sicherungen die Baugröße (D02, NH00).
- rated_current: Nennstrom in A als Zahl ohne Einheit („16“). rcd_residual_ma: IΔn in mA („30“).
- cable_cross_section: Querschnitt aus der Spalte „qmm“ (z. B. „3x1,5“), sonst leer.
- page: Seite (1-basiert), auf der das Gerät steht.
- Nichts erfinden: Unbekannte Werte als leere Zeichenkette. Unsicherheiten kurz in warnings nennen.
- Reihenfolge wie im Plan (Blatt für Blatt, von links nach rechts)."""

_ROW_PROPS = {
    "page": {"type": "integer"},
    "bmk": {"type": "string"},
    "rcd_ref": {"type": "string"},
    "description": {"type": "string"},
    "device_type": {"type": "string", "enum": DEVICE_TYPES},
    "category": {"type": "string", "enum": list(CATEGORY_LABELS)},
    "characteristic": {"type": "string"},
    "rated_current": {"type": "string"},
    "poles": {"type": "string", "enum": POLES},
    "rcd_residual_ma": {"type": "string"},
    "rcd_type": {"type": "string", "enum": RCD_TYPES},
    "cable_cross_section": {"type": "string"},
    "rail": {"type": "string"},
}
_STR = {"type": "string"}
SCHEMA = {
    "type": "object",
    "properties": {
        "board_name": _STR,
        "project": {"type": "object", "properties": {"name": _STR, "number": _STR, "customer": _STR},
                    "required": ["name", "number", "customer"], "additionalProperties": False},
        "rows": {"type": "array", "items": {"type": "object", "properties": _ROW_PROPS,
                                            "required": list(_ROW_PROPS), "additionalProperties": False}},
        "warnings": {"type": "array", "items": _STR},
    },
    "required": ["board_name", "project", "rows", "warnings"],
    "additionalProperties": False,
}


def _content(data: bytes, file_type: str) -> dict:
    if file_type == "pdf":
        if len(data) > MAX_PDF_BYTES:
            raise ImportError_("Das PDF ist für die KI-Auswertung zu groß (max. 30 MB).")
        return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                "data": base64.standard_b64encode(data).decode()}}
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    img = img.convert("RGB")
    img.thumbnail((2400, 2400))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.standard_b64encode(buf.getvalue()).decode()}}


def _call(api_key: str, model: str, content: dict) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, timeout=900, max_retries=2)
    kwargs = dict(
        model=model,
        max_tokens=64000,
        system=SYSTEM,
        thinking={"type": "adaptive"},
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": [
            content, {"type": "text", "text": "Erstelle die Legende dieser Unterverteilung."}]}],
    )
    try:
        if model in _FALLBACK_MODELS:  # bei einer Ablehnung serverseitig auf ein Ausweichmodell wechseln
            with client.beta.messages.stream(betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                                             **kwargs) as stream:
                msg = stream.get_final_message()
        else:
            with client.messages.stream(**kwargs) as stream:
                msg = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise ImportError_("Der hinterlegte API-Schlüssel wurde abgelehnt. Bitte in den Einstellungen prüfen.") from e
    except anthropic.PermissionDeniedError as e:
        raise ImportError_("Der API-Schlüssel hat keine Berechtigung für dieses Modell.") from e
    except anthropic.RateLimitError as e:
        raise ImportError_("Das Anfragelimit der KI ist erreicht. Bitte später erneut versuchen.") from e
    except anthropic.BadRequestError as e:
        log.warning("KI-Anfrage abgelehnt: %s", e)
        raise ImportError_(f"Die KI-Anfrage wurde abgelehnt: {getattr(e, 'message', e)}") from e
    except anthropic.APIStatusError as e:
        raise ImportError_(f"Der KI-Dienst meldet einen Fehler ({e.status_code}). Bitte später erneut versuchen.") from e
    except anthropic.APIConnectionError as e:
        raise ImportError_("Der KI-Dienst ist nicht erreichbar (Netzwerk/Proxy prüfen).") from e
    if msg.stop_reason == "refusal":
        raise ImportError_("Die KI hat die Auswertung dieses Dokuments abgelehnt.")
    if msg.stop_reason == "max_tokens":
        raise ImportError_("Die Antwort der KI war zu lang. Bitte den Plan in kleineren Teilen hochladen.")
    text = next((b.text for b in msg.content if getattr(b, "type", "") == "text"), "")
    if not text:
        raise ImportError_("Die KI hat kein Ergebnis geliefert.")
    return text


def parse_ai(data: bytes, file_type: str, filename: str, *, api_key: str, model: str = DEFAULT_MODEL) -> ImportResult:
    if not api_key:
        raise ImportError_("Für die KI-Auswertung ist kein API-Schlüssel hinterlegt.")
    raw = _call(api_key, model or DEFAULT_MODEL, _content(data, file_type))
    try:
        out = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ImportError_("Die Antwort der KI war nicht lesbar.") from e
    return to_result(out, filename, model)


def to_result(out: dict, filename: str, model: str = DEFAULT_MODEL) -> ImportResult:
    rows: list[ImportedRow] = []
    rails: list[str] = []
    for r in out.get("rows", []):
        def s(k: str) -> str:
            return str(r.get(k) or "").strip()[:200]

        rail = s("rail") or "Einspeisung"
        if rail not in rails:
            rails.append(rail)
        cat = s("category") if s("category") in CATEGORY_LABELS else "sonstiges"
        dtype = s("device_type") if s("device_type") in DEVICE_TYPES else "Sonstiges"
        rows.append(ImportedRow(
            source_key=s("bmk"), rail=rail, category=cat, bmk=s("bmk"), rcd_ref=s("rcd_ref"),
            description=s("description"), device_type=dtype, characteristic=s("characteristic"),
            rated_current=s("rated_current").removesuffix("A").strip(), poles=s("poles") if s("poles") in POLES else "",
            rcd_residual_ma=s("rcd_residual_ma").lower().removesuffix("ma").strip(),
            rcd_type=s("rcd_type") if s("rcd_type") in RCD_TYPES else "", cable_cross_section=s("cable_cross_section"),
            raw={"seite": int(r.get("page") or 0) or None, "kennung": s("bmk"), "quelle": "ai"},
        ))
    unique_keys(rows)
    name = str(out.get("board_name") or "").strip()[:100] or filename.rsplit(".", 1)[0] or "Verteilung"
    warnings = ["Von der KI ausgewertet – alle Werte bitte am Plan prüfen."]
    warnings += [str(w)[:300] for w in out.get("warnings", [])[:20]]
    project = {k: str(v).strip()[:200] for k, v in (out.get("project") or {}).items() if str(v or "").strip()}
    board = ImportedBoard(key=name, name=name, rails=rails, rows=rows, meta={"source": "ai", "model": model},
                          warnings=warnings)
    return ImportResult(source="ai", boards=[board], project=project)
