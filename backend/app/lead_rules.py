"""
Rules on which customers brokers may submit, set by admins in the portal (Settings -> Lead rules).

A customer who has booked (any time) can never be submitted again. From the Opportunity's Site Visit stage on,
nobody can submit them until `block_after_visit_days` days after the visit (0 = a visit doesn't block). Until an admin saves a value, it comes from
LEAD_BLOCK_AFTER_VISIT_DAYS in .env (30 by default).
"""

import json

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSetting

KEY = "lead_rules"
MAX_DAYS = 365


def block_after_visit_days(db: Session) -> int:
    row = db.get(AppSetting, KEY)
    if row:
        days = json.loads(row.value).get("blockAfterVisitDays")
        if isinstance(days, int) and 0 <= days <= MAX_DAYS:
            return days
    return get_settings().lead_block_after_visit_days


def save(db: Session, block_after_visit_days: int, admin_id: int) -> AppSetting:
    """Caller commits."""
    row = db.get(AppSetting, KEY) or AppSetting(key=KEY)
    row.value = json.dumps({"blockAfterVisitDays": block_after_visit_days})
    row.updated_by = admin_id
    db.add(row)
    return row
