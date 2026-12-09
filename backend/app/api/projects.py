"""Projekte, Projektmitglieder und Unterverteilungen."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.permissions import Perm, effective_project_role, has_company_perm, sees_all_company_projects
from ..db import get_db
from ..models import Customer, Distribution, NetForm, Project, ProjectMember, ProjectRole, ProjectStatus, User
from ..services.audit import audit
from .customers import get_customer
from .deps import ProjectAccess, client_ip, current_user, load_distribution, project_access

router = APIRouter(prefix="/api", tags=["projekte"])


# ---------------------------------------------------------------- Schemas
class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    number: str = Field("", max_length=50)
    customer_id: uuid.UUID | None = None
    customer_number: str = Field("", max_length=50)
    customer: str = Field("", max_length=200)
    customer_street: str = ""
    customer_zip: str = ""
    customer_city: str = ""
    street: str = ""
    zip_code: str = ""
    city: str = ""
    status: ProjectStatus = ProjectStatus.in_arbeit
    notes: str = ""
    save_customer: bool = False  # Kundendaten als neuen Kunden in der Kundendatenbank anlegen


class ProjectUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    number: str | None = Field(None, max_length=50)
    customer_id: uuid.UUID | None = None
    customer_number: str | None = Field(None, max_length=50)
    customer: str | None = None
    customer_street: str | None = None
    customer_zip: str | None = None
    customer_city: str | None = None
    street: str | None = None
    zip_code: str | None = None
    city: str | None = None
    status: ProjectStatus | None = None
    notes: str | None = None
    save_customer: bool = False


class MemberIn(BaseModel):
    user_id: uuid.UUID
    role: ProjectRole


class DistributionIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    location: str = ""
    room: str = ""
    feed: str = ""
    net_form: NetForm = NetForm.TN_S
    meter_number: str = ""
    meter_reading: str = ""
    notes: str = ""


class DistributionUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    location: str | None = None
    room: str | None = None
    feed: str | None = None
    net_form: NetForm | None = None
    meter_number: str | None = None
    meter_reading: str | None = None
    notes: str | None = None


def project_out(p: Project, role: str | None = None, dist_count: int | None = None) -> dict:
    out = {
        "id": str(p.id),
        "company_id": str(p.company_id),
        "name": p.name,
        "number": p.number,
        "customer_id": str(p.customer_id) if p.customer_id else None,
        "customer_number": p.customer_number,
        "customer": p.customer,
        "customer_street": p.customer_street,
        "customer_zip": p.customer_zip,
        "customer_city": p.customer_city,
        "street": p.street,
        "zip_code": p.zip_code,
        "city": p.city,
        "status": p.status.value,
        "notes": p.notes,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }
    if role is not None:
        out["my_role"] = role
    if dist_count is not None:
        out["distribution_count"] = dist_count
    return out


def distribution_out(d: Distribution, extra: dict | None = None) -> dict:
    return {**(extra or {}),
        "id": str(d.id),
        "project_id": str(d.project_id),
        "name": d.name,
        "location": d.location,
        "room": d.room,
        "feed": d.feed,
        "net_form": d.net_form.value,
        "meter_number": d.meter_number,
        "meter_reading": d.meter_reading,
        "notes": d.notes,
        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
    }


def _link_customer(db: Session, user: User, p: Project, save: bool) -> None:
    """Verweis auf einen Kunden prüfen bzw. aus den Projektangaben einen neuen Kunden anlegen."""
    if p.customer_id:
        get_customer(db, p.company_id, p.customer_id)  # gehört zur Firma?
    elif save and p.customer.strip() and has_company_perm(user, Perm.CUSTOMERS_EDIT):
        c = Customer(company_id=p.company_id, name=p.customer.strip()[:200], customer_number=p.customer_number,
                     street=p.customer_street[:200], zip_code=p.customer_zip[:20], city=p.customer_city[:100])
        db.add(c)
        db.flush()
        p.customer_id = c.id
        audit(db, "customer.created", user=user, company_id=p.company_id, entity_type="customer", entity_id=c.id,
              details={"name": c.name, "from_project": str(p.id)})


def _dumpable(changes: dict) -> dict:
    return {k: (v.value if hasattr(v, "value") else str(v) if isinstance(v, uuid.UUID) else v)
            for k, v in changes.items()}


# ---------------------------------------------------------------- Projekte
@router.get("/projects")
def list_projects(
    company_id: uuid.UUID | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    counts = (
        select(Distribution.project_id, func.count().label("n")).group_by(Distribution.project_id).subquery()
    )
    q = select(Project, func.coalesce(counts.c.n, 0)).outerjoin(counts, counts.c.project_id == Project.id)
    if user.is_superadmin and company_id:
        q = q.where(Project.company_id == company_id)
    if sees_all_company_projects(user):
        rows = db.execute(q.order_by(Project.updated_at.desc())).all()
        roles = dict(
            db.execute(select(ProjectMember.project_id, ProjectMember.role).where(ProjectMember.user_id == user.id)).all()
        )
        return [project_out(p, effective_project_role(user, p.company_id, roles.get(p.id)), n) for p, n in rows]
    q = q.join(ProjectMember, ProjectMember.project_id == Project.id).where(ProjectMember.user_id == user.id)
    q = q.add_columns(ProjectMember.role)
    return [project_out(p, r.value, n) for p, n, r in db.execute(q.order_by(Project.updated_at.desc())).all()]


@router.post("/projects", status_code=201)
def create_project(
    data: ProjectIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    if user.is_superadmin:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Superadmins legen Projekte nur über eine Firma an.")
    if not has_company_perm(user, Perm.PROJECT_CREATE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung, Projekte anzulegen.")
    p = Project(company_id=user.company_id, created_by_id=user.id, **data.model_dump(exclude={"save_customer"}))
    db.add(p)
    db.flush()
    _link_customer(db, user, p, data.save_customer)
    db.add(ProjectMember(company_id=p.company_id, project_id=p.id, user_id=user.id, role=ProjectRole.projektleiter))
    audit(db, "project.created", user=user, entity_type="project", entity_id=p.id, details={"name": p.name},
          ip=client_ip(request))
    db.commit()
    return project_out(p, effective_project_role(user, p.company_id, ProjectRole.projektleiter), 0)


@router.get("/projects/{project_id}")
def get_project(acc: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)) -> dict:
    out = project_out(acc.project, acc.role, len(acc.project.distributions))
    out["permissions"] = sorted(p.value for p in acc.perms)
    stats = distribution_stats(db, [d.id for d in acc.project.distributions])
    out["distributions"] = [distribution_out(d, stats.get(d.id)) for d in acc.project.distributions]
    return out


def distribution_stats(db: Session, ids: list) -> dict:
    """Je Verteilung: nächster Prüftermin, offene Mängel, Anzahl Fotos."""
    from ..models import Defect, Photo
    from ..services.due import next_due_map

    if not ids:
        return {}
    due = next_due_map(db, ids)
    defects = dict(db.execute(select(Defect.distribution_id, func.count()).where(
        Defect.distribution_id.in_(ids), Defect.status == "offen").group_by(Defect.distribution_id)).all())
    photos = dict(db.execute(select(Photo.distribution_id, func.count()).where(Photo.distribution_id.in_(ids))
                             .group_by(Photo.distribution_id)).all())
    return {i: {"next_due": due.get(i, ("", ""))[0], "open_defects": defects.get(i, 0), "photos": photos.get(i, 0)}
            for i in ids}


@router.patch("/projects/{project_id}")
def update_project(
    data: ProjectUpdate, request: Request, acc: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
) -> dict:
    acc.require(Perm.PROJECT_EDIT)
    changes = data.model_dump(exclude_unset=True, exclude={"save_customer"})
    for k, v in changes.items():
        setattr(acc.project, k, v)
    _link_customer(db, acc.user, acc.project, data.save_customer)
    audit(db, "project.updated", user=acc.user, company_id=acc.project.company_id, entity_type="project",
          entity_id=acc.project.id, details=_dumpable(changes), ip=client_ip(request))
    db.commit()
    return project_out(acc.project, acc.role)


@router.delete("/projects/{project_id}", status_code=204, response_class=Response, response_model=None)
def delete_project(request: Request, acc: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)) -> None:
    acc.require(Perm.PROJECT_DELETE)
    audit(db, "project.deleted", user=acc.user, company_id=acc.project.company_id, entity_type="project",
          entity_id=acc.project.id, details={"name": acc.project.name}, ip=client_ip(request))
    files = _photo_files(db, [d.id for d in acc.project.distributions])
    db.delete(acc.project)
    db.commit()
    _remove_photo_files(files)


# ---------------------------------------------------------------- Mitglieder
@router.get("/projects/{project_id}/members")
def list_members(acc: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.execute(
        select(ProjectMember, User).join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == acc.project.id).order_by(User.name)
    ).all()
    return [
        {"user_id": str(u.id), "email": u.email, "name": u.name, "role": m.role.value, "company_role": u.role.value}
        for m, u in rows
    ]


@router.get("/projects/{project_id}/assignable-users")
def assignable_users(acc: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)) -> list[dict]:
    """Aktive Nutzer der Firma, die dem Projekt zugewiesen werden können."""
    acc.require(Perm.PROJECT_MEMBERS)
    q = select(User).where(User.company_id == acc.project.company_id, User.active.is_(True)).order_by(User.name)
    return [{"id": str(u.id), "email": u.email, "name": u.name, "role": u.role.value} for u in db.scalars(q)]


@router.put("/projects/{project_id}/members")
def set_member(
    data: MemberIn, request: Request, acc: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
) -> dict:
    acc.require(Perm.PROJECT_MEMBERS)
    target = db.get(User, data.user_id)
    if not target or target.company_id != acc.project.company_id or not target.active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nutzer nicht gefunden.")
    m = db.scalar(select(ProjectMember).where(ProjectMember.project_id == acc.project.id,
                                              ProjectMember.user_id == target.id))
    if m:
        m.role = data.role
    else:
        db.add(ProjectMember(company_id=acc.project.company_id, project_id=acc.project.id, user_id=target.id,
                             role=data.role))
    audit(db, "project.member_set", user=acc.user, company_id=acc.project.company_id, entity_type="project",
          entity_id=acc.project.id, details={"user": target.email, "role": data.role.value}, ip=client_ip(request))
    db.commit()
    return {"ok": True}


@router.delete("/projects/{project_id}/members/{user_id}", status_code=204, response_class=Response, response_model=None)
def remove_member(
    user_id: uuid.UUID, request: Request, acc: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
) -> None:
    acc.require(Perm.PROJECT_MEMBERS)
    m = db.scalar(select(ProjectMember).where(ProjectMember.project_id == acc.project.id,
                                              ProjectMember.user_id == user_id))
    if not m:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mitglied nicht gefunden.")
    audit(db, "project.member_removed", user=acc.user, company_id=acc.project.company_id, entity_type="project",
          entity_id=acc.project.id, details={"user_id": str(user_id)}, ip=client_ip(request))
    db.delete(m)
    db.commit()


# ---------------------------------------------------------------- Unterverteilungen
@router.post("/projects/{project_id}/distributions", status_code=201)
def create_distribution(
    data: DistributionIn, request: Request, acc: ProjectAccess = Depends(project_access), db: Session = Depends(get_db)
) -> dict:
    acc.require(Perm.DISTRIBUTION_EDIT)
    d = Distribution(company_id=acc.project.company_id, project_id=acc.project.id, **data.model_dump())
    db.add(d)
    db.flush()
    audit(db, "distribution.created", user=acc.user, company_id=d.company_id, entity_type="distribution",
          entity_id=d.id, details={"name": d.name, "project": acc.project.name}, ip=client_ip(request))
    db.commit()
    return distribution_out(d)


@router.get("/distributions/{distribution_id}")
def get_distribution(distribution_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    return {**distribution_out(d, distribution_stats(db, [d.id]).get(d.id)), "project_name": acc.project.name,
            "permissions": sorted(p.value for p in acc.perms)}


@router.patch("/distributions/{distribution_id}")
def update_distribution(
    distribution_id: uuid.UUID,
    data: DistributionUpdate,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.DISTRIBUTION_EDIT)
    changes = data.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(d, k, v)
    audit(db, "distribution.updated", user=user, company_id=d.company_id, entity_type="distribution",
          entity_id=d.id, details=_dumpable(changes), ip=client_ip(request))
    db.commit()
    return distribution_out(d)


@router.delete("/distributions/{distribution_id}", status_code=204, response_class=Response, response_model=None)
def delete_distribution(
    distribution_id: uuid.UUID, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> None:
    d, acc = load_distribution(db, user, distribution_id)
    acc.require(Perm.DISTRIBUTION_EDIT)
    audit(db, "distribution.deleted", user=user, company_id=d.company_id, entity_type="distribution",
          entity_id=d.id, details={"name": d.name}, ip=client_ip(request))
    files = _photo_files(db, [d.id])
    db.delete(d)
    db.commit()
    _remove_photo_files(files)


def _photo_files(db: Session, dist_ids: list) -> list:
    from ..models import Photo

    if not dist_ids:
        return []
    return list(db.execute(select(Photo.company_id, Photo.stored_name).where(Photo.distribution_id.in_(dist_ids))))


def _remove_photo_files(files: list) -> None:
    from ..services.photos import delete_photo_files

    for company_id, name in files:
        delete_photo_files(company_id, name)
