"""
Approval of new leads. Nothing a broker submits goes to Salesforce until an admin, an HOD or a sales manager approves it.

Each submission is kept here as a LeadRequest ("LRQ..." Id). Every active admin, and the project's HODs and sales
managers (Projects -> Approvers in the portal), are emailed all its details with Approve/Reject links. Admins and the
project's HODs can also decide in the portal. The first decision counts: approving creates the lead in Salesforce (it
then becomes a normal LeadRecord), rejecting keeps it out of Salesforce and the broker sees the reason. When approving,
the reviewer can suggest another site visit date, which the broker is told.

Duplicates are by mobile number. For LEAD_LOCK_DAYS (30) after a lead is created nobody can submit the customer again
(a submission still waiting locks them too, a rejected one doesn't); the project's sales managers are told of the
attempt. After that a duplicate is accepted from the broker but flagged to the reviewers with the history of what's
already there, and approving it needs an explicit "approve anyway". A duplicate only Salesforce knows about shows up
when it refuses the lead (409): the request is then flagged and stays waiting for that same confirmation.
"""

import json
import logging
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html import escape

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app import lead_form, lead_store
from app.config import get_settings
from app.db import as_utc, utcnow
from app.models import ADMIN, HOD, AdminUser, AuditLog, LeadRecord, LeadRequest, LeadReviewLink, PartnerRecord, ProjectHod, ProjectSalesManager
from app.notify import EmailError, EmailSender, PushSender
from app.salesforce.base import DuplicateLead, Record, SalesforceError, SalesforceGateway
from app.security import hash_token, new_token

log = logging.getLogger("broker_app.lead_approvals")

PREFIX = "LRQ"
PENDING = "Pending"
APPROVED = "Approved"
REJECTED = "Rejected"
MAX_MANAGERS = 20
APP = "Channel Partner App"
# What the broker sees as the lead's status meanwhile.
SHOWN_PENDING = "Awaiting approval"
SHOWN_REJECTED = "Not approved"
ALREADY_REGISTERED = "This customer is already registered with Ambuja Neotia."
SALESFORCE_BLOCKS_DUPLICATES = (
    "Salesforce refused it because a lead with this mobile number already exists there. Its leads API has to support "
    "accepted duplicates (allowDuplicate) before this can go in."
)
UNKNOWN_LEAD = "unknown"  # LeadRequest.duplicate_lead_id when Salesforce refused a duplicate without saying which lead
IST = timezone(timedelta(hours=5, minutes=30))


class NotPending(Exception):
    """Already approved or rejected."""


class IsDuplicate(Exception):
    """The customer already exists and the reviewer hasn't accepted that. The request stays pending, now flagged."""


class BadVisitDate(ValueError):
    """The suggested site visit date can't be used; the message is shown to the reviewer."""


class NotSynced(Exception):
    """Approved, but Salesforce didn't take the lead (it stays pending, to try again)."""


def is_request_id(record_id: str) -> bool:
    return record_id.startswith(PREFIX)


# ---------- HODs ----------


def hods_by_project(db: Session) -> dict[str, list[AdminUser]]:
    q = (select(ProjectHod.sf_project_id, AdminUser).join(AdminUser, AdminUser.id == ProjectHod.hod_id)
         .where(AdminUser.role == HOD, AdminUser.is_active.is_(True)).order_by(AdminUser.name))
    result: dict[str, list[AdminUser]] = {}
    for project_id, hod in db.execute(q):
        result.setdefault(project_id, []).append(hod)
    return result


def hod_json(h: AdminUser) -> dict:
    return {"id": h.id, "name": h.name, "email": h.email}


def set_hods(db: Session, project: Record, hod_ids: set[int], admin: AdminUser) -> list[AdminUser]:
    """Replaces the HODs who approve the project's leads. Raises ValueError for someone who isn't an HOD. Caller commits."""
    hods = list(db.scalars(select(AdminUser).where(AdminUser.id.in_(hod_ids), AdminUser.role == HOD, AdminUser.is_active.is_(True))
                           .order_by(AdminUser.name)))
    if len(hods) != len(hod_ids):
        raise ValueError("One of the selected HODs was removed. Reload the page and try again.")
    db.execute(delete(ProjectHod).where(ProjectHod.sf_project_id == project["Id"]))
    db.add_all(ProjectHod(sf_project_id=project["Id"], hod_id=h.id) for h in hods)
    detail = f"{project.get('Name')}: " + (", ".join(h.name for h in hods) or "none")
    db.add(AuditLog(admin_id=admin.id, action="project_hods", detail=detail[:2000]))
    return hods


