"""Copies lead statuses, stages and visit dates from Salesforce into our leads, when someone is about to look at them."""

import logging
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import lead_store
from app.models import LeadRecord
from app.salesforce.base import SalesforceError, SalesforceGateway

log = logging.getLogger("broker_app.lead_refresh")

# How often one broker's leads are re-read from Salesforce (the app asks for leads on every screen).
LEAD_REFRESH_SECONDS = 15
_refreshed: dict[str, float] = {}


def refresh_partner(db: Session, sf: SalesforceGateway, partner_id: str) -> None:
    """One broker's leads. Failures only get logged. Commits."""
    fetch = getattr(sf, "broker_lead_statuses", None)
    now = time.monotonic()
    if not fetch or now - _refreshed.get(partner_id, float("-inf")) < LEAD_REFRESH_SECONDS:
        return
    _refreshed[partner_id] = now
    try:
        leads = fetch(partner_id)
    except SalesforceError as e:
        log.warning("Lead statuses not refreshed for %s: %s", partner_id, e)
        return
    if leads and lead_store.apply_salesforce_statuses(db, leads):
        db.commit()


def refresh_customers(db: Session, sf: SalesforceGateway, mobiles: set[str]) -> None:
    """The leads of every broker who has one of these customers, so reviewers compare current site visits. Commits."""
    if mobiles:
        for partner_id in db.scalars(select(LeadRecord.partner_id).where(LeadRecord.mobile.in_(mobiles)).distinct()).all():
            refresh_partner(db, sf, partner_id)
