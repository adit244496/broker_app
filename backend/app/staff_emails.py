"""
Emails to a project's staff: every admin, and the project's HODs and sales managers.

- A lead is booked: for information, once per booking. Only admins and HODs see the brokerage.
- A broker claims brokerage (a withdrawal request): with the bills attached. Admins and HODs get Approve/Reject buttons,
  which open a page to confirm (routers/withdrawal_review.py); sales managers get a copy to read.

(New registrations: app/reviews.py; leads waiting for approval: app/lead_approvals.py.)
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from html import escape

from fastapi import BackgroundTasks
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import brokerage, sales_managers
from app.config import get_settings
from app.db import as_utc, utcnow
from app.lead_approvals import IST, _shell, _table
from app.models import ADMIN, HEAD, AdminUser, Booking, LeadRecord, PartnerRecord, Withdrawal, WithdrawalReviewLink
from app.notify import Attachment, EmailError, EmailSender
from app.security import new_token
from app.withdrawals import bills, booking_balance, customer_name

log = logging.getLogger("broker_app.staff_emails")

BUTTON = ("display:inline-block;padding:12px 28px;border-radius:8px;color:#fff;font-weight:bold;"
          "text-decoration:none;font-size:15px;margin:0 10px 8px 0")


@dataclass
class StaffEmail:
    to: str
    subject: str
    text: str
    html: str
    attachments: Sequence[Attachment] = ()


def send_all(mailer: EmailSender, emails: list[StaffEmail]) -> None:
    """Background task: a mail problem only gets logged."""
    for e in emails:
        try:
            mailer.send(e.to, e.subject, e.text, e.html, e.attachments)
        except EmailError as err:
            log.error("Couldn't email %s (%s): %s", e.to, e.subject, err)


def decides_brokerage(user: AdminUser) -> bool:
    return user.role in (ADMIN, HEAD)


def rupees(paise: int) -> str:
    """15000050 -> "₹1,50,000.50" (Indian grouping; whole rupees without decimals)."""
    whole, part = divmod(paise, 100)
    head, tail = str(whole)[:-3], str(whole)[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"₹{tail}" + (f".{part:02d}" if part else "")


def _day(d) -> str:
    return as_utc(d).astimezone(IST).strftime("%d %b %Y")


def _brokerage(b: Booking) -> str:
    """"₹2,00,000 (2%)", or "" until the booking has an amount and a rate."""
    amount = brokerage.amounts(b)["brokerage"]
    return "" if amount is None else f"{rupees(amount)} ({brokerage.percent(b.brokerage_bp):g}%)"


def _email(user: AdminUser, subject: str, intro: str, rows: list[tuple[str, str]], *, text_end: str = "", html_end: str = "",
           attachments: Sequence[Attachment] = ()) -> StaffEmail:
    return StaffEmail(
        user.email,
        " ".join(subject.split()),  # one line: a customer's name can't break the header
        f"Hello {user.name},\n\n{intro}\n\n" + "\n".join(f"{k}: {v}" for k, v in rows if v) + f"\n{text_end}",
        _shell(f"<p>Hello {escape(user.name)},</p><p>{escape(intro)}</p>{_table(rows)}{html_end}"),
        attachments,
    )


# ---------- Booked ----------


def announce_bookings(db: Session, tasks: BackgroundTasks, mailer: EmailSender) -> None:
    """Emails the staff about new bookings (brokerage.observe), each once. Call after the bookings are committed. Commits."""
    emails: list[StaffEmail] = []
    for b in db.scalars(select(Booking).where(Booking.booked_email_due.is_(True))).all():
        # Another request may be sending it: only the one that clears the flag does.
        claimed = db.execute(update(Booking).where(Booking.lead_id == b.lead_id, Booking.booked_email_due.is_(True)).values(booked_email_due=False))
        db.commit()
        if claimed.rowcount and not b.cancelled_at:
            emails += booked_emails(db, b)
    if emails:
        tasks.add_task(send_all, mailer, emails)


def booked_emails(db: Session, b: Booking) -> list[StaffEmail]:
    lead = db.get(LeadRecord, b.lead_id)
    partner = db.get(PartnerRecord, b.partner_id)
    customer = customer_name(lead) or "A customer"
    project = (lead.project_name if lead else None) or "a project"
    broker = (partner.name if partner else None) or (lead.partner_name if lead else None) or b.partner_id
    rows = [
        ("Customer", customer),
        ("Project", project),
        ("Channel Partner", broker),
        ("Booked on", _day(b.booked_at)),
        ("Booking amount", rupees(b.booking_amount * 100) if b.booking_amount is not None else "Not received from Salesforce yet"),
    ]
    earned = [("Brokerage", _brokerage(b) or ("Not set for this project yet" if b.brokerage_bp is None else "Waiting for the booking amount"))]
    return [booked_email(u, customer, project, broker, rows + (earned if decides_brokerage(u) else []))
            for u in sales_managers.project_staff(db, b.project_id)]


def booked_email(user: AdminUser, customer: str, project: str, broker: str, rows: list[tuple[str, str]]) -> StaffEmail:
    intro = f"{customer}, a lead from {broker}, has been booked in {project}. Nothing for you to do."
    return _email(user, f"Booked: {customer} ({project})", intro, rows)


# ---------- Brokerage claims ----------


# Mail services refuse messages over about 25 MB, and encoding adds a third.
MAX_ATTACHED_MB = 15


def claim_rows(db: Session, w: Withdrawal, b: Booking) -> list[tuple[str, str]]:
    """The request, for the email and the page behind its buttons."""
    lead = db.get(LeadRecord, w.lead_id)
    return [
        ("Channel Partner", w.partner_name or (lead.partner_name if lead else None) or w.partner_id),
        ("Amount claimed", rupees(w.amount)),
        ("Customer", customer_name(lead) or ""),
        ("Project", (lead.project_name if lead else None) or ""),
        ("Booking amount", rupees(b.booking_amount * 100) if b.booking_amount is not None else ""),
        ("Brokerage", _brokerage(b)),
        ("Already paid on this booking", rupees(booking_balance(db, b)["paid"])),
        ("Note", w.note or ""),
        ("Bills", ", ".join(x.filename for x in bills(w)) or "Not attached"),
        ("Requested on", _day(w.created_at)),
        ("Request no.", str(w.id)),
    ]


def claim_emails(db: Session, w: Withdrawal, b: Booking) -> list[StaffEmail]:
    """One per admin and HOD, with their own links, and a copy per sales manager. Caller commits, then sends them."""
    settings = get_settings()
    rows = claim_rows(db, w, b)
    partner = rows[0][1]
    files, size, attached = [], 0, bills(w)
    for x in attached:
        if size + len(x.data or b"") > MAX_ATTACHED_MB * 1024 * 1024:
            break
        size += len(x.data or b"")
        files.append(Attachment(x.filename, x.content_type, x.data))
    if len(files) < len(attached):
        rows.append(("Attached here", f"{len(files)} of {len(attached)} bills, as the rest are too large for one email. Open them in the Partner Admin portal, under Withdrawals."))
    emails = []
    for u in sales_managers.project_staff(db, b.project_id):
        token = None
        if decides_brokerage(u):
            token, token_hash = new_token()
            db.add(WithdrawalReviewLink(token_hash=token_hash, withdrawal_id=w.id, admin_id=u.id,
                                        expires_at=utcnow() + timedelta(days=settings.review_link_days)))
        emails.append(claim_email(u, partner, w.amount, rows, files, token))
    return emails


def claim_email(user: AdminUser, partner: str, paise: int, rows: list[tuple[str, str]], files: list[Attachment], token: str | None) -> StaffEmail:
    """`token`: for the buttons; None = a copy for someone who can't decide."""
    settings = get_settings()
    subject = f"Brokerage claim: {rupees(paise)} from {partner}"
    asked = f"{partner} has asked to be paid {rupees(paise)} brokerage on a booking. "
    if not token:
        return _email(user, subject, asked + "This is for your information: an admin or the project's HOD decides.", rows, attachments=files)
    approve, reject = (f"{settings.public_base_url}/withdrawal-review?token={token}&action={x}" for x in ("approve", "reject"))
    note = f"Each button opens a page to confirm your decision. The links expire in {settings.review_link_days} days. The first decision counts."
    return _email(
        user, subject, asked + "An admin or the project's HOD can approve or reject it. After approving, transfer the money and mark it "
        "paid in the Partner Admin portal.", rows, attachments=files,
        text_end=f"\nApprove: {approve}\nReject: {reject}\n\n{note}\n",
        html_end=f'<p style="margin:24px 0"><a href="{escape(approve)}" style="{BUTTON};background:#15803D">Approve</a>'
                 f'<a href="{escape(reject)}" style="{BUTTON};background:#B91C1C">Reject</a></p>'
                 f'<p style="color:#5B6B7C;font-size:13px">{escape(note)}</p>',
    )