def may_review(db: Session, user: AdminUser, req: LeadRequest) -> bool:
    """Admins review every lead, HODs those of their projects."""
    return user.role == ADMIN or db.get(ProjectHod, (req.project_id, user.id)) is not None


# ---------- Sales managers ----------


def managers_for(db: Session, project_id: str) -> list[ProjectSalesManager]:
    q = select(ProjectSalesManager).where(ProjectSalesManager.sf_project_id == project_id).order_by(ProjectSalesManager.name)
    return list(db.scalars(q))


def managers_by_project(db: Session) -> dict[str, list[ProjectSalesManager]]:
    result: dict[str, list[ProjectSalesManager]] = {}
    for m in db.scalars(select(ProjectSalesManager).order_by(ProjectSalesManager.name)):
        result.setdefault(m.sf_project_id, []).append(m)
    return result


def manager_json(m: ProjectSalesManager) -> dict:
    return {"id": m.id, "name": m.name, "email": m.email}


def set_managers(db: Session, project: Record, managers: list[tuple[str, str]], admin: AdminUser) -> list[ProjectSalesManager]:
    """Replaces the project's sales managers with (name, email) pairs (emails are unique per project). Caller commits."""
    project_id = project["Id"]
    db.execute(delete(ProjectSalesManager).where(ProjectSalesManager.sf_project_id == project_id))
    rows, seen = [], set()
    for name, email in managers:
        email = email.strip().lower()
        if email in seen:
            continue
        seen.add(email)
        rows.append(ProjectSalesManager(sf_project_id=project_id, name=name.strip(), email=email))
    db.add_all(rows)
    detail = f"{project.get('Name')}: " + (", ".join(f"{r.name} <{r.email}>" for r in rows) or "none (admins approve)")
    db.add(AuditLog(admin_id=admin.id, action="project_sales_managers", detail=detail[:2000]))
    db.flush()
    return rows


# ---------- Lead requests ----------


def create(
    db: Session, *, partner_id: str, partner_name: str | None, project: Record, values: Record, endpoint_keys: dict[str, str],
    customer: tuple[str | None, str], mobile: str, email: str | None,
) -> LeadRequest:
    """Caller commits. `values`: the lead form values by Salesforce field; `customer`: (first name, last name)."""
    req = LeadRequest(
        id=PREFIX + secrets.token_hex(8).upper()[:15],
        partner_id=partner_id,
        partner_name=partner_name,
        project_id=project["Id"],
        project_name=project.get("Name"),
        first_name=customer[0],
        last_name=customer[1] or "",
        mobile=mobile,
        email=email,
        fields=json.dumps(values),
        endpoint_keys=json.dumps(endpoint_keys),
        status=PENDING,
    )
    db.add(req)
    db.flush()
    return req


def get(db: Session, request_id: str) -> LeadRequest | None:
    return db.get(LeadRequest, request_id) if is_request_id(request_id) else None


def for_broker(db: Session, partner_id: str, search: str | None = None) -> list[Record]:
    """The broker's leads still waiting for approval, and the rejected ones (approved ones are real leads now)."""
    q = select(LeadRequest).where(LeadRequest.partner_id == partner_id, LeadRequest.status != APPROVED)
    records = [as_enquiry(r) for r in db.scalars(q)]
    needle = (search or "").strip().lower()
    if needle:
        records = [e for e in records if any(needle in str(t or "").lower() for t in
                                             (f"{e['FirstName'] or ''} {e['LastName'] or ''}", e["MobilePhone"], e["Id"]))]
    return records


def list_requests(db: Session, status: str | None = PENDING) -> list[LeadRequest]:
    q = select(LeadRequest).order_by(LeadRequest.created_at.desc())
    if status:
        q = q.where(LeadRequest.status == status)
    return list(db.scalars(q))


def customer_name(req: LeadRequest) -> str:
    return " ".join(x for x in (req.first_name, req.last_name) if x) or "The customer"


