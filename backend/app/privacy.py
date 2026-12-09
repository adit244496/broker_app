"""
Customer mobile numbers are never shown in full to admins or sales managers (portal, review page, emails): only the
first two and last two digits, e.g. 98XXXXXX45. Brokers still see their own customers' numbers in the app.
Searching and duplicate checks use the full number on the server.
"""

import hashlib
import hmac
import re

from sqlalchemy.orm import Session

from app import lead_form
from app.config import get_settings
from app.salesforce.base import Record

# Lead fields that may hold a customer's phone number, besides any "phone" field on the admin's lead form.
PHONE_FIELDS = {"MobilePhone", "Phone", "Mobile__c"}


def mask_mobile(value: str | None) -> str | None:
    """9830012345 -> 98XXXXXX45; +91 98300 12345 -> 98XXXXXX45. Short or empty values are hidden entirely."""
    if not value:
        return value
    digits = re.sub(r"\D", "", str(value))
    if len(digits) > 10 and digits.startswith("91"):
        digits = digits[-10:]
    if len(digits) < 6:
        return "X" * len(digits) if digits else value
    return digits[:2] + "X" * (len(digits) - 4) + digits[-2:]


def customer_key(mobile: str | None) -> str | None:
    """The same for every lead of one customer, without revealing the number: groups duplicates in the portal."""
    digits = re.sub(r"\D", "", str(mobile or ""))[-10:]
    if not digits:
        return None
    return hmac.new(get_settings().secret_key.encode(), digits.encode(), hashlib.sha256).hexdigest()[:16]


def phone_fields(db: Session) -> set[str]:
    return PHONE_FIELDS | {f.sfField for f in lead_form.load(db) if f.type == "phone"}


def masked_lead(record: Record, fields: set[str]) -> Record:
    """A copy of a lead for reviewers, its phone numbers masked, plus Customer_Key."""
    out = {**record, "Customer_Key": customer_key(record.get("MobilePhone"))}
    for f in fields:
        if out.get(f):
            out[f] = mask_mobile(out[f])
    return out
