"""
Which Salesforce org the app is connected to, and the data we hold that this org doesn't have (Settings -> Salesforce).

We keep our own copy of some things Salesforce can't give back: brokers we've seen, their logins and registrations,
the leads they submitted, bookings, withdrawals, and each project's setup (visibility, HODs, brokerage, photos,
documents). All of it is keyed by Salesforce Ids, and Ids belong to one org. After switching the credentials (from
the test sandbox to production, say), what was recorded against the old org would still show in the portal and the
app. Here admins see it and remove it.

- A broker is "not in this org" when our database knows their account Id but Salesforce's own list doesn't have it.
  Removing one removes their login, registration, documents and project lists, and their leads, bookings and
  withdrawals.
- A project is "not in this org" when Salesforce doesn't list it for the app. That also covers a project that is
  only hidden from the app for now, so removing project setup is a separate choice.
- "All leads and withdrawals" starts the activity from scratch, for a switch from a test org.

Admin users and every portal setting (email, SMS, forms, lead rules, statuses) are never touched. Registrations
still waiting for a decision aren't either: they don't belong to an org until approved.
"""

import json
from typing import Any

from sqlalchemy import delete, false, func, or_, select, true
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import utcnow
from app.models import (
    AdminUser,
    AppSetting,
    AuditLog,
    AuthSession,
    Booking,
    BrokerAccess,
    BrokerCredential,
    BrokerDocument,
    BrokerProject,
    LeadRecord,
    LeadRequest,
    LeadReviewLink,
    LeadStatusEvent,
    PartnerRecord,
    ProjectAccess,
    ProjectBroker,
    ProjectBrokerage,
    ProjectContent,
    ProjectHod,
    ProjectMedia,
    ProjectSalesManager,
    Registration,
    ReviewLink,
    SiteVisitEvent,
    Withdrawal,
    WithdrawalBill,
    WithdrawalReviewLink,
)
KEY = "salesforce_org"
# Registrations not yet in Salesforce use their own Id ("REG...") in place of an account Id.
REGISTRATION_PREFIX = "REG"
LIST_LIMIT = 50


class CleanupRefused(Exception):
    pass


def recorded_org(db: Session) -> dict | None:
    """The org the data was last confirmed to belong to: set by a cleanup, or by an admin confirming it."""
    row = db.get(AppSetting, KEY)
    return json.loads(row.value) if row else None


def record_org(db: Session, org: dict, admin: AdminUser) -> None:
    row = db.get(AppSetting, KEY) or AppSetting(key=KEY)
    row.value = json.dumps({
        "orgId": org.get("orgId"),
        "instanceUrl": org.get("instanceUrl"),
        "sandbox": bool(org.get("sandbox")),
        "since": utcnow().isoformat(),
        "by": admin.name,
    })
    row.updated_by = admin.id
    db.add(row)


def _connection(sf: Any) -> tuple[dict | None, str | None]:
    info = getattr(sf, "connection_info", None)
    if info is None:
        return None, "This Salesforce connection can't report its org."
    try:
        return info(), None
    except Exception as e:  # noqa: BLE001 - any failure is shown to the admin
        return None, str(e) or e.__class__.__name__


def _salesforce_ids(sf: Any) -> tuple[set[str] | None, set[str] | None, dict[str, str], str | None]:
    """(partner Ids, project Ids, project names) as Salesforce has them now; None where it can't say."""
    try:
        projects = sf.list_projects()
    except Exception as e:  # noqa: BLE001
        return None, None, {}, f"Couldn't read the projects: {e}"
    names = {p["Id"]: p.get("Name") or p["Id"] for p in projects}
    try:
        partners = sf.partner_ids_in_salesforce(fresh=True)
    except Exception as e:  # noqa: BLE001
        return None, set(names), names, f"Couldn't read the broker accounts: {e}"
    return partners, set(names), names, None


def _local_broker_ids(db: Session) -> set[str]:
    ids: set[str] = set()
    for column in (
        PartnerRecord.sf_account_id,
        BrokerCredential.sf_account_id,
        Registration.sf_account_id,
        LeadRecord.partner_id,
        LeadRequest.partner_id,
        Booking.partner_id,
        Withdrawal.partner_id,
        BrokerAccess.sf_account_id,
        BrokerProject.sf_account_id,
        ProjectBroker.sf_account_id,
    ):
        ids.update(i for i in db.scalars(select(column).distinct()) if i)
    return {i for i in ids if not i.startswith(REGISTRATION_PREFIX)}