def as_enquiry(req: LeadRequest) -> Record:
    """The lead shape the apps read. Status stays "New" (a Lead Status); Approval_Status says why it isn't in Salesforce."""
    fields = json.loads(req.fields)
    created = as_utc(req.created_at).isoformat() if req.created_at else None
    decided = as_utc(req.decided_at).isoformat() if req.decided_at else None
    return {
        **fields,
        "Id": req.id,
        "Enquiry_Number__c": None,
        "FirstName": req.first_name,
        "LastName": req.last_name,
        "MobilePhone": req.mobile,
        "Country_Code__c": fields.get("Country_Code__c") or "+91",
        "Email": req.email,
        "Project__c": req.project_id,
        "Project__r": {"Name": req.project_name},
        "Channel_Partner__c": req.partner_id,
        "Channel_Partner__r": {"Name": req.partner_name},
        "Status": "New",
        "Visible_Status": SHOWN_PENDING if req.status == PENDING else SHOWN_REJECTED,
        "Visible_Stage": None,
        "Approval_Status": req.status,
        "Rejection_Reason": req.rejection_reason,
        "CreatedDate": created,
        "LastModifiedDate": decided or created,
    }


def history(req: LeadRequest) -> list[Record]:
    created = as_utc(req.created_at).isoformat() if req.created_at else None
    steps = [{"NewValue": SHOWN_PENDING, "CreatedDate": created, "CreatedBy": {"Name": APP},
              "Note": "Waiting for Ambuja Neotia to approve it."}]
    if req.status == REJECTED and req.decided_at:
        steps.append({"NewValue": SHOWN_REJECTED, "CreatedDate": as_utc(req.decided_at).isoformat(),
                      "CreatedBy": {"Name": "Ambuja Neotia"}, "Note": req.rejection_reason})
    return steps


# ---------- Duplicates ----------


def _digits(value) -> str:
    return "".join(c for c in str(value or "") if c.isdigit())[-10:]


def customer_history(db: Session, sf: SalesforceGateway, mobile: str, leads: list[Record] | None = None, req: LeadRequest | None = None) -> list[dict]:
    """
    What's already there for a customer's mobile, for the reviewers only (it names other brokers): leads, submissions
    still waiting, and rejected ones, newest first, each with its history. `active` ones make a new one a duplicate; a
    rejected submission is only shown. `leads`: every lead, when the caller already has them. `req`: a submission to
    look back from (itself, its lead and later submissions are left out).
    """
    found = {e["Id"]: e for e in (leads if leads is not None else sf.list_enquiries()) if _digits(e.get("MobilePhone")) == mobile}
    other = sf.find_duplicate_lead(mobile=mobile)  # may also know leads that didn't come from a broker
    if other:
        found.setdefault(other["Id"], other)
    if req:
        found.pop(req.lead_id or "", None)

    result = []
    for e in found.values():
        steps = [
            {"label": h.get("OpportunityStage") or h.get("NewValue"), "date": h.get("CreatedDate"),
             "by": (h.get("CreatedBy") or {}).get("Name"), "note": None}
            for h in sf.enquiry_status_history(e["Id"])
        ]
        result.append({
            "id": e["Id"], "kind": "lead", "active": True, "partnerId": e.get("Channel_Partner__c"),
            "customer": " ".join(x for x in (e.get("FirstName"), e.get("LastName")) if x),
            "project": (e.get("Project__r") or {}).get("Name"), "broker": (e.get("Channel_Partner__r") or {}).get("Name"),
            "submitted": e.get("CreatedDate"), "status": e.get("Opportunity_Stage") or e.get("Status"),
            "siteVisit": e.get("Site_Visit_Date__c"), "steps": steps,
        })
    others = select(LeadRequest).where(LeadRequest.mobile == mobile, LeadRequest.status != APPROVED)
    if req:
        others = others.where(LeadRequest.id != req.id, LeadRequest.created_at < req.created_at)
    for r in db.scalars(others):
        created = as_utc(r.created_at).isoformat()
        steps = [{"label": "Submitted for approval", "date": created, "by": r.partner_name, "note": None}]
        if r.status == REJECTED and r.decided_at:
            steps.append({"label": "Rejected", "date": as_utc(r.decided_at).isoformat(), "by": r.decided_by, "note": r.rejection_reason})
        result.append({
            "id": r.id, "kind": "request", "active": r.status == PENDING, "partnerId": r.partner_id, "customer": customer_name(r),
            "project": r.project_name, "broker": r.partner_name, "submitted": created,
            "status": SHOWN_PENDING if r.status == PENDING else "Rejected", "siteVisit": None, "steps": steps,
        })
    result.sort(key=lambda d: d["submitted"] or "", reverse=True)
    if req and req.duplicate_lead_id and req.duplicate_lead_id not in found and req.duplicate_lead_id != req.lead_id:
        # Salesforce refused the lead over one that didn't come through the app, so we have no history for it.
        known = req.duplicate_lead_id != UNKNOWN_LEAD
        result.insert(0, {
            "id": req.duplicate_lead_id if known else None, "kind": "salesforce", "active": True, "partnerId": None, "customer": None,
            "project": None, "broker": None, "submitted": None, "status": "Already in Salesforce (not submitted through the app)",
            "siteVisit": None, "steps": [],
        })
    return result


