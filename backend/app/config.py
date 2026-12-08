"""Zentrale Konfiguration – alle Werte kommen aus Umgebungsvariablen (siehe .env.example)."""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "LegendenHelper"
    # wird beim Image-Bau gesetzt (APP_VERSION, z. B. 0.8.3); lokal „dev“
    app_version: str = "dev"
    environment: str = Field("production", description="production | development | test")

    # Datenbank (SQLAlchemy-URL, psycopg3)
    database_url: str = "postgresql+psycopg://legendenhelper:legendenhelper@db:5432/legendenhelper"

    # Kryptografie / Cookies
    secret_key: str = "CHANGE-ME"
    cookie_secure: bool = True
    session_hours: int = 12
    session_remember_days: int = 30

    # Öffentliche URL (für Links in E-Mails, z. B. Passwort-Reset)
    public_base_url: str = "http://localhost:8080"

    # Dateien
    data_dir: Path = Path("/data")
    max_upload_mb: int = 50

    # Login-Schutz
    login_rate_limit: int = 10  # Versuche …
    login_rate_window_s: int = 900  # … pro Zeitfenster und IP bzw. E-Mail

    # Erster Superadmin (wird nur angelegt, wenn noch kein Nutzer existiert)
    initial_admin_email: str | None = None
    initial_admin_password: str | None = None

    # Demo-Daten beim ersten Start
    seed_demo: bool = False

    # E-Mail (optional – ohne SMTP werden Reset-Links ins Log geschrieben)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "legendenhelper@localhost"
    smtp_starttls: bool = True

    # Frontend-Build (wird vom Backend ausgeliefert)
    static_dir: Path = Path(__file__).resolve().parent.parent / "static"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def template_dir(self) -> Path:
        return self.data_dir / "templates"

    @property
    def is_dev(self) -> bool:
        return self.environment in ("development", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()