def _local_project_ids(db: Session) -> set[str]:
    ids: set[str] = set()
    for column in (
        ProjectAccess.sf_project_id,
        ProjectMedia.sf_project_id,
        ProjectBrokerage.sf_project_id,
        ProjectHod.sf_project_id,
        ProjectSalesManager.sf_project_id,
        ProjectContent.sf_project_id,
        BrokerProject.sf_project_id,
        LeadRecord.project_id,
        LeadRequest.project_id,
        Booking.project_id,
    ):
        ids.update(i for i in db.scalars(select(column).distinct()) if i)
    return ids


def _count(db: Session, model: Any, *where: Any) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def _selection(
    db: Session, brokers: set[str] | None = None, projects: set[str] | None = None, everything: bool = False,
) -> dict[str, list]:
    """The leads, lead requests, bookings and withdrawals of these brokers or projects (or all of them)."""
    def of(partner_col: Any, project_col: Any) -> Any:
        if everything:
            return true()
        conds = ([partner_col.in_(brokers)] if brokers else []) + ([project_col.in_(projects)] if projects else [])
        return or_(*conds) if conds else false()

    leads = list(db.scalars(select(LeadRecord.id).where(of(LeadRecord.partner_id, LeadRecord.project_id))))
    requests = list(db.scalars(select(LeadRequest.id).where(of(LeadRequest.partner_id, LeadRequest.project_id))))
    bookings = list(db.scalars(select(Booking.lead_id).where(or_(of(Booking.partner_id, Booking.project_id), Booking.lead_id.in_(leads)))))
    withdrawals = list(db.scalars(select(Withdrawal.id).where(or_(
        true() if everything else (Withdrawal.partner_id.in_(brokers) if brokers else false()),
        Withdrawal.lead_id.in_(bookings + leads),
    ))))
    return {"leads": leads, "leadRequests": requests, "bookings": bookings, "withdrawals": withdrawals}


def _activity(db: Session, brokers: set[str] | None = None, projects: set[str] | None = None) -> dict[str, int]:
    picked = _selection(db, brokers, projects, everything=brokers is None and projects is None)
    return {k: len(v) for k, v in picked.items()}


def _broker_rows(db: Session, ids: set[str]) -> list[dict]:
    rows = []
    for account_id in sorted(ids):
        rec = db.get(PartnerRecord, account_id)
        reg = db.scalar(select(Registration).where(Registration.sf_account_id == account_id).limit(1))
        name = (rec.name if rec else None) or (reg.name if reg else None)
        if not name:
            name = db.scalar(select(LeadRecord.partner_name).where(LeadRecord.partner_id == account_id).limit(1))
        rows.append({
            "id": account_id,
            "name": name,
            "mobile": (rec.mobile if rec else None) or (reg.mobile if reg else None),
            "leads": _count(db, LeadRecord, LeadRecord.partner_id == account_id),
        })
    rows.sort(key=lambda r: (-(r["leads"] or 0), (r["name"] or "").lower()))
    return rows


def _project_rows(db: Session, ids: set[str]) -> list[dict]:
    rows = []
    for project_id in sorted(ids):
        name = db.scalar(select(LeadRecord.project_name).where(LeadRecord.project_id == project_id).limit(1)) or db.scalar(
            select(LeadRequest.project_name).where(LeadRequest.project_id == project_id).limit(1)
        )
        rows.append({
            "id": project_id,
            "name": name,
            "leads": _count(db, LeadRecord, LeadRecord.project_id == project_id),
            "hasSetup": any(
                _count(db, model, col == project_id)
                for model, col in (
                    (ProjectAccess, ProjectAccess.sf_project_id),
                    (ProjectMedia, ProjectMedia.sf_project_id),
                    (ProjectBrokerage, ProjectBrokerage.sf_project_id),
                    (ProjectHod, ProjectHod.sf_project_id),
                    (ProjectContent, ProjectContent.sf_project_id),
                )
            ),
        })
    return rows


