"""Hilfsfunktionen für Migrationen: Row-Level-Security (Mandantentrennung)."""
from __future__ import annotations

RLS_ROLE = "lh_rls"

_BYPASS = "current_setting('app.bypass', true) = 'on'"
_TENANT = "nullif(current_setting('app.company_id', true), '')::uuid"

# Tabelle -> Bedingung, unter der eine Zeile sichtbar/änderbar ist
POLICIES: dict[str, str] = {
    "companies": f"{_BYPASS} OR id = {_TENANT}",
    "users": f"{_BYPASS} OR company_id = {_TENANT}",
    "audit_log": f"{_BYPASS} OR company_id = {_TENANT}",
    "auth_sessions": _BYPASS,
    "password_reset_tokens": _BYPASS,
    "projects": f"{_BYPASS} OR company_id = {_TENANT}",
    "project_members": f"{_BYPASS} OR company_id = {_TENANT}",
    "distributions": f"{_BYPASS} OR company_id = {_TENANT}",
}

# Ab Migration 0002 (Legende). Getrennt gehalten, damit 0001 auf leerer DB unverändert läuft.
POLICIES_0002: dict[str, str] = {
    "rails": f"{_BYPASS} OR company_id = {_TENANT}",
    "circuits": f"{_BYPASS} OR company_id = {_TENANT}",
    "change_log": f"{_BYPASS} OR company_id = {_TENANT}",
}

POLICIES_0003: dict[str, str] = {
    "import_files": f"{_BYPASS} OR company_id = {_TENANT}",
    "import_applications": f"{_BYPASS} OR company_id = {_TENANT}",
}

POLICIES_0004: dict[str, str] = {
    "inspections": f"{_BYPASS} OR company_id = {_TENANT}",
    "measurements": f"{_BYPASS} OR company_id = {_TENANT}",
}

POLICIES_0005: dict[str, str] = {
    "measuring_devices": f"{_BYPASS} OR company_id = {_TENANT}",
}

POLICIES_0006: dict[str, str] = {
    "customers": f"{_BYPASS} OR company_id = {_TENANT}",
}

POLICIES_0008: dict[str, str] = {
    "photos": f"{_BYPASS} OR company_id = {_TENANT}",
    "defects": f"{_BYPASS} OR company_id = {_TENANT}",
}

POLICIES_0009: dict[str, str] = {
    "legend_templates": f"{_BYPASS} OR company_id = {_TENANT}",
}


def ensure_role(op) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{RLS_ROLE}') THEN
                CREATE ROLE {RLS_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS;
            END IF;
        END $$;
        """
    )
    op.execute(f"GRANT {RLS_ROLE} TO CURRENT_USER")
    op.execute(f"GRANT USAGE ON SCHEMA public TO {RLS_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {RLS_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {RLS_ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {RLS_ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {RLS_ROLE}")


def enable_rls(op, tables: dict[str, str] | None = None) -> None:
    ensure_role(op)
    for table, cond in (tables or POLICIES).items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"CREATE POLICY tenant_isolation ON {table} USING ({cond}) WITH CHECK ({cond})")


def disable_rls(op, tables: dict[str, str] | None = None) -> None:
    for table in tables or POLICIES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
