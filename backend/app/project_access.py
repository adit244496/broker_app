"""
Who sees which project. Three layers:
1. Salesforce decides which projects are in the app at all (its projects endpoint / visibility field).
2. A project can be limited to selected brokers (Projects -> Visibility). By default it's open to every broker.
3. A broker can have their own list of projects, chosen when their registration is approved and changed later on their
   page. Brokers approved before that existed have none: they see every project open to them.

A broker sees a project when 2 and 3 both allow it. The two are kept in step: choosing a project for a broker also lets
them into a limited project, and adding a broker to a project's selected brokers adds it to the broker's own list.
"""

from dataclasses import dataclass, field

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models import AdminUser, AuditLog, BrokerAccess, BrokerProject, ProjectAccess, ProjectBroker
from app.salesforce.base import Record


@dataclass
class Access:
    restricted: bool = False
    broker_ids: set[str] = field(default_factory=set)

    def allows(self, account_id: str) -> bool:
        return not self.restricted or account_id in self.broker_ids

    def as_json(self) -> dict:
        return {"restricted": self.restricted, "brokerIds": sorted(self.broker_ids)}


def access_by_project(db: Session) -> dict[str, Access]:
    """Every restricted project's allow-list. Projects missing here are open to all brokers."""
    result: dict[str, Access] = {}
    for row in db.scalars(select(ProjectAccess).where(ProjectAccess.restricted.is_(True))):
        result[row.sf_project_id] = Access(restricted=True)
    if result:
        for link in db.scalars(select(ProjectBroker).where(ProjectBroker.sf_project_id.in_(result))):
            result[link.sf_project_id].broker_ids.add(link.sf_account_id)
    return result


def access_for(db: Session, project_id: str) -> Access:
    return access_by_project(db).get(project_id, Access())


def own_list(db: Session, account_id: str) -> set[str] | None:
    """The projects chosen for this broker; None = no list of their own."""
    if not db.get(BrokerAccess, account_id):
        return None
    return set(db.scalars(select(BrokerProject.sf_project_id).where(BrokerProject.sf_account_id == account_id)))


def visible_to(db: Session, projects: list[Record], account_id: str) -> list[Record]:
    access, own = access_by_project(db), own_list(db, account_id)
    return [p for p in projects if access.get(p["Id"], Access()).allows(account_id) and (own is None or p["Id"] in own)]


def can_see(db: Session, project: Record, account_id: str) -> bool:
    return bool(visible_to(db, [project], account_id))


def brokers_given(db: Session, project_ids: set[str]) -> set[str]:
    """Brokers with one of these projects on their own list."""
    return set(db.scalars(select(BrokerProject.sf_account_id).where(BrokerProject.sf_project_id.in_(project_ids))))


def broker_json(db: Session, projects: list[Record], account_id: str) -> dict:
    """`all`: no list of their own, so also projects added later. `projectIds`: what they see now."""
    return {"all": own_list(db, account_id) is None, "projectIds": [p["Id"] for p in visible_to(db, projects, account_id)]}


def set_broker_projects(
    db: Session, account_id: str, chosen: set[str] | None, *, projects: list[Record], scope: set[str] | None, by: AdminUser, new: bool = False,
) -> None:
    """
    Gives a broker their list of projects; `chosen` None = every project, also later ones. `projects`: every project in
    the app. `scope`: the ones `by` runs (None = all); the broker's other projects stay as they are, or, for a `new`
    broker, aren't given. Caller checks `chosen` and commits.
    """
    if chosen is None:
        db.execute(delete(BrokerProject).where(BrokerProject.sf_account_id == account_id))
        db.execute(delete(BrokerAccess).where(BrokerAccess.sf_account_id == account_id))
        detail = "all projects"
    else:
        ids = {p["Id"] for p in projects}
        changeable = ids if scope is None else ids & scope
        kept = set() if new else {p["Id"] for p in visible_to(db, projects, account_id)} - changeable
        wanted = chosen | kept
        row = db.get(BrokerAccess, account_id) or BrokerAccess(sf_account_id=account_id)
        row.updated_by = by.id
        db.add(row)
        db.flush()
        db.execute(delete(BrokerProject).where(BrokerProject.sf_account_id == account_id))
        db.add_all(BrokerProject(sf_account_id=account_id, sf_project_id=p) for p in sorted(wanted))
        # Projects limited to selected brokers: this one is now, or no longer, among them.
        for project_id, access in access_by_project(db).items():
            if project_id in chosen and account_id not in access.broker_ids:
                db.add(ProjectBroker(sf_project_id=project_id, sf_account_id=account_id))
            elif project_id in changeable - chosen and account_id in access.broker_ids:
                db.execute(delete(ProjectBroker).where(ProjectBroker.sf_project_id == project_id, ProjectBroker.sf_account_id == account_id))
        detail = ", ".join(str(p.get("Name")) for p in projects if p["Id"] in wanted) or "no projects"
    db.add(AuditLog(admin_id=by.id, action="broker_projects", sf_account_id=account_id, detail=detail[:2000]))
    db.flush()


def move_broker(db: Session, old_id: str, new_id: str) -> None:
    """A registration became a Salesforce account: what was chosen for it goes along. Caller commits."""
    row = db.get(BrokerAccess, old_id)
    if row:
        db.execute(delete(BrokerProject).where(BrokerProject.sf_account_id == new_id))
        if not db.get(BrokerAccess, new_id):
            db.add(BrokerAccess(sf_account_id=new_id, updated_by=row.updated_by))
            db.flush()
        db.execute(update(BrokerProject).where(BrokerProject.sf_account_id == old_id).values(sf_account_id=new_id))
        db.delete(row)
    for link in list(db.scalars(select(ProjectBroker).where(ProjectBroker.sf_account_id == old_id))):
        if not db.get(ProjectBroker, (link.sf_project_id, new_id)):
            db.add(ProjectBroker(sf_project_id=link.sf_project_id, sf_account_id=new_id))
        db.delete(link)
    db.flush()


def set_access(db: Session, project: Record, restricted: bool, broker_ids: set[str], admin: AdminUser) -> Access:
    """Replaces the project's setting. Caller commits."""
    project_id = project["Id"]
    row = db.get(ProjectAccess, project_id) or ProjectAccess(sf_project_id=project_id)
    row.restricted = restricted
    row.updated_by = admin.id
    db.add(row)
    db.flush()
    db.execute(delete(ProjectBroker).where(ProjectBroker.sf_project_id == project_id))
    if restricted:
        db.add_all(ProjectBroker(sf_project_id=project_id, sf_account_id=b) for b in sorted(broker_ids))
        # Those with their own list get the project on it.
        for account_id in db.scalars(select(BrokerAccess.sf_account_id).where(BrokerAccess.sf_account_id.in_(broker_ids))).all():
            if not db.get(BrokerProject, (account_id, project_id)):
                db.add(BrokerProject(sf_account_id=account_id, sf_project_id=project_id))
    detail = f"{project.get('Name')}: " + (f"{len(broker_ids)} selected broker(s)" if restricted else "all brokers")
    db.add(AuditLog(admin_id=admin.id, action="project_access", detail=detail))
    return Access(restricted, set(broker_ids) if restricted else set())