def status(db: Session, sf: Any, mode: str) -> dict:
    org, error = _connection(sf)
    recorded = recorded_org(db)
    result: dict[str, Any] = {
        "mode": mode,
        "connected": org is not None,
        "error": error,
        "org": org,
        "recordedOrg": recorded,
        # The data was confirmed for a different org than the one connected now.
        "orgChanged": bool(org and recorded and recorded.get("orgId") and org.get("orgId") and recorded["orgId"] != org["orgId"]),
        "totals": _activity(db),
        "brokersInDatabase": len(_local_broker_ids(db)),
    }
    if org is None:
        return result
    partners, projects, _, read_error = _salesforce_ids(sf)
    result["error"] = read_error
    result["salesforce"] = {
        "brokers": None if partners is None else len(partners),
        "projects": None if projects is None else len(projects),
    }
    old_brokers = None if partners is None else _local_broker_ids(db) - partners
    old_projects = None if projects is None else _local_project_ids(db) - projects
    result["notInOrg"] = {
        "brokers": None if old_brokers is None else {
            "count": len(old_brokers),
            "items": _broker_rows(db, old_brokers)[:LIST_LIMIT],
            "activity": _activity(db, brokers=old_brokers),
        },
        "projects": None if old_projects is None else {
            "count": len(old_projects),
            "items": _project_rows(db, old_projects)[:LIST_LIMIT],
            "activity": _activity(db, projects=old_projects),
        },
    }
    return result


# ---------- Removing ----------

def _remove_activity(db: Session, brokers: set[str], projects: set[str], everything: bool) -> dict[str, int]:
    """Leads (with their history), lead requests, bookings and withdrawals; of these brokers or projects, or all."""
    picked = _selection(db, brokers, projects, everything)
    leads, requests, bookings, withdrawals = picked["leads"], picked["leadRequests"], picked["bookings"], picked["withdrawals"]
    if withdrawals:
        db.execute(delete(WithdrawalReviewLink).where(WithdrawalReviewLink.withdrawal_id.in_(withdrawals)))
        db.execute(delete(WithdrawalBill).where(WithdrawalBill.withdrawal_id.in_(withdrawals)))
        db.execute(delete(Withdrawal).where(Withdrawal.id.in_(withdrawals)))
    if bookings:
        db.execute(delete(Booking).where(Booking.lead_id.in_(bookings)))
    if leads:
        db.execute(delete(LeadStatusEvent).where(LeadStatusEvent.lead_id.in_(leads)))
        db.execute(delete(SiteVisitEvent).where(SiteVisitEvent.lead_id.in_(leads)))
        db.execute(delete(LeadRecord).where(LeadRecord.id.in_(leads)))
    if requests:
        db.execute(delete(LeadReviewLink).where(LeadReviewLink.request_id.in_(requests)))
        db.execute(delete(LeadRequest).where(LeadRequest.id.in_(requests)))
    return {k: len(v) for k, v in picked.items()}


def _remove_brokers(db: Session, ids: set[str]) -> int:
    if not ids:
        return 0
    registration_ids = list(db.scalars(select(Registration.id).where(Registration.sf_account_id.in_(ids))))
    db.execute(delete(AuthSession).where(AuthSession.kind == "broker", AuthSession.sf_account_id.in_(ids)))
    db.execute(delete(BrokerCredential).where(BrokerCredential.sf_account_id.in_(ids)))
    db.execute(delete(ReviewLink).where(ReviewLink.sf_account_id.in_(ids)))
    db.execute(delete(BrokerProject).where(BrokerProject.sf_account_id.in_(ids)))
    db.execute(delete(BrokerAccess).where(BrokerAccess.sf_account_id.in_(ids)))
    db.execute(delete(ProjectBroker).where(ProjectBroker.sf_account_id.in_(ids)))
    if registration_ids:
        db.execute(delete(BrokerDocument).where(BrokerDocument.registration_id.in_(registration_ids)))
        db.execute(delete(Registration).where(Registration.id.in_(registration_ids)))
    db.execute(delete(PartnerRecord).where(PartnerRecord.sf_account_id.in_(ids)))
    return len(ids)


