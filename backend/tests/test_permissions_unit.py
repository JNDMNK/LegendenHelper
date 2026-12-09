"""Unit-Tests der Rollenmatrix (ohne Datenbank)."""
import uuid

from app.core.permissions import (
    Perm,
    company_permissions,
    effective_project_role,
    has_project_perm,
    project_permissions,
)
from app.models import CompanyRole, ProjectRole, User

CID = uuid.uuid4()
OTHER = uuid.uuid4()


def u(role: CompanyRole, superadmin=False, active=True, company=CID) -> User:
    return User(email="x@y.z", role=role, is_superadmin=superadmin, active=active,
                company_id=None if superadmin else company)


def test_admin_has_all_project_perms_in_own_company():
    assert effective_project_role(u(CompanyRole.admin), CID, None) == "admin"
    assert has_project_perm(u(CompanyRole.admin), CID, None, Perm.PROJECT_DELETE)


def test_no_access_to_other_company_even_as_admin():
    assert effective_project_role(u(CompanyRole.admin), OTHER, ProjectRole.projektleiter) is None


def test_projektleiter_sees_all_but_cannot_delete():
    r = effective_project_role(u(CompanyRole.projektleiter), CID, None)
    assert r == "projektleiter"
    assert Perm.PROJECT_EDIT in project_permissions(r)
    assert Perm.PROJECT_DELETE not in project_permissions(r)


def test_monteur_needs_membership():
    m = u(CompanyRole.monteur)
    assert effective_project_role(m, CID, None) is None
    r = effective_project_role(m, CID, ProjectRole.monteur)
    assert Perm.MEASUREMENT_EDIT in project_permissions(r)
    assert Perm.REPORT_SIGN in project_permissions(r)
    assert Perm.PROJECT_EDIT not in project_permissions(r)


def test_leser_only_view_and_pdf():
    r = effective_project_role(u(CompanyRole.leser), CID, ProjectRole.leser)
    assert project_permissions(r) == {Perm.PROJECT_VIEW, Perm.PDF_EXPORT}


def test_project_role_can_elevate():
    assert effective_project_role(u(CompanyRole.leser), CID, ProjectRole.projektleiter) == "projektleiter"


def test_company_role_is_minimum():
    # Projektleiter mit Projektrolle "leser" bleibt Projektleiter
    assert effective_project_role(u(CompanyRole.projektleiter), CID, ProjectRole.leser) == "projektleiter"


def test_inactive_user_has_nothing():
    assert effective_project_role(u(CompanyRole.admin, active=False), CID, None) is None
    assert company_permissions(u(CompanyRole.admin, active=False)) == set()


def test_superadmin_everything():
    s = u(CompanyRole.admin, superadmin=True)
    assert effective_project_role(s, OTHER, None) == "admin"
    assert Perm.INSTANCE_ADMIN in company_permissions(s)


def test_company_perms():
    assert Perm.COMPANY_USERS in company_permissions(u(CompanyRole.admin))
    assert company_permissions(u(CompanyRole.projektleiter)) == {Perm.PROJECT_CREATE, Perm.DEVICES_EDIT, Perm.CUSTOMERS_EDIT}
    assert company_permissions(u(CompanyRole.monteur)) == set()
    assert Perm.DEVICES_EDIT in company_permissions(u(CompanyRole.admin))