def earlier_submissions(db: Session, sf: SalesforceGateway, req: LeadRequest, leads: list[Record] | None = None) -> list[dict]:
    return customer_history(db, sf, req.mobile, leads, req)


def lock(history: list[dict]) -> tuple[dict, datetime] | None:
    """(the newest lead or waiting submission, when the customer can be submitted again) while they're locked."""
    days = get_settings().lead_lock_days
    dated = [(datetime.fromisoformat(d["submitted"].replace("Z", "+00:00")), d) for d in history if d["active"] and d["submitted"]]
    if not dated or days <= 0:
        return None
    created, newest = max(dated, key=lambda x: as_utc(x[0]))
    until = as_utc(created) + timedelta(days=days)
    return (newest, until) if until > utcnow() else None


def is_duplicate(earlier: list[dict]) -> bool:
    return any(d["active"] for d in earlier)


def admin_record(db: Session, req: LeadRequest, earlier: list[dict] | None = None) -> Record:
    """as_enquiry plus what only reviewers may see. `earlier`: earlier_submissions (left out once decided)."""
    return {
        **as_enquiry(req),
        "Approval_Decided_By": req.decided_by,
        "Lead_Id": req.lead_id,
        "Sync_Error": req.sync_error,
        "Duplicate_Accepted": bool(req.duplicate_accepted),
        "Requested_Visit_Date": json.loads(req.fields).get(_visit_field(db)),
        "Suggested_Visit_Date": req.suggested_visit_date,
        "Is_Duplicate": is_duplicate(earlier or []),
        "Earlier_Submissions": earlier or [],
        "Details": [{"label": k, "value": v} for k, v in display_rows(db, req)],
    }


# ---------- Deciding ----------


def _visit_field(db: Session) -> str:
    """The Lead field the form's site visit date is stored under."""
    return next(f.sfField for f in lead_form.load(db) if f.key == "site_visit_date")


def _check_visit_date(value: str | None, requested: str | None) -> str | None:
    """The reviewer's date, or None when they left it empty or kept the broker's."""
    value = (value or "").strip()
    if not value or value == requested:
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise BadVisitDate("Enter the new site visit date as a valid date.") from None
    if day < datetime.now(IST).date():
        raise BadVisitDate("The new site visit date can't be in the past.")
    return day.isoformat()


