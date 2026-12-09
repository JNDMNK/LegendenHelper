"""Rollen- und Berechtigungsmodell.

Firmenrolle (``User.role``):
    admin          – Firmen-Admin: Nutzer, Firmendaten, Vorlagen, alle Projekte
    projektleiter  – darf Projekte anlegen, sieht/bearbeitet alle Projekte der Firma
    monteur        – sieht nur zugewiesene Projekte
    leser          – sieht nur zugewiesene Projekte (nur lesen)

Projektrolle (``ProjectMember.role``) wird pro Projekt vergeben. Die wirksame Rolle in
einem Projekt ist die höhere aus Projektrolle und der aus der Firmenrolle abgeleiteten.
Der Superadmin darf alles in allen Firmen.
"""
from __future__ import annotations

from enum import Enum

from ..models import CompanyRole, ProjectRole, User


class Perm(str, Enum):
    # Projektbezogen
    PROJECT_VIEW = "project.view"
    PDF_EXPORT = "pdf.export"
    LEGEND_EDIT = "legend.edit"
    MEASUREMENT_EDIT = "measurement.edit"
    REPORT_SIGN = "report.sign"
    IMPORT_RUN = "import.run"
    PROJECT_EDIT = "project.edit"
    PROJECT_MEMBERS = "project.members"
    DISTRIBUTION_EDIT = "distribution.edit"
    PROJECT_DELETE = "project.delete"
    # Firmenbezogen
    PROJECT_CREATE = "project.create"
    COMPANY_USERS = "company.users"
    COMPANY_SETTINGS = "company.settings"
    COMPANY_AUDIT = "company.audit"
    COMPANY_EXPORT = "company.export"
    DEVICES_EDIT = "devices.edit"
    CUSTOMERS_EDIT = "customers.edit"
    # Instanz
    INSTANCE_ADMIN = "instance.admin"


# Rangfolge der wirksamen Projektrollen
_LEVELS = {"leser": 1, "monteur": 2, "projektleiter": 3, "admin": 4}

_PROJECT_PERMS: dict[str, set[Perm]] = {}
_PROJECT_PERMS["leser"] = {Perm.PROJECT_VIEW, Perm.PDF_EXPORT}
_PROJECT_PERMS["monteur"] = _PROJECT_PERMS["leser"] | {
    Perm.LEGEND_EDIT,
    Perm.MEASUREMENT_EDIT,
    Perm.REPORT_SIGN,
    Perm.IMPORT_RUN,
}
_PROJECT_PERMS["projektleiter"] = _PROJECT_PERMS["monteur"] | {
    Perm.PROJECT_EDIT,
    Perm.PROJECT_MEMBERS,
    Perm.DISTRIBUTION_EDIT,
}
_PROJECT_PERMS["admin"] = _PROJECT_PERMS["projektleiter"] | {Perm.PROJECT_DELETE}

_COMPANY_PERMS: dict[CompanyRole, set[Perm]] = {
    CompanyRole.admin: {
        Perm.PROJECT_CREATE,
        Perm.COMPANY_USERS,
        Perm.COMPANY_SETTINGS,
        Perm.COMPANY_AUDIT,
        Perm.COMPANY_EXPORT,
        Perm.DEVICES_EDIT,
        Perm.CUSTOMERS_EDIT,
    },
    CompanyRole.projektleiter: {Perm.PROJECT_CREATE, Perm.DEVICES_EDIT, Perm.CUSTOMERS_EDIT},
    CompanyRole.monteur: set(),
    CompanyRole.leser: set(),
}

# Firmenrolle -> implizite Rolle in *allen* Projekten der Firma
_IMPLIED_PROJECT_ROLE: dict[CompanyRole, str | None] = {
    CompanyRole.admin: "admin",
    CompanyRole.projektleiter: "projektleiter",
    CompanyRole.monteur: None,
    CompanyRole.leser: None,
}


def sees_all_company_projects(user: User) -> bool:
    return user.is_superadmin or _IMPLIED_PROJECT_ROLE[user.role] is not None


def effective_project_role(user: User, project_company_id, membership_role: ProjectRole | str | None) -> str | None:
    """Wirksame Rolle des Nutzers in einem Projekt oder None (kein Zugriff)."""
    if user.is_superadmin:
        return "admin"
    if user.company_id is None or user.company_id != project_company_id or not user.active:
        return None
    candidates = []
    implied = _IMPLIED_PROJECT_ROLE[user.role]
    if implied:
        candidates.append(implied)
    if membership_role is not None:
        candidates.append(membership_role.value if isinstance(membership_role, ProjectRole) else membership_role)
    if not candidates:
        return None
    return max(candidates, key=lambda r: _LEVELS[r])


def project_permissions(role: str | None) -> set[Perm]:
    return set(_PROJECT_PERMS.get(role or "", set()))


def has_project_perm(user: User, project_company_id, membership_role, perm: Perm) -> bool:
    return perm in project_permissions(effective_project_role(user, project_company_id, membership_role))


def company_permissions(user: User) -> set[Perm]:
    if user.is_superadmin:
        return set(Perm)
    if not user.active or user.company_id is None:
        return set()
    return set(_COMPANY_PERMS[user.role])


def has_company_perm(user: User, perm: Perm) -> bool:
    return perm in company_permissions(user)


def can_assign_company_role(actor: User, role: CompanyRole) -> bool:
    """Firmen-Admins dürfen alle Firmenrollen vergeben, sonst niemand (außer Superadmin)."""
    return actor.is_superadmin or (actor.active and actor.role == CompanyRole.admin)
