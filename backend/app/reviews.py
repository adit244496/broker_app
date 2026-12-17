"""
Deciding a broker registration, from the portal or an emailed Approve/Deny link, and the email that tells
every admin, HOD and sales manager a registration is waiting. An HOD or an admin decides, and the first decision
counts; sales managers are only informed.
"""

import logging
from dataclasses import dataclass, field
from datetime import timedelta
from html import escape

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import utcnow
from app.models import ADMIN, HEAD, SALES_MANAGER, AdminUser, AuditLog, ReviewLink
from app.notify import Attachment, EmailError, EmailSender, PushSender, fitting
from app import account_form, project_access, registrations, sales_managers
from app.partners import notify_if_ready, sync_partner
from app.rera import APPLICATION, NUMBER
from app.salesforce.base import APPROVED, PENDING, REJECTED, Record, SalesforceGateway
from app.security import hash_token, new_token

log = logging.getLogger("broker_app.reviews")

RERA_NOTE = "Their RERA isn't approved yet (application number only), so they can't submit leads until the RERA number is recorded in the portal."


class NotPending(Exception):
    """The registration was already decided (or doesn't exist)."""


def active_reviewers(db: Session) -> list[AdminUser]:
    """Every HOD and admin. Sales managers don't decide registrations."""
    return list(db.scalars(select(AdminUser).where(AdminUser.role.in_((ADMIN, HEAD)), AdminUser.is_active.is_(True)).order_by(AdminUser.id)))


class BadProjects(ValueError):
    """The projects chosen for a broker can't be used; the message is shown to the reviewer."""


def projects_to_give(db: Session, sf: SalesforceGateway, user: AdminUser) -> list[Record]:
    """The projects this reviewer can choose for a broker: all for admins, their own for HODs."""
    mine = sales_managers.project_ids(db, user)
    return [p for p in sf.list_projects() if mine is None or p["Id"] in mine]


def give_projects(db: Session, sf: SalesforceGateway, user: AdminUser, account_id: str, chosen: set[str] | None, *, new: bool) -> None:
    """Sets the projects a broker sees (`chosen` None = all, also later ones). `new`: their registration is being
    approved, so at least one is needed. Raises BadProjects. Caller commits."""
    scope = sales_managers.project_ids(db, user)
    if chosen is None:
        if scope is not None:
            raise BadProjects("Only an admin can give a broker every project. Choose from your own projects.")
    else:
        options = {p["Id"] for p in projects_to_give(db, sf, user)}
        if new and not options:
            raise BadProjects("You have no projects to give this broker. Ask an admin to add you to your projects, or to approve this registration.")
        if chosen - options:
            raise BadProjects("One of the selected projects isn't available any more. Reload the page and try again.")
        if new and not chosen:
            raise BadProjects("Choose at least one project for this broker.")
    project_access.set_broker_projects(db, account_id, chosen, projects=sf.list_projects(), scope=scope, by=user, new=new)


def decide(
    db: Session,
    sf: SalesforceGateway,
    push: PushSender,
    account_id: str,
    approve: bool,
    *,
    actor: AdminUser,
    reason: str | None = None,
    via: str,
) -> Record:
    """Approves or rejects a pending registration, records who did it, and retires the registration's email
    links. Caller commits.

    Approving a registration from the app (Id "REG...") creates the account in Salesforce; a rejected one never
    reaches it. An account already in Salesforce as Pending Approval is updated there."""
    reg = registrations.get(db, account_id)
    if reg:
        # Two reviewers can decide at the same moment: the second waits here, then finds it decided.
        db.refresh(reg, with_for_update=True)
        if reg.status != PENDING:
            raise NotPending
        partner = registrations.approve(db, sf, push, reg) if approve else registrations.reject(reg, reason)
        _close(db, account_id, approve, actor, reason, via)
        return partner

    partner = sf.get_partner(account_id)
    if not partner or partner["Partner_Status__c"] != PENDING:
        raise NotPending
    if approve:
        # Normally Approved, not Active: the broker can log in once Salesforce reports them as added.
        partner = sf.set_partner_status(account_id, APPROVED)
        record = sync_partner(db, partner)
        # Until Salesforce has an "added" flag, approval itself makes the broker ready: tell them now.
        notify_if_ready(db, record, push)
    else:
        partner = sf.set_partner_status(account_id, REJECTED, reason)
        record = sync_partner(db, partner)
        # Kept here too, for as long as Salesforce has no rejection reason field.
        record.rejection_reason = partner.get("Rejection_Reason__c") or reason
    _close(db, account_id, approve, actor, reason, via)
    return partner


def _close(db: Session, account_id: str, approve: bool, actor: AdminUser, reason: str | None, via: str) -> None:
    db.execute(
        update(ReviewLink)
        .where(ReviewLink.sf_account_id == account_id, ReviewLink.used_at.is_(None))
        .values(used_at=utcnow())
    )
    db.add(
        AuditLog(
            admin_id=actor.id,
            action="approve" if approve else "reject",
            sf_account_id=account_id,
            detail=f"via {via}" + (f": {reason}" if reason else ""),
        )
    )


def get_record(db: Session, sf: SalesforceGateway, record_id: str) -> Record | None:
    """A pending app registration (Id "REG...") or a Salesforce Channel Partner account."""
    reg = registrations.get(db, record_id)
    if reg:
        return registrations.as_partner(reg)
    return sf.get_partner(record_id)


def last_decision(db: Session, account_id: str) -> tuple[str, str | None] | None:
    """("approve"|"reject", who) for a registration that has been decided."""
    row = db.scalar(
        select(AuditLog)
        .where(AuditLog.sf_account_id == account_id, AuditLog.action.in_(("approve", "reject")))
        .order_by(AuditLog.id.desc())
    )
    if not row:
        return None
    who = db.get(AdminUser, row.admin_id) if row.admin_id else None
    return row.action, who.name if who else None


