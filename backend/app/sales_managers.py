"""
HODs and sales managers: staff who run one or more projects. An admin assigns them (several per project, several
projects each).

Sales managers (role "hod" in the database, their former name) decide the new leads of their projects, see their
dashboard, leads and brokers, and keep the projects' photos, documents, schemes and videos up to date. Nothing else.

HODs (role "head") are admins limited to their projects: also the brokerage, withdrawals, visibility and sales managers
of those projects. Broker registrations aren't tied to a project: every HOD decides those; sales managers are only
emailed them.

Admins see everything, and alone change the settings and who has which role.
"""

import logging

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import registrations, rera
from app.models import ADMIN, HEAD, PROJECT_ROLES, SALES_MANAGER, AdminUser, AuditLog, LeadRequest, ProjectHod, ProjectSalesManager
from app.salesforce.base import APPROVED, PENDING, Record

log = logging.getLogger("broker_app.sales_managers")


# The roles' names in the portal's API (people lists). The login's "Role" is the database value.
ROLE_NAMES = {HEAD: "head", SALES_MANAGER: "sales_manager"}
ROLES = {name: role for role, name in ROLE_NAMES.items()}


def active(db: Session) -> list[AdminUser]:
    """Every HOD and sales manager."""
    q = select(AdminUser).where(AdminUser.role.in_(PROJECT_ROLES), AdminUser.is_active.is_(True)).order_by(AdminUser.name)
    return list(db.scalars(q))


def as_json(m: AdminUser) -> dict:
    return {"id": m.id, "name": m.name, "email": m.email, "role": ROLE_NAMES[m.role]}


# ---------- Their projects ----------


def by_project(db: Session) -> dict[str, list[AdminUser]]:
    """Each project's HODs and sales managers."""
    q = (select(ProjectHod.sf_project_id, AdminUser).join(AdminUser, AdminUser.id == ProjectHod.hod_id)
         .where(AdminUser.role.in_(PROJECT_ROLES), AdminUser.is_active.is_(True)).order_by(AdminUser.name))
    result: dict[str, list[AdminUser]] = {}
    for project_id, manager in db.execute(q):
        result.setdefault(project_id, []).append(manager)
    return result


def project_staff(db: Session, project_id: str | None) -> list[AdminUser]:
    """Who is emailed about a project: every admin, and its HODs and sales managers."""
    admins = db.scalars(select(AdminUser).where(AdminUser.role == ADMIN, AdminUser.is_active.is_(True)).order_by(AdminUser.id))
    return [*admins, *by_project(db).get(project_id, [])]


def project_ids(db: Session, user: AdminUser) -> set[str] | None:
    """The projects this portal user works with; None = all (admins)."""
    if user.role == ADMIN:
        return None
    return set(db.scalars(select(ProjectHod.sf_project_id).where(ProjectHod.hod_id == user.id)))


def has_project(db: Session, user: AdminUser, project_id: str | None) -> bool:
    return user.role == ADMIN or db.get(ProjectHod, (project_id, user.id)) is not None


def assignable(db: Session, by: AdminUser) -> list[AdminUser]:
    """Who this user may put on a project: admins anyone, HODs sales managers."""
    return [m for m in active(db) if by.role == ADMIN or m.role == SALES_MANAGER]


def set_for_project(db: Session, project: Record, manager_ids: set[int], by: AdminUser) -> list[AdminUser]:
    """Replaces the project's HODs and sales managers; an HOD only its sales managers. Raises ValueError for someone
    they can't assign. Caller commits."""
    managers = [m for m in assignable(db, by) if m.id in manager_ids]
    if len(managers) != len(manager_ids):
        raise ValueError("One of the selected people was removed or changed role. Reload the page and try again.")
    if by.role != ADMIN:
        managers = sorted([*managers, *(m for m in by_project(db).get(project["Id"], []) if m.role == HEAD)], key=lambda m: m.name)
    db.execute(delete(ProjectHod).where(ProjectHod.sf_project_id == project["Id"]))
    db.add_all(ProjectHod(sf_project_id=project["Id"], hod_id=m.id) for m in managers)
    detail = f"{project.get('Name')}: " + (", ".join(m.name for m in managers) or "none (admins only)")
    db.add(AuditLog(admin_id=by.id, action="project_sales_managers", detail=detail[:2000]))
    return managers


def set_projects(db: Session, manager: AdminUser, projects: list[Record], admin: AdminUser) -> None:
    """Replaces the projects of one HOD or sales manager. Caller commits."""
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


def may_see_registration(user: AdminUser, reg: registrations.Registration | None) -> bool:
    """Registrations every HOD works on: waiting for approval, for Salesforce, or for the RERA number."""
    if user.role == ADMIN:
        return True
    open_ = reg and (reg.status == PENDING or (reg.status == APPROVED and not reg.sf_account_id) or rera.application_waiting(reg))
    return user.role == HEAD and bool(open_)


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
            elif user.role in PROJECT_ROLES and not user.is_active:
                # Removed as a sales manager but still a contact: back with the emails they got, without the old login.
                user.is_active, user.password_hash = True, ""
            if user.role in PROJECT_ROLES and not db.get(ProjectHod, (c.sf_project_id, user.id)):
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
