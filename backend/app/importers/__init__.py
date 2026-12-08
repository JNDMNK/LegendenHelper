"""Import-Adapter. Jeder Adapter erkennt seine Dateien und liefert ein ``ImportResult``.

Neue Quellen (PDF-Textebene, OCR, KI) werden in ``ADAPTERS`` registriert (Meilenstein 5).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .base import ImportError_, ImportResult
from .strieplan import looks_like_strieplan, parse_strieplan


@dataclass(frozen=True)
class Adapter:
    kind: str
    label: str
    detect: Callable[[str, bytes], bool]
    parse: Callable[[bytes], ImportResult]


ADAPTERS: list[Adapter] = [
    Adapter("strieplan", "ABB StriePlan (.e-design)", looks_like_strieplan, parse_strieplan),
]


def find_adapter(filename: str, data: bytes) -> Adapter:
    for a in ADAPTERS:
        if a.detect(filename, data[:16]):
            return a
    raise ImportError_("Dieses Dateiformat wird (noch) nicht unterstützt. Erwartet wird ein StriePlan-Projekt (.e-design).")


def adapter_by_kind(kind: str) -> Adapter:
    for a in ADAPTERS:
        if a.kind == kind:
            return a
    raise ImportError_(f"Unbekannter Importtyp: {kind}")


__all__ = ["ADAPTERS", "Adapter", "ImportError_", "ImportResult", "adapter_by_kind", "find_adapter"]