@dataclass
class ReviewEmail:
    to: str
    name: str
    # Both empty for a sales manager, who can't decide.
    approve_url: str = ""
    deny_url: str = ""
    documents: list[tuple[str, str]] = field(default_factory=list)  # (label, link; no link for a sales manager)


def create_review_links(db: Session, partner: Record, documents: list[dict] | None = None) -> list[ReviewEmail]:
    """One single-use link per HOD and admin for this registration, which also opens its documents
    (broker_documents.for_review). Sales managers get a copy without links. Caller commits."""
    settings = get_settings()
    emails = []
    for reviewer in active_reviewers(db):
        token, token_hash = new_token()
        db.add(
            ReviewLink(
                token_hash=token_hash,
                sf_account_id=partner["Id"],
                hod_id=reviewer.id,
                expires_at=utcnow() + timedelta(days=settings.review_link_days),
            )
        )
        base = f"{settings.public_base_url}/broker-review/review?token={token}"
        docs = [(d["label"], f"{settings.public_base_url}/broker-review/document?token={token}&id={d['id']}") for d in documents or [] if d["id"]]
        emails.append(ReviewEmail(reviewer.email, reviewer.name, f"{base}&action=approve", f"{base}&action=deny", docs))
    managers = db.scalars(select(AdminUser).where(AdminUser.role == SALES_MANAGER, AdminUser.is_active.is_(True)).order_by(AdminUser.id))
    uploaded = [(d["label"], "") for d in documents or [] if d["id"]]
    return emails + [ReviewEmail(m.email, m.name, documents=uploaded) for m in managers]


def find_link(db: Session, token: str) -> ReviewLink | None:
    return db.scalar(select(ReviewLink).where(ReviewLink.token_hash == hash_token(token)))


def send_review_emails(mailer: EmailSender, partner: Record, emails: list[ReviewEmail], rows: list[dict] | None = None,
                       attachments: list[Attachment] | None = None) -> None:
    """
    Run after the response (background task): a mail problem must not fail the registration. `rows`: the
    registration's details as account_form.display_rows gives them (the admin's account form). `attachments`: its documents.
    """
    if rows is None:
        rows = account_form.display_rows(account_form.default_fields(), partner)
    files = fitting(attachments or [])
    for e in emails:
        try:
            mailer.send(e.to, *_review_email(partner, e, account_form.summary(rows)), files)
        except EmailError as err:
            log.error("Couldn't email reviewer %s about registration %s: %s", e.to, partner.get("Id"), err)


def _review_email(p: Record, e: ReviewEmail, rows: list[tuple[str, str]]) -> tuple[str, str, str]:
    days = get_settings().review_link_days
    name = p.get("Name") or "A new broker"
    subject = " ".join(f"New broker registration: {name}".split())
    decides = bool(e.approve_url)
    intro = f"{name} has registered as a Channel Partner and is waiting for approval. " + (
        "An HOD or an admin can approve: the first decision counts, and approving creates their account in Salesforce." if decides
        else "This is for your information: an HOD or an admin decides.")
    if p.get(APPLICATION) and not p.get(NUMBER):
        intro += " " + RERA_NOTE
    document_text = "\n\nDocuments\n" + ("\n".join(f"{k}: {url}" if url else k for k, url in e.documents) or "None uploaded")
    named = (f'<a href="{escape(url)}">{escape(k)}</a>' if url else escape(k) for k, url in e.documents)
    links = "".join(f'<li style="margin:4px 0">{x}</li>' for x in named)
    document_html = f"<p><strong>Documents</strong></p><ul>{links}</ul>" if links else "<p><strong>Documents:</strong> none uploaded</p>"
    text = (
        f"Hello {e.name},\n\n{intro}\n\n"
        + "\n".join(f"{k}: {v}" for k, v in rows if v)
        + document_text
        + (f"\n\nApprove: {e.approve_url}\nDeny: {e.deny_url}\n\nThese links work once and expire in {days} days.\n" if decides else "\n")
    )
    cells = "".join(
        f'<tr><td style="padding:6px 12px 6px 0;color:#5B6B7C">{escape(k)}</td><td style="padding:6px 0;font-weight:bold">{escape(str(v))}</td></tr>'
        for k, v in rows
        if v
    )
    button = (
        'display:inline-block;padding:12px 28px;border-radius:8px;color:#fff;font-weight:bold;'
        "text-decoration:none;font-size:15px;margin-right:10px"
    )
    buttons = f"""\
    <p style="margin:24px 0">
      <a href="{escape(e.approve_url)}" style="{button};background:#15803D">Approve</a>
      <a href="{escape(e.deny_url)}" style="{button};background:#B91C1C">Deny</a>
    </p>
    <p style="color:#5B6B7C;font-size:13px">Each button opens a page to confirm your decision. The links work once and expire in {days} days.</p>""" if decides else ""
    html = f"""\
<div style="font-family:Arial,Helvetica,sans-serif;max-width:560px;margin:0 auto;color:#14293B">
  <div style="background:#1C4F78;border-bottom:3px solid #F7941D;padding:18px 24px;color:#fff;font-size:18px;font-weight:bold">
    AmbujaNeotia Partner360
  </div>
  <div style="padding:24px">
    <p>Hello {escape(e.name)},</p>
    <p>{escape(intro)}</p>
    <table style="border-collapse:collapse;margin:16px 0">{cells}</table>
    {document_html}
    {buttons}
  </div>
</div>"""
    return subject, text, html
