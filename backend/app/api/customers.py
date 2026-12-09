"""Kundendatenbank der Firma: Auftraggeber einmal anlegen, in beliebig vielen Projekten verwenden."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..core.permissions import Perm, has_company_perm
from ..db import get_db
from ..models import Company, Customer, Project, User
from ..services.audit import audit
from .deps import client_ip, current_user

router = APIRouter(prefix="/api", tags=["kunden"])

_TEXT = {"name": 200, "customer_number": 50, "street": 200, "zip_code": 20, "city": 100, "contact": 200,
         "phone": 50, "email": 254, "note": 1000}
# Kundenfeld -> Projektfeld (Kopie im Projekt)
PROJECT_FIELDS = {"name": "customer", "customer_number": "customer_number", "street": "customer_street",
                  "zip_code": "customer_zip", "city": "customer_city"}


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    customer_number: str = Field("", max_length=50)
    street: str = Field("", max_length=200)
    zip_code: str = Field("", max_length=20)
    city: str = Field("", max_length=100)
    contact: str = Field("", max_length=200)
    phone: str = Field("", max_length=50)
    email: str = Field("", max_length=254)
    note: str = Field("", max_length=1000)

    @field_validator("*", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v


class CustomerUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    customer_number: str | None = Field(None, max_length=50)
    street: str | None = Field(None, max_length=200)
    zip_code: str | None = Field(None, max_length=20)
    city: str | None = Field(None, max_length=100)
    contact: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, max_length=50)
    email: str | None = Field(None, max_length=254)
    note: str | None = Field(None, max_length=1000)
    # Name, Kunden-Nr. und Adresse auch in die verknüpften Projekte übernehmen
    apply_to_projects: bool = False

    @field_validator("*", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v


def customer_out(c: Customer, project_count: int | None = None) -> dict:
    out = {"id": str(c.id), **{k: getattr(c, k) for k in _TEXT}}
    if project_count is not None:
        out["project_count"] = project_count
    return out


def copy_to_project(c: Customer, p: Project) -> None:
    for src, dst in PROJECT_FIELDS.items():
        setattr(p, dst, getattr(c, src))
    p.customer_id = c.id


def _company(db: Session, user: User, company_id: uuid.UUID) -> Company:
    if not user.is_superadmin and (not user.active or user.company_id != company_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    c = db.get(Company, company_id)
    if not c:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Firma nicht gefunden.")
    return c


def _require_edit(user: User) -> None:
    if not has_company_perm(user, Perm.CUSTOMERS_EDIT):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung, Kunden zu verwalten.")


def get_customer(db: Session, company_id: uuid.UUID, customer_id: uuid.UUID) -> Customer:
    c = db.get(Customer, customer_id)
    if not c or c.company_id != company_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kunde nicht gefunden.")
    return c


def _count(db: Session, customer_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(Project).where(Project.customer_id == customer_id)) or 0


@router.get("/companies/{company_id}/customers")
def list_customers(company_id: uuid.UUID, q: str = "", user: User = Depends(current_user),
                   db: Session = Depends(get_db)) -> dict:
    co = _company(db, user, company_id)
    counts = (select(Project.customer_id, func.count().label("n")).where(Project.company_id == co.id)
              .group_by(Project.customer_id).subquery())
    stmt = (select(Customer, func.coalesce(counts.c.n, 0)).outerjoin(counts, counts.c.customer_id == Customer.id)
            .where(Customer.company_id == co.id))
    if q.strip():
        like = f"%{q.strip()[:100]}%"
        stmt = stmt.where(or_(Customer.name.ilike(like), Customer.customer_number.ilike(like),
                              Customer.city.ilike(like), Customer.contact.ilike(like)))
    rows = db.execute(stmt.order_by(func.lower(Customer.name), Customer.city)).all()
    return {"items": [customer_out(c, n) for c, n in rows], "can_edit": has_company_perm(user, Perm.CUSTOMERS_EDIT)}


@router.post("/companies/{company_id}/customers", status_code=201)
def create_customer(company_id: uuid.UUID, data: CustomerIn, request: Request, user: User = Depends(current_user),
                    db: Session = Depends(get_db)) -> dict:
    _require_edit(user)
    co = _company(db, user, company_id)
    c = Customer(company_id=co.id, **data.model_dump())
    db.add(c)
    db.flush()
    audit(db, "customer.created", user=user, company_id=co.id, entity_type="customer", entity_id=c.id,
          details={"name": c.name}, ip=client_ip(request))
    db.commit()
    return customer_out(c, 0)


@router.patch("/companies/{company_id}/customers/{customer_id}")
def update_customer(company_id: uuid.UUID, customer_id: uuid.UUID, data: CustomerUpdate, request: Request,
                    user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    _require_edit(user)
    co = _company(db, user, company_id)
    c = get_customer(db, co.id, customer_id)
    changes = data.model_dump(exclude_unset=True, exclude={"apply_to_projects"})
    for k, v in changes.items():
        if v is None:
            if k == "name":
                continue
            v = ""
        setattr(c, k, v)
    updated = 0
    if data.apply_to_projects:
        for p in db.scalars(select(Project).where(Project.customer_id == c.id)):
            copy_to_project(c, p)
            updated += 1
    audit(db, "customer.updated", user=user, company_id=co.id, entity_type="customer", entity_id=c.id,
          details={**changes, "projects_updated": updated}, ip=client_ip(request))
    db.commit()
    return {**customer_out(c, _count(db, c.id)), "projects_updated": updated}


@router.delete("/companies/{company_id}/customers/{customer_id}", status_code=204, response_class=Response,
               response_model=None)
def delete_customer(company_id: uuid.UUID, customer_id: uuid.UUID, request: Request,
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Projekte behalten ihre Kundendaten (Kopie); nur der Verweis entfällt."""
    _require_edit(user)
    co = _company(db, user, company_id)
    c = get_customer(db, co.id, customer_id)
    audit(db, "customer.deleted", user=user, company_id=co.id, entity_type="customer", entity_id=c.id,
          details={"name": c.name, "projects": _count(db, c.id)}, ip=client_ip(request))
    for p in db.scalars(select(Project).where(Project.customer_id == c.id)):
        p.customer_id = None
    db.delete(c)
    db.commit()
    return Response(status_code=204)