def _remove_project_setup(db: Session, ids: set[str]) -> tuple[int, list[str]]:
    """Each project's visibility, HODs and sales managers, brokerage, look and uploads. Returns the files to delete."""
    if not ids:
        return 0, []
    files: list[str] = []
    for media in db.scalars(select(ProjectMedia).where(ProjectMedia.sf_project_id.in_(ids))):
        files += [f for f in (media.icon_file, media.cover_file) if f]
    files += [f for f in db.scalars(select(ProjectContent.file).where(ProjectContent.sf_project_id.in_(ids))) if f]
    db.execute(delete(ProjectBroker).where(ProjectBroker.sf_project_id.in_(ids)))
    db.execute(delete(ProjectAccess).where(ProjectAccess.sf_project_id.in_(ids)))
    db.execute(delete(BrokerProject).where(BrokerProject.sf_project_id.in_(ids)))
    db.execute(delete(ProjectMedia).where(ProjectMedia.sf_project_id.in_(ids)))
    db.execute(delete(ProjectContent).where(ProjectContent.sf_project_id.in_(ids)))
    db.execute(delete(ProjectBrokerage).where(ProjectBrokerage.sf_project_id.in_(ids)))
    db.execute(delete(ProjectHod).where(ProjectHod.sf_project_id.in_(ids)))
    db.execute(delete(ProjectSalesManager).where(ProjectSalesManager.sf_project_id.in_(ids)))
    return len(ids), files


def clean(db: Session, sf: Any, admin: AdminUser, *, brokers: bool, projects: bool, all_activity: bool) -> tuple[dict, list[str]]:
    """
    Removes what the admin chose, then records the connected org as the one the data belongs to. Refuses when
    Salesforce can't be read, or says it has no brokers or projects at all (more likely a fault than the truth).
    Returns the counts and the media files to delete once committed.
    """
    org, error = _connection(sf)
    if org is None:
        raise CleanupRefused(f"Salesforce can't be reached, so nothing was removed: {error}")
    partner_ids, project_ids, _, read_error = _salesforce_ids(sf)
    if brokers:
        if partner_ids is None:
            raise CleanupRefused(read_error or "Salesforce can't list its broker accounts, so we can't tell which are missing.")
        if not partner_ids:
            raise CleanupRefused("Salesforce returned no broker accounts at all. Nothing was removed; check the connection first.")
    if projects:
        if project_ids is None:
            raise CleanupRefused(read_error or "Salesforce can't list its projects.")
        if not project_ids:
            raise CleanupRefused("Salesforce returned no projects at all. Nothing was removed; check the connection first.")

    old_brokers = (_local_broker_ids(db) - partner_ids) if brokers and partner_ids else set()
    old_projects = (_local_project_ids(db) - project_ids) if projects and project_ids else set()
    activity = _remove_activity(db, old_brokers, old_projects, all_activity)
    removed_brokers = _remove_brokers(db, old_brokers)
    removed_projects, files = _remove_project_setup(db, old_projects)
    counts = {"brokers": removed_brokers, "projects": removed_projects, **activity}

    record_org(db, org, admin)
    db.add(AuditLog(
        admin_id=admin.id,
        action="salesforce_data_cleaned",
        detail=json.dumps({"org": org.get("orgId"), "allActivity": all_activity, **counts}),
    ))
    return counts, files


def confirm_org(db: Session, sf: Any, admin: AdminUser) -> dict:
    """Records the connected org as the data's own without removing anything."""
    org, error = _connection(sf)
    if org is None:
        raise CleanupRefused(f"Salesforce can't be reached: {error}")
    record_org(db, org, admin)
    db.add(AuditLog(admin_id=admin.id, action="salesforce_org_confirmed", detail=org.get("orgId")))
    return org



# ---------- Test accounts ----------

TEST_ACCOUNT_MESSAGE = "This is a test account. It can only be used in the Partner360 Test app."


def is_test_account(sf: Any, account_id: str) -> bool:
    """
    On the test server (ENVIRONMENT_LABEL set, TEST-SETUP.md) every account is a test one. Elsewhere, an account the
    connected org doesn't have: one created while the app used the sandbox. If Salesforce can't say, it isn't.
    """
    if get_settings().environment_label:
        return True
    ids = getattr(sf, "partner_ids_in_salesforce", None)
    if ids is None or not account_id or account_id.startswith(REGISTRATION_PREFIX):
        return False
    try:
        known = ids()
    except Exception:  # noqa: BLE001 - never lock real brokers out because Salesforce is slow
        return False
    return known is not None and account_id not in known


def refuse_test_login(sf: Any, account_id: str) -> bool:
    """Production refuses logins to test accounts; the test server is where they work."""
    return not get_settings().environment_label and is_test_account(sf, account_id)
