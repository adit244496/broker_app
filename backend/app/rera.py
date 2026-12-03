"""
Brokers who registered with a RERA application number because their RERA registration isn't approved yet. They can be
approved and log in, but can't submit leads until a sales manager or admin records the approved RERA number.

Only registrations made in the app have an application number, so accounts that came from Salesforce are never held.
"""

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import registrations
from app.models import AdminUser, AuditLog, PartnerRecord, Registration
from app.notify import PushSender
from app.salesforce.base import APPROVED, SalesforceGateway

NUMBER = "RERA_NO__c"
APPLICATION = "RERA_Application_No__c"


def application_waiting(reg: Registration | None) -> str | None:
    """The application number, while there's no RERA number."""
    fields = json.loads(reg.fields) if reg else {}
    return fields.get(APPLICATION) if not fields.get(NUMBER) else None


def registration_for(db: Session, account_id: str) -> Registration | None:
    """The app registration behind an id: the registration itself, or the Salesforce account made from it."""
    if registrations.is_registration_id(account_id):
        return registrations.get(db, account_id)
    return db.scalar(select(Registration).where(Registration.sf_account_id == account_id).order_by(Registration.created_at.desc()))


def blocking(db: Session, sf: SalesforceGateway, account_id: str) -> str | None:
    """The RERA application number this broker is waiting on, or None when they may submit leads."""
    waiting = application_waiting(registration_for(db, account_id))
    if waiting and (sf.get_partner(account_id) or {}).get(NUMBER):
        return None  # entered in Salesforce meanwhile
    return waiting


def waiting_list(db: Session) -> list[Registration]:
    """Approved brokers still without a RERA number, oldest first."""
    rows = db.scalars(select(Registration).where(Registration.status == APPROVED).order_by(Registration.created_at))
    return [r for r in rows if application_waiting(r)]


def record_number(db: Session, push: PushSender, reg: Registration, number: str, actor: AdminUser) -> None:
    """Their RERA registration is approved: from now on they can submit leads. Caller commits."""
    fields = json.loads(reg.fields)
    reg.fields = json.dumps({**fields, NUMBER: number})
    account_id = reg.sf_account_id or reg.id
    db.add(AuditLog(admin_id=actor.id, action="rera_approve", sf_account_id=account_id,
                    detail=f"RERA number {number} recorded for application {fields.get(APPLICATION)}"))
    partner = db.get(PartnerRecord, reg.sf_account_id) if reg.sf_account_id else None
    if partner and partner.push_token:
        push.send(partner.push_token, "RERA approved", "Your RERA registration is confirmed. You can now submit leads.", {"type": "rera_approved"})