def decide(
    db: Session, sf: SalesforceGateway, push: PushSender, req: LeadRequest, approve: bool, *,
    by: str, admin_id: int | None, reason: str | None, via: str, accept_duplicate: bool = False,
    visit_date: str | None = None,
) -> None:
    """
    Approves (creates the lead in Salesforce) or rejects a pending request and retires its links. `visit_date`: another
    site visit date suggested when approving (raises BadVisitDate). Caller commits,
    also after IsDuplicate and NotSynced: both leave the request pending with what was learned.
    """
    # Two reviewers can decide at the same moment: the second waits here, then finds it decided. Without this an
    # accepted duplicate could be created twice, as Salesforce no longer refuses it.
    db.refresh(req, with_for_update=True)
    if req.status != PENDING:
        raise NotPending
    if not approve:
        _finish(db, req, REJECTED, by, admin_id, reason, via)
        _push(db, push, req, "Lead not approved", f"{customer_name(req)} ({req.project_name}): {reason or 'not approved'}")
        return

    values = json.loads(req.fields)
    visit_field = _visit_field(db)
    suggested = _check_visit_date(visit_date, values.get(visit_field))
    duplicate = is_duplicate(earlier_submissions(db, sf, req))
    if duplicate and not accept_duplicate:
        raise IsDuplicate
    # Salesforce gets the suggested date as the visit date; our copy keeps the broker's date next to it.
    sent = {**values, visit_field: suggested} if suggested else values
    try:
        record = _created_after_all(db, sf, req) if req.sync_error else None
        if not record:
            record = sf.create_enquiry(
                {**sent, "Channel_Partner__c": req.partner_id, "LeadSource": APP},
                customer_name=customer_name(req) if (req.first_name or req.last_name) else None,
                endpoint_keys=json.loads(req.endpoint_keys or "{}"),
                allow_duplicate=duplicate,
            )
    except DuplicateLead as e:
        req.duplicate_lead_id = e.existing_id or UNKNOWN_LEAD
        if not duplicate:
            raise IsDuplicate from e  # only Salesforce knew: the reviewer now has to accept it
        req.sync_error = SALESFORCE_BLOCKS_DUPLICATES
        raise NotSynced(req.sync_error) from e
    except SalesforceError as e:
        req.sync_error = str(e)[:1000]
        log.error("Approved lead request %s not created in Salesforce: %s", req.id, e)
        raise NotSynced(str(e)) from e

    project = {"Id": req.project_id, "Name": req.project_name}
    lead_store.save(db, record, partner_id=req.partner_id, partner_name=req.partner_name, project=project,
                    values={**values, "Suggested_Site_Visit_Date__c": suggested} if suggested else values)
    req.suggested_visit_date = suggested
    req.lead_id = record["Id"]
    req.sync_error = None
    req.duplicate_accepted = duplicate
    _finish(db, req, APPROVED, by, admin_id, reason, f"{via}, duplicate accepted" if duplicate else via)
    visit = f" Suggested site visit: {show_date(suggested)}, instead of {show_date(values.get(visit_field)) or 'your date'}." if suggested else ""
    _push(db, push, req, "Lead approved", f"{customer_name(req)} ({req.project_name}) was approved and sent to Ambuja Neotia.{visit}",
          record["Id"])


def _created_after_all(db: Session, sf: SalesforceGateway, req: LeadRequest) -> Record | None:
    """An earlier approval failed, but the lead may have been created (e.g. Salesforce's answer timed out): the
    broker's lead for this mobile, made since the request, that we don't have yet. Avoids creating it twice."""
    fetch = getattr(sf, "broker_lead_statuses", None)
    for lead in (fetch(req.partner_id) if fetch else None) or []:
        lead_id, created = lead.get("leadId"), lead.get("createdDate")
        if not lead_id or not created or _digits(lead.get("mobile")) != req.mobile or db.get(LeadRecord, lead_id):
            continue
        if datetime.fromisoformat(created.replace("Z", "+00:00")) > as_utc(req.created_at):
            return {"Id": lead_id, "FirstName": req.first_name, "LastName": req.last_name, "MobilePhone": req.mobile,
                    "Email": req.email, "Status": lead.get("status")}
    return None


def _finish(db: Session, req: LeadRequest, status: str, by: str, admin_id: int | None, reason: str | None, via: str) -> None:
    req.status = status
    req.decided_by = by
    req.decided_at = utcnow()
    req.rejection_reason = reason if status == REJECTED else None
    db.execute(update(LeadReviewLink).where(LeadReviewLink.request_id == req.id, LeadReviewLink.used_at.is_(None)).values(used_at=utcnow()))
    action = "lead_approve" if status == APPROVED else "lead_reject"
    detail = f"{req.id} ({customer_name(req)}, {req.project_name}) by {by} via {via}" + (f": {reason}" if reason else "")
    db.add(AuditLog(admin_id=admin_id, action=action, sf_account_id=req.partner_id, detail=detail[:2000]))


def _push(db: Session, push: PushSender, req: LeadRequest, title: str, body: str, lead_id: str | None = None) -> None:
    partner = db.get(PartnerRecord, req.partner_id)
    if partner and partner.push_token:
        push.send(partner.push_token, title, body, {"type": "lead_approval", "leadId": lead_id or req.id, "status": req.status})


# ---------- Email links ----------


@dataclass
class ReviewEmail:
    to: str
    name: str
    approve_url: str
    reject_url: str


