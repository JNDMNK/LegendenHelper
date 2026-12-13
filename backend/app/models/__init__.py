"""SQLAlchemy-Modelle.

Mandantenfähige Tabellen tragen eine ``company_id`` und werden per RLS geschützt.
"""
from __future__ import annotations

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base

JsonType = JSON().with_variant(JSONB(), "postgresql")


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class CompanyRole(str, enum.Enum):
    admin = "admin"
    projektleiter = "projektleiter"
    monteur = "monteur"
    leser = "leser"


class ProjectRole(str, enum.Enum):
    projektleiter = "projektleiter"
    monteur = "monteur"
    leser = "leser"


class ProjectStatus(str, enum.Enum):
    angebot = "angebot"
    in_arbeit = "in_arbeit"
    abgeschlossen = "abgeschlossen"
    archiviert = "archiviert"


class NetForm(str, enum.Enum):
    TN_C = "TN-C"
    TN_S = "TN-S"
    TN_C_S = "TN-C-S"
    TT = "TT"
    IT = "IT"


def _enum(e: type[enum.Enum], name: str) -> Enum:
    return Enum(e, name=name, values_callable=lambda x: [m.value for m in x], native_enum=False, length=20)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Company(TimestampMixin, Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    street: Mapped[str] = mapped_column(String(200), default="")
    zip_code: Mapped[str] = mapped_column(String(20), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    fax: Mapped[str] = mapped_column(String(50), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    website: Mapped[str] = mapped_column(String(200), default="")
    logo_path: Mapped[str | None] = mapped_column(String(300))
    # Einstellungen (Grenzwerte, Leitungs-Vorbelegung, KI usw.) – Schema in services/settings.py
    settings: Mapped[dict] = mapped_column(JsonType, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    users: Mapped[list[User]] = relationship(back_populates="company")


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    # NULL nur beim Superadmin
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(300))
    is_superadmin: Mapped[bool] = mapped_column(Boolean, default=False)
    role: Mapped[CompanyRole] = mapped_column(_enum(CompanyRole, "company_role"), default=CompanyRole.leser)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    totp_secret_enc: Mapped[str | None] = mapped_column(String(500))
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # persönlicher Kalender-Abo-Link (nur Hash gespeichert)
    calendar_token_hash: Mapped[str | None] = mapped_column(String(128), unique=True, index=True)

    company: Mapped[Company | None] = relationship(back_populates="users")


class AuthSession(Base):
    """Serverseitige Login-Session. Im Cookie steht nur ein Zufallstoken, gespeichert wird dessen Hash."""

    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    mfa_pending: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(300), default="")

    user: Mapped[User] = relationship()


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Customer(TimestampMixin, Base):
    """Kunde der Firma (Auftraggeber); Projekte übernehmen die Daten als Kopie und behalten den Verweis."""

    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    customer_number: Mapped[str] = mapped_column(String(50), default="")
    street: Mapped[str] = mapped_column(String(200), default="")
    zip_code: Mapped[str] = mapped_column(String(20), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    contact: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    email: Mapped[str] = mapped_column(String(254), default="")
    note: Mapped[str] = mapped_column(String(1000), default="")


class Project(TimestampMixin, Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    number: Mapped[str] = mapped_column(String(50), default="")
    customer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), index=True)
    customer_number: Mapped[str] = mapped_column(String(50), default="")  # Kunden-Nr. (Stand beim Übernehmen)
    customer: Mapped[str] = mapped_column(String(200), default="")
    customer_street: Mapped[str] = mapped_column(String(200), default="")
    customer_zip: Mapped[str] = mapped_column(String(20), default="")
    customer_city: Mapped[str] = mapped_column(String(100), default="")
    street: Mapped[str] = mapped_column(String(200), default="")
    zip_code: Mapped[str] = mapped_column(String(20), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    status: Mapped[ProjectStatus] = mapped_column(_enum(ProjectStatus, "project_status"), default=ProjectStatus.in_arbeit)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    members: Mapped[list[ProjectMember]] = relationship(back_populates="project", cascade="all, delete-orphan")
    distributions: Mapped[list[Distribution]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="Distribution.name"
    )


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[ProjectRole] = mapped_column(_enum(ProjectRole, "project_role"))

    project: Mapped[Project] = relationship(back_populates="members")
    user: Mapped[User] = relationship()


class Distribution(TimestampMixin, Base):
    """Unterverteilung (UV) bzw. Hauptverteilung."""

    __tablename__ = "distributions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))  # z. B. „UV-EG-01“
    location: Mapped[str] = mapped_column(String(200), default="")  # Standort
    room: Mapped[str] = mapped_column(String(200), default="")
    feed: Mapped[str] = mapped_column(String(200), default="")  # Einspeisung
    net_form: Mapped[NetForm] = mapped_column(_enum(NetForm, "net_form"), default=NetForm.TN_S)
    meter_number: Mapped[str] = mapped_column(String(100), default="")
    meter_reading: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    # Herkunft beim Strieplan-Import (für erneuten Import / Diff)
    source_key: Mapped[str | None] = mapped_column(String(200))
    # Kopfdaten der Legende
    legend_installer: Mapped[str] = mapped_column(String(200), default="", server_default="")  # Monteur
    legend_date: Mapped[str] = mapped_column(String(20), default="", server_default="")  # ISO-Datum

    project: Mapped[Project] = relationship(back_populates="distributions")
    rails: Mapped[list[Rail]] = relationship(
        back_populates="distribution", cascade="all, delete-orphan", order_by="Rail.position"
    )
    circuits: Mapped[list[Circuit]] = relationship(
        back_populates="distribution", cascade="all, delete-orphan", order_by="Circuit.position"
    )


class Rail(TimestampMixin, Base):
    """Reihe / Hutschiene innerhalb einer Verteilung."""

    __tablename__ = "rails"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    distribution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributions.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)

    distribution: Mapped[Distribution] = relationship(back_populates="rails")


class Circuit(TimestampMixin, Base):
    """Eine Zeile der Legende: Schutzorgan / Stromkreis."""

    __tablename__ = "circuits"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    distribution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributions.id", ondelete="CASCADE"), index=True)
    rail_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rails.id", ondelete="SET NULL"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)

    bmk: Mapped[str] = mapped_column(String(50), default="")  # Spalte F, z. B. -F1 / 1F3
    rcd_ref: Mapped[str] = mapped_column(String(50), default="")  # Spalte FI: vorgeschalteter FI
    description: Mapped[str] = mapped_column(String(300), default="")  # Bezeichnung / Verbraucher
    room: Mapped[str] = mapped_column(String(200), default="")
    device_type: Mapped[str] = mapped_column(String(30), default="LS")  # LS, RCD, RCBO, NH, …
    characteristic: Mapped[str] = mapped_column(String(20), default="")  # B, C, D, gG …
    rated_current: Mapped[str] = mapped_column(String(20), default="")  # In in A
    poles: Mapped[str] = mapped_column(String(10), default="")  # 1, 1+N, 2, 3, 3+N, 4
    rcd_residual_ma: Mapped[str] = mapped_column(String(20), default="")  # IΔn in mA
    rcd_type: Mapped[str] = mapped_column(String(10), default="")  # A, F, B, AC
    cable_type: Mapped[str] = mapped_column(String(50), default="")  # z. B. NYM-J
    cable_cross_section: Mapped[str] = mapped_column(String(30), default="")  # z. B. 3x1,5
    cable_suggested: Mapped[bool] = mapped_column(Boolean, default=False)  # Leitung nur vorgeschlagen
    # abweichende Absicherung fürs Messprotokoll (z. B. Vorsicherung 35 A gG vor einem 63-A-Hauptschalter)
    protocol_rated_current: Mapped[str] = mapped_column(String(20), default="")
    protocol_characteristic: Mapped[str] = mapped_column(String(20), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # nicht in der Legende ausgeben
    phase: Mapped[str] = mapped_column(String(10), default="")  # L1, L2, L3, L1-L3 (Drehstrom)
    modules: Mapped[str] = mapped_column(String(10), default="")  # Breite in TE (leer = aus Polzahl)
    # Import-Zuordnung (stabiler Schlüssel für Re-Import/Diff) und Rohdaten
    source_key: Mapped[str | None] = mapped_column(String(200), index=True)
    source_data: Mapped[dict] = mapped_column(JsonType, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)

    distribution: Mapped[Distribution] = relationship(back_populates="circuits")


class ChangeLog(Base):
    """Änderungsverlauf der Legende (und später des Messprotokolls): wer, wann, was."""

    __tablename__ = "change_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    distribution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributions.id", ondelete="CASCADE"), index=True)
    entity_type: Mapped[str] = mapped_column(String(30))  # circuit | rail | legend_header
    entity_id: Mapped[str] = mapped_column(String(64), default="")
    entity_label: Mapped[str] = mapped_column(String(200), default="")  # z. B. BMK zum Zeitpunkt der Änderung
    action: Mapped[str] = mapped_column(String(20))  # create | update | delete | move | duplicate
    changes: Mapped[dict] = mapped_column(JsonType, default=dict)  # {feld: [alt, neu]}
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    user_email: Mapped[str] = mapped_column(String(254), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class Inspection(TimestampMixin, Base):
    """Prüfprotokoll (Erst- oder Wiederholungsprüfung) einer Verteilung."""

    __tablename__ = "inspections"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    distribution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributions.id", ondelete="CASCADE"), index=True)
    number: Mapped[str] = mapped_column(String(50), default="")  # „Nr.“ des Protokolls
    status: Mapped[str] = mapped_column(String(20), default="entwurf")  # entwurf | abgeschlossen
    header: Mapped[dict] = mapped_column(JsonType, default=dict)  # Kopfdaten, Besichtigen/Erproben, Ergebnis
    signatures: Mapped[dict] = mapped_column(JsonType, default=dict)  # pruefer / auftraggeber
    snapshot: Mapped[dict] = mapped_column(JsonType, default=dict)  # Stand der Stromkreise beim Abschluss
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by_email: Mapped[str] = mapped_column(String(254), default="")

    measurements: Mapped[list[Measurement]] = relationship(back_populates="inspection", cascade="all, delete-orphan")


class Measurement(Base):
    """Messwerte eines Stromkreises in einem Prüfprotokoll."""

    __tablename__ = "measurements"
    __table_args__ = (UniqueConstraint("inspection_id", "circuit_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    inspection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inspections.id", ondelete="CASCADE"), index=True)
    circuit_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("circuits.id", ondelete="SET NULL"), index=True)
    label: Mapped[str] = mapped_column(String(300), default="")  # BMK + Bezeichnung (falls die Zeile gelöscht wird)
    values: Mapped[dict] = mapped_column(JsonType, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by_email: Mapped[str] = mapped_column(String(254), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    inspection: Mapped[Inspection] = relationship(back_populates="measurements")


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    user_email: Mapped[str] = mapped_column(String(254), default="")
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity_type: Mapped[str] = mapped_column(String(50), default="")
    entity_id: Mapped[str] = mapped_column(String(64), default="")
    details: Mapped[dict] = mapped_column(JsonType, default=dict)
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


# Tabellen mit company_id, die per RLS geschützt werden
TENANT_TABLES = ["projects", "project_members", "distributions", "rails", "circuits", "change_log", "inspections",
                 "measurements", "measuring_devices", "customers"]


class MeasuringDevice(TimestampMixin, Base):
    """Messgerät der Firma; wird im Prüfprotokoll unter „Verwendete Messgeräte“ ausgewählt."""

    __tablename__ = "measuring_devices"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    manufacturer: Mapped[str] = mapped_column(String(100))  # Fabrikat
    model: Mapped[str] = mapped_column(String(100))  # Typ
    serial_number: Mapped[str] = mapped_column(String(100), default="")
    calibrated_until: Mapped[date | None] = mapped_column(Date)  # nächste Kalibrierung fällig
    note: Mapped[str] = mapped_column(String(500), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ImportFile(Base):
    """Hochgeladene Originaldatei eines Imports (versioniert, wird nie überschrieben)."""

    __tablename__ = "import_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # strieplan | pdf | ocr | ki
    filename: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(100))  # Dateiname im Upload-Verzeichnis
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    meta: Mapped[dict] = mapped_column(JsonType, default=dict)  # Verteiler, Projektdaten aus der Quelle
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    uploaded_by_email: Mapped[str] = mapped_column(String(254), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportApplication(Base):
    """Übernahme eines Verteilers aus einer Importdatei in eine UV (= Version der Legende aus dem Import)."""

    __tablename__ = "import_applications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    import_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("import_files.id", ondelete="CASCADE"), index=True)
    distribution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributions.id", ondelete="CASCADE"), index=True)
    board_key: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, default=1)
    summary: Mapped[dict] = mapped_column(JsonType, default=dict)
    applied_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    applied_by_email: Mapped[str] = mapped_column(String(254), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    import_file: Mapped[ImportFile] = relationship()


class Photo(Base):
    """Foto zu einer Verteilung, optional einem Stromkreis zugeordnet (z. B. Ansicht innen, Typenschild, Mangel)."""

    __tablename__ = "photos"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    distribution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributions.id", ondelete="CASCADE"), index=True)
    circuit_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("circuits.id", ondelete="SET NULL"), index=True)
    stored_name: Mapped[str] = mapped_column(String(100))  # <32 hex>.jpg im Foto-Verzeichnis der Firma
    caption: Mapped[str] = mapped_column(String(300), default="")
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    size: Mapped[int] = mapped_column(Integer, default=0)
    in_report: Mapped[bool] = mapped_column(Boolean, default=True)  # im Prüfprotokoll-PDF anhängen
    created_by_email: Mapped[str] = mapped_column(String(254), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class Defect(TimestampMixin, Base):
    """Mangel: automatisch aus einem Prüfprotokoll (Grenzwert, Besichtigung „nicht i. O.“) oder manuell erfasst."""

    __tablename__ = "defects"
    __table_args__ = (UniqueConstraint("distribution_id", "source_key"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    distribution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributions.id", ondelete="CASCADE"), index=True)
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("inspections.id", ondelete="CASCADE"),
                                                           index=True)
    # Herkunft: „<inspection>:m:<circuit>“, „<inspection>:c:<abschnitt>:<punkt>“, „<inspection>:h:maengel“,
    # „manual:<uuid>“ – stabil, damit der Status beim erneuten Abgleich erhalten bleibt
    source_key: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="manuell")  # grenzwert | besichtigung | freitext | manuell
    location: Mapped[str] = mapped_column(String(300), default="")  # Stromkreis / Prüfpunkt
    text: Mapped[str] = mapped_column(String(2000), default="")
    status: Mapped[str] = mapped_column(String(20), default="offen")  # offen | behoben
    note: Mapped[str] = mapped_column(String(1000), default="")
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fixed_by_email: Mapped[str] = mapped_column(String(254), default="")
    created_by_email: Mapped[str] = mapped_column(String(254), default="")


class LegendTemplate(TimestampMixin, Base):
    """Vorlage einer Legende (Reihen + Zeilen) zum Wiederverwenden in neuen Verteilungen."""

    __tablename__ = "legend_templates"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(1000), default="")
    data: Mapped[dict] = mapped_column(JsonType, default=dict)  # {"rails": [{name, circuits: [...]}]}
    circuit_count: Mapped[int] = mapped_column(Integer, default=0)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_by_email: Mapped[str] = mapped_column(String(254), default="")
