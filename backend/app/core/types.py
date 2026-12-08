"""Gemeinsame Pydantic-Typen."""
import re
from typing import Annotated

from pydantic import AfterValidator, StringConstraints

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _check_email(v: str) -> str:
    v = v.strip().lower()
    if not _EMAIL_RE.match(v):
        raise ValueError("Ungültige E-Mail-Adresse.")
    return v


# Bewusst tolerant (auch interne Domains wie *.local sind erlaubt)
Email = Annotated[str, StringConstraints(max_length=254), AfterValidator(_check_email)]
