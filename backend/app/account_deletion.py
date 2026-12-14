"""
A broker deletes their account from the app (Profile -> Delete account), as Google Play requires of apps that create
accounts. Straight away: every session ends, their password and notification token are removed, and the app won't
let them log in to that account again. The admins are emailed to deactivate the Channel Partner in Salesforce and
erase what the company isn't required to keep (Salesforce, not this app, holds the account and its leads).
"""

import logging

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import utcnow
from app.models import ADMIN, AdminUser, AuditLog, AuthSession, BrokerCredential, PartnerRecord, Registration
from app.notify import EmailError, EmailSender

log = logging.getLogger("broker_app.account_deletion")

def deleted_message() -> str:
    return f"This account was deleted at your request, so it can't be used in the app. Contact {get_settings().company_name} to use it again."


def is_deleted(db: Session, account_id: str) -> bool:
    record = db.get(PartnerRecord, account_id)
    return bool(record and record.deletion_requested_at)


def delete_account(db: Session, account_id: str) -> PartnerRecord | None:
    """Ends the broker's use of the app now. Caller commits, then emails the admins (notify_admins)."""
    now = utcnow()
    db.execute(
        update(AuthSession)
        .where(AuthSession.kind == "broker", AuthSession.sf_account_id == account_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.execute(delete(BrokerCredential).where(BrokerCredential.sf_account_id == account_id))
    db.execute(update(Registration).where(Registration.sf_account_id == account_id).values(push_token=None))
    record = db.get(PartnerRecord, account_id)
    if record:
        record.push_token = None
        record.deletion_requested_at = record.deletion_requested_at or now
    name = record.name if record else account_id
    db.add(AuditLog(action="broker_account_deleted", sf_account_id=account_id, detail=f"{name} ({account_id}) deleted their account in the app"))
    return record


def admin_emails(db: Session) -> list[tuple[str, str]]:
    return [(a.name, a.email) for a in db.scalars(select(AdminUser).where(AdminUser.role == ADMIN, AdminUser.is_active.is_(True)))]


def notify_admins(mailer: EmailSender, admins: list[tuple[str, str]], *, account_id: str, name: str, email: str | None) -> None:
    """Runs after the response: a mail failure doesn't undo the deletion."""
    subject = f"Account deletion request: {name}"
    text = (
        f"{name} (Salesforce account {account_id}{f', {email}' if email else ''}) deleted their account in the {get_settings().app_name} app.\n\n"
        "Done already: they were logged out everywhere, their app password and notification token were removed, and the app "
        "won't let them log in to this account again.\n\n"
        "To do: deactivate the Channel Partner account in Salesforce, and erase their personal data and documents that the "
        "company isn't required to keep (for example for tax or legal records). Google Play expects this to be done promptly.\n"
    )
    html = "".join(f"<p>{line}</p>" for line in text.strip().split("\n\n"))
    for admin_name, address in admins:
        try:
            mailer.send(address, subject, f"Hello {admin_name},\n\n{text}", f"<p>Hello {admin_name},</p>{html}")
        except EmailError as e:
            log.error("Account deletion email to %s not sent: %s", address, e)
