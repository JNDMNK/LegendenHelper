"""E-Mail-Versand. Ohne SMTP-Konfiguration wird der Inhalt nur ins Log geschrieben."""
from __future__ import annotations

import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr

from ..config import get_settings

log = logging.getLogger("legendenhelper.mail")


class MailError(Exception):
    """Versand fehlgeschlagen; die Meldung ist für Nutzer gedacht."""


@dataclass
class Attachment:
    filename: str
    data: bytes
    maintype: str = "application"
    subtype: str = "pdf"


def mail_enabled() -> bool:
    return bool(get_settings().smtp_host)


def _deliver(msg: EmailMessage) -> None:
    s = get_settings()
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30) as smtp:
        if s.smtp_starttls:
            smtp.starttls()
        if s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password or "")
        smtp.send_message(msg)


def send_mail(to: str, subject: str, body: str) -> bool:
    s = get_settings()
    if not s.smtp_host:
        log.warning("SMTP nicht konfiguriert – E-Mail an %s nicht gesendet.\nBetreff: %s\n%s", to, subject, body)
        return False
    msg = EmailMessage()
    msg["From"] = s.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        _deliver(msg)
        return True
    except Exception:  # noqa: BLE001
        log.exception("E-Mail-Versand an %s fehlgeschlagen", to)
        return False


def send_document_mail(*, to: list[str], cc: list[str], subject: str, body: str, attachments: list[Attachment],
                       sender_name: str = "", reply_to: str = "") -> None:
    """Versendet eine E-Mail mit Anhängen. Wirft MailError, wenn SMTP fehlt oder der Versand scheitert."""
    s = get_settings()
    if not s.smtp_host:
        raise MailError("E-Mail-Versand ist nicht eingerichtet (SMTP in der .env konfigurieren).")
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, s.smtp_from)) if sender_name else s.smtp_from
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if reply_to:
        msg["Reply-To"] = reply_to
    msg["Subject"] = subject
    msg.set_content(body)
    for a in attachments:
        msg.add_attachment(a.data, maintype=a.maintype, subtype=a.subtype, filename=a.filename)
    try:
        _deliver(msg)
    except smtplib.SMTPRecipientsRefused as e:
        raise MailError("Der Mailserver hat Empfänger abgelehnt: " + ", ".join(e.recipients)) from e
    except smtplib.SMTPAuthenticationError as e:
        log.exception("SMTP-Anmeldung fehlgeschlagen")
        raise MailError("Anmeldung am Mailserver fehlgeschlagen (SMTP_USER/SMTP_PASSWORD prüfen).") from e
    except Exception as e:  # noqa: BLE001
        log.exception("E-Mail-Versand an %s fehlgeschlagen", to)
        raise MailError("E-Mail konnte nicht gesendet werden (Mailserver nicht erreichbar oder Fehler).") from e