def create_links(db: Session, req: LeadRequest) -> list[ReviewEmail]:
    """One single-use link per active admin, and per HOD and sales manager of the project (one per address). Caller commits."""
    settings = get_settings()
    admins = db.scalars(select(AdminUser).where(AdminUser.role == ADMIN, AdminUser.is_active.is_(True)).order_by(AdminUser.id)).all()
    hods = hods_by_project(db).get(req.project_id, [])
    reviewers: dict[str, tuple[str, int | None]] = {a.email.lower(): (a.name, a.id) for a in [*admins, *hods]}
    for m in managers_for(db, req.project_id):
        reviewers.setdefault(m.email.lower(), (m.name, None))
    emails = []
    for address, (name, admin_id) in reviewers.items():
        token, token_hash = new_token()
        db.add(LeadReviewLink(token_hash=token_hash, request_id=req.id, manager_name=name, manager_email=address, admin_id=admin_id,
                              expires_at=utcnow() + timedelta(days=settings.review_link_days)))
        base = f"{settings.public_base_url}/lead-review?token={token}"
        emails.append(ReviewEmail(address, name, f"{base}&action=approve", f"{base}&action=reject"))
    return emails


def find_link(db: Session, token: str) -> LeadReviewLink | None:
    return db.scalar(select(LeadReviewLink).where(LeadReviewLink.token_hash == hash_token(token)))


def show_date(value: str | None) -> str:
    """"2026-12-01" -> "01 Dec 2026"; with a time, in India time: "01 Dec 2026, 12:00 PM IST"."""
    if not value:
        return ""
    try:
        if len(value) == 10:
            return date.fromisoformat(value).strftime("%d %b %Y")
        return as_utc(datetime.fromisoformat(value.replace("Z", "+00:00"))).astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
    except ValueError:
        return value


def display_rows(db: Session, req: LeadRequest) -> list[tuple[str, str]]:
    """Everything about the submission: each lead form field (also the ones left empty) and the broker's details."""
    values = json.loads(req.fields)
    rows: list[tuple[str, str]] = []
    for f in lead_form.load(db):
        value = req.project_name if f.type == "project" else values.get(f.sfField)
        if value in (None, ""):
            if f.enabled:
                rows.append((f.label, "Not provided"))
            continue
        rows.append((f.label, show_date(str(value)) if f.type == "date" else str(value)))
    partner = db.get(PartnerRecord, req.partner_id)
    rows.append(("Channel Partner", req.partner_name or (partner.name if partner else None) or req.partner_id))
    if partner:
        rows += [("Channel Partner mobile", partner.mobile or ""), ("Channel Partner email", partner.email or "")]
    rows += [("Submitted on", show_date(as_utc(req.created_at).isoformat())), ("Request no.", req.id)]
    return [(k, v) for k, v in rows if v]


def earlier_rows(d: dict) -> list[tuple[str, str]]:
    """One earlier submission as (label, value), for the email and the review page."""
    number = "Lead" if d["kind"] != "request" else "Request no."
    rows = [(number, d["id"] or "Not given by Salesforce"), ("Customer", d["customer"]), ("Project", d["project"]), ("Channel Partner", d["broker"]),
            ("Submitted on", show_date(d["submitted"])), ("Current status", d["status"]), ("Site visit", show_date(d["siteVisit"]))]
    return [(k, v) for k, v in rows if v]


def step_text(step: dict) -> str:
    parts = [show_date(step["date"]), step["label"] or "", f"by {step['by']}" if step["by"] else "", step["note"] or ""]
    return " · ".join(x for x in parts if x)


def history_html(earlier: list[dict]) -> str:
    """The duplicate warning and the customer's history (empty when there's none): the email and the review page."""
    if not earlier:
        return ""
    if is_duplicate(earlier):
        head = (
            '<div style="background:#B91C1C;color:#fff;padding:12px 16px;font-weight:bold;font-size:16px">&#9888; DUPLICATE LEAD</div>'
            '<div style="padding:12px 16px 0">A customer with this mobile number is already registered. '
            "Check the history below.</div>"
        )
        colour = "#B91C1C"
    else:
        head = ('<div style="padding:12px 16px 0"><strong>Submitted before and rejected.</strong> '
                "This customer isn't registered, but was rejected earlier.</div>")
        colour = "#F7941D"
    items = ""
    for d in earlier:
        steps = "".join(f'<li style="margin:3px 0">{escape(step_text(s))}</li>' for s in d["steps"])
        timeline = f'<div style="color:#5B6B7C;font-size:13px">History</div><ul style="margin:4px 0 0;padding-left:18px;font-size:13px">{steps}</ul>' if steps else ""
        items += f'<div style="padding:4px 16px 14px;border-top:1px solid #F0D5D5;margin-top:12px">{_table(earlier_rows(d))}{timeline}</div>'
    return f'<div style="border:2px solid {colour};border-radius:8px;overflow:hidden;margin:18px 0">{head}{items}</div>'


