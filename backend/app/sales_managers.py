"""
Sales managers: portal users (role "hod" in the database, their former name) who run one or more projects.
An admin assigns them (several per project, several projects each). For their projects they are emailed and decide the
new leads, see the dashboard, leads and brokers, and keep the project's photos, documents, schemes and videos up to
date. Broker registrations aren't tied to a project: every sales manager gets those. Admins see everything.
"""

import logging

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import registrations, rera
from app.models import ADMIN, SALES_MANAGER, AdminUser, AuditLog, LeadRequest, ProjectHod, ProjectSalesManager
from app.salesforce.base import PENDING, Record

log = logging.getLogger("broker_app.sales_managers")


def is_manager(user: AdminUser) -> bool:
    return user.role == SALES_MANAGER


def active(db: Session) -> list[AdminUser]:
    q = select(AdminUser).where(AdminUser.role == SALES_MANAGER, AdminUser.is_active.is_(True)).order_by(AdminUser.name)
    return list(db.scalars(q))


def as_json(m: AdminUser) -> dict:
    return {"id": m.id, "name": m.name, "email": m.email}


# ---------- Their projects ----------


def by_project(db: Session) -> dict[str, list[AdminUser]]:
    q = (select(ProjectHod.sf_project_id, AdminUser).join(AdminUser, AdminUser.id == ProjectHod.hod_id)
         .where(AdminUser.role == SALES_MANAGER, AdminUser.is_active.is_(True)).order_by(AdminUser.name))
    result: dict[str, list[AdminUser]] = {}
    for project_id, manager in db.execute(q):
        result.setdefault(project_id, []).append(manager)
    return result


def project_ids(db: Session, user: AdminUser) -> set[str] | None:
    """The projects this portal user works with; None = all (admins)."""
    if user.role == ADMIN:
        return None
    return set(db.scalars(select(ProjectHod.sf_project_id).where(ProjectHod.hod_id == user.id)))


def has_project(db: Session, user: AdminUser, project_id: str | None) -> bool:
    return user.role == ADMIN or db.get(ProjectHod, (project_id, user.id)) is not None


def set_for_project(db: Session, project: Record, manager_ids: set[int], admin: AdminUser) -> list[AdminUser]:
    """Replaces the project's sales managers. Raises ValueError for someone who isn't one. Caller commits."""
    managers = [m for m in active(db) if m.id in manager_ids]
    if len(managers) != len(manager_ids):
        raise ValueError("One of the selected sales managers was removed. Reload the page and try again.")
    db.execute(delete(ProjectHod).where(ProjectHod.sf_project_id == project["Id"]))
    db.add_all(ProjectHod(sf_project_id=project["Id"], hod_id=m.id) for m in managers)
    detail = f"{project.get('Name')}: " + (", ".join(m.name for m in managers) or "none (admins only)")
    db.add(AuditLog(admin_id=admin.id, action="project_sales_managers", detail=detail[:2000]))
    return managers


def set_projects(db: Session, manager: AdminUser, projects: list[Record], admin: AdminUser) -> None:
    """Replaces the projects of one sales manager. Caller commits."""
    db.execute(delete(ProjectHod).where(ProjectHod.hod_id == manager.id))
    db.add_all(ProjectHod(sf_project_id=p["Id"], hod_id=manager.id) for p in projects)
    detail = f"{manager.name}: " + (", ".join(str(p.get("Name")) for p in projects) or "none")
    db.add(AuditLog(admin_id=admin.id, action="sales_manager_projects", detail=detail[:2000]))


# ---------- What they see ----------


def leads_in(leads: list[Record], projects: set[str] | None) -> list[Record]:
    return leads if projects is None else [e for e in leads if e.get("Project__c") in projects]


def broker_ids(db: Session, leads: list[Record], projects: set[str]) -> set[str]:
    """Brokers with a lead, or a submission, in these projects. `leads`: every lead."""
    ids = {e["Channel_Partner__c"] for e in leads_in(leads, projects) if e.get("Channel_Partner__c")}
    return ids | set(db.scalars(select(LeadRequest.partner_id).where(LeadRequest.project_id.in_(projects)).distinct()))


def may_see_registration(reg: registrations.Registration | None) -> bool:
    """Registrations every sales manager works on: waiting for approval, or for the RERA number."""
    return bool(reg and (reg.status == PENDING or rera.application_waiting(reg)))


# ---------- From email-only contacts to one role ----------


def merge_contacts(db: Session) -> int:
    """
    Projects used to have email-only contacts besides the portal users. Each becomes a sales manager like the others
    (no portal password until an admin sets one), on the same projects. Runs on every start; returns how many contacts
    were converted. Commits.
    """
    contacts = list(db.scalars(select(ProjectSalesManager)))
    if not contacts:
        return 0
    try:
        for c in contacts:
            email = c.email.strip().lower()
            user = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == email))
            if not user:
                user = AdminUser(email=email, name=c.name, role=SALES_MANAGER, password_hash="")
                db.add(user)
                db.flush()
            elif user.role == SALES_MANAGER and not user.is_active:
                # Removed as a sales manager but still a contact: back with the emails they got, without the old login.
                user.is_active, user.password_hash = True, ""
            if user.role == SALES_MANAGER and not db.get(ProjectHod, (c.sf_project_id, user.id)):
                db.add(ProjectHod(sf_project_id=c.sf_project_id, hod_id=user.id))
            # An admin gets every lead anyway.
            db.delete(c)
            db.flush()
        db.commit()
    except IntegrityError:
        db.rollback()  # another server process is doing the same
        return 0
    log.warning("%d project sales manager contacts are now sales managers (Settings -> Sales managers)", len(contacts))
    return len(contacts)