def history_text(earlier: list[dict]) -> str:
    if not earlier:
        return ""
    title = "*** DUPLICATE LEAD: a customer with this mobile number is already registered ***" if is_duplicate(earlier) else "Submitted before and rejected"
    blocks = ["\n".join([f"{k}: {v}" for k, v in earlier_rows(d)] + [f"  - {step_text(s)}" for s in d["steps"]]) for d in earlier]
    return "\n\n".join([title, *blocks]) + "\n\n"


def _shell(body: str) -> str:
    return f"""\
<div style="font-family:Arial,Helvetica,sans-serif;max-width:560px;margin:0 auto;color:#14293B">
  <div style="background:#1C4F78;border-bottom:3px solid #F7941D;padding:18px 24px;color:#fff;font-size:18px;font-weight:bold">
    Ambuja Neotia Partners
  </div>
  <div style="padding:24px">{body}</div>
</div>"""


def _table(rows: list[tuple[str, str]]) -> str:
    cells = "".join(
        f'<tr><td style="padding:6px 12px 6px 0;color:#5B6B7C">{escape(k)}</td><td style="padding:6px 0;font-weight:bold">{escape(v)}</td></tr>'
        for k, v in rows if v
    )
    return f'<table style="border-collapse:collapse;margin:16px 0">{cells}</table>'


def send_review_emails(
    mailer: EmailSender, customer: str, project: str | None, rows: list[tuple[str, str]], earlier: list[dict], emails: list[ReviewEmail],
) -> None:
    """Background task: a mail problem must not fail the broker's submission (admins can decide in the portal)."""
    days = get_settings().review_link_days
    duplicate = is_duplicate(earlier)
    # One line: a customer name can't break the header.
    subject = " ".join(f"Lead approval needed{' [DUPLICATE]' if duplicate else ''}: {customer} ({project})".split())
    intro = f"A channel partner has submitted a lead for {project}. It only goes to Salesforce if you approve it."
    button = ("display:inline-block;padding:12px 28px;border-radius:8px;color:#fff;font-weight:bold;"
              "text-decoration:none;font-size:15px;margin:0 10px 8px 0")
    approve = "Review duplicate" if duplicate else "Approve"
    for e in emails:
        text = (f"Hello {e.name},\n\n{intro}\n\n{history_text(earlier)}Lead details\n" + "\n".join(f"{k}: {v}" for k, v in rows)
                + f"\n\n{approve}: {e.approve_url}\nReject: {e.reject_url}\n\nThese links work once and expire in {days} days.\n")
        html = _shell(
            f"<p>Hello {escape(e.name)},</p><p>{escape(intro)}</p>{history_html(earlier)}<p><strong>Lead details</strong></p>{_table(rows)}"
            f'<p style="margin:24px 0"><a href="{escape(e.approve_url)}" style="{button};background:{"#A35500" if duplicate else "#15803D"}">{approve}</a>'
            f'<a href="{escape(e.reject_url)}" style="{button};background:#B91C1C">Reject</a></p>'
            f'<p style="color:#5B6B7C;font-size:13px">Each button opens a page to confirm your decision. The links work once '
            f"and expire in {days} days. The first person to decide settles it.</p>"
        )
        try:
            mailer.send(e.to, subject, text, html)
        except EmailError as err:
            log.error("Couldn't email %s about a lead waiting for approval: %s", e.to, err)


def send_lock_alert(
    mailer: EmailSender, to: list[tuple[str, str]], *, broker: str, customer: str, mobile: str, project: str | None, until: datetime, history: list[dict],
) -> None:
    """Background task: tells the project's sales managers ((name, email)) that a locked customer was submitted again."""
    subject = " ".join(f"Duplicate lead blocked: {customer} ({mobile})".split())
    intro = (f"{broker} tried to submit {customer} ({mobile}) for {project}. The customer is already registered, so it was blocked. "
             f"They can be submitted again from {until.astimezone(IST).strftime('%d %b %Y')}. Nothing for you to do.")
    for name, email in to:
        try:
            mailer.send(email, subject, f"Hello {name},\n\n{intro}\n\n{history_text(history)}",
                        _shell(f"<p>Hello {escape(name)},</p><p>{escape(intro)}</p>{history_html(history)}"))
        except EmailError as err:
            log.error("Couldn't email sales manager %s about a blocked duplicate: %s", email, err)
