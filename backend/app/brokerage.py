"""
Brokerage on bookings. When Salesforce reports a broker's Opportunity as booked (webhook or the opportunities GET), we
record the booking with the unit's total price (`bookingAmount`). The broker earns the project's brokerage % of it.
Part of that (the project's withdrawable %, 90 by default) can be withdrawn at once; the rest is on hold until an admin
or one of the project's sales managers releases it. Brokers ask to be paid what's withdrawable (app/withdrawals.py);
the transfer itself happens outside the app.

Rates are copied onto each booking when it's recorded (or, for a project without a brokerage % yet, when an admin first
sets one), so a later change only affects new bookings. If Salesforce moves the Opportunity to Booking Cancelled,
nothing more is withdrawable; anything already paid has to be recovered outside the app.
"""

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import as_utc, utcnow
from app.metrics import OPPORTUNITY_BOOKED
from app.models import AuditLog, Booking, LeadRecord, ProjectBrokerage

DEFAULT_RELEASE_BP = 9000  # 90% withdrawable once booked, 10% on hold
CANCELLED_STAGE = "booking cancelled"
_BOOKED = {s.lower() for s in OPPORTUNITY_BOOKED}

# What a booking shows.
AWAITING_AMOUNT = "awaiting_amount"  # booked, but Salesforce hasn't sent the amount
AWAITING_RATE = "awaiting_rate"  # the project has no brokerage % yet
ON_HOLD = "on_hold"  # part of it waits for an admin or sales manager
RELEASED = "released"  # all of it can be withdrawn
CANCELLED = "cancelled"


# ---------- Percentages ----------


def to_bp(percent: float | int | str | Decimal) -> int:
    """2.5 -> 250. Up to two decimals, 0 to 100. Raises ValueError."""
    try:
        d = Decimal(str(percent))
    except InvalidOperation:
        raise ValueError("Enter a percentage.") from None
    if not d.is_finite() or d < 0 or d > 100:
        raise ValueError("Enter a percentage from 0 to 100.")
    if d != d.quantize(Decimal("0.01")):
        raise ValueError("Use at most two decimals.")
    return int(d * 100)


def percent(bp: int | None) -> float | None:
    return None if bp is None else bp / 100


# ---------- Project terms ----------


def terms(db: Session, project_id: str) -> ProjectBrokerage | None:
    return db.get(ProjectBrokerage, project_id)


def all_terms(db: Session) -> dict[str, ProjectBrokerage]:
    return {t.sf_project_id: t for t in db.scalars(select(ProjectBrokerage))}


def terms_json(t: ProjectBrokerage | None) -> dict:
    release = t.release_bp if t else DEFAULT_RELEASE_BP
    return {
        "brokeragePercent": percent(t.brokerage_bp) if t else None,
        "withdrawablePercent": percent(release),
        "holdPercent": percent(10000 - release),
        "updatedBy": t.updated_by if t else None,
        "updatedAt": as_utc(t.updated_at).isoformat() if t and t.updated_at else None,
    }


def set_terms(
    db: Session, project_id: str, *, by: str, admin_id: int, brokerage_bp: int | None = None, release_bp: int | None = None,
) -> ProjectBrokerage:
    """Changes what's given (None = unchanged). Bookings in the project that had no rate yet take this one. Caller commits."""
    t = terms(db, project_id) or ProjectBrokerage(sf_project_id=project_id, release_bp=DEFAULT_RELEASE_BP)
    before = terms_json(t if t.updated_at else None)
    if brokerage_bp is not None:
        t.brokerage_bp = brokerage_bp
    if release_bp is not None:
        t.release_bp = release_bp
    t.updated_by, t.updated_at = by, utcnow()
    db.add(t)
    if t.brokerage_bp is not None:
        for b in db.scalars(select(Booking).where(Booking.project_id == project_id, Booking.brokerage_bp.is_(None))):
            b.brokerage_bp, b.release_bp = t.brokerage_bp, t.release_bp
    after = terms_json(t)
    db.add(AuditLog(admin_id=admin_id, action="brokerage_terms", detail=(
        f"Project {project_id}: brokerage {before['brokeragePercent']}% -> {after['brokeragePercent']}%, "
        f"withdrawable {before['withdrawablePercent']}% -> {after['withdrawablePercent']}%"
    )))
    return t


# ---------- Bookings ----------


def booking_amount(value) -> int | None:
    """Salesforce's bookingAmount (whole rupees): a positive number, else None."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        d = Decimal(str(value).strip().replace(",", ""))
    except InvalidOperation:
        return None
    if not d.is_finite() or d <= 0:
        return None
    return int(d.to_integral_value(ROUND_HALF_UP))


def observe(db: Session, lead: LeadRecord, amount=None, when: datetime | None = None) -> Booking | None:
    """
    After a lead's Opportunity stage is updated: records the booking the first time the stage is a booked one, takes
    the amount if it wasn't known yet, and marks the booking cancelled (or no longer cancelled) as the stage moves.
    Returns the booking, if there is one. Caller commits.
    """
    stage = (lead.opportunity_stage or "").strip().lower()
    amount = booking_amount(amount)
    b = db.get(Booking, lead.id)
    if not b:
        if stage not in _BOOKED:
            return None
        t = terms(db, lead.project_id)
        rated = t is not None and t.brokerage_bp is not None
        b = Booking(
            lead_id=lead.id, opportunity_id=lead.opportunity_id, partner_id=lead.partner_id, project_id=lead.project_id,
            booked_at=when or utcnow(), booking_amount=amount,
            brokerage_bp=t.brokerage_bp if rated else None, release_bp=t.release_bp if rated else None,
        )
        db.add(b)
        return b
    if b.booking_amount is None and amount is not None:
        b.booking_amount = amount  # fixed from then on, as Salesforce's business rule says
    if stage == CANCELLED_STAGE and not b.cancelled_at:
        b.cancelled_at = when or utcnow()
    elif stage in _BOOKED and b.cancelled_at:
        b.cancelled_at = None  # booked again
    b.opportunity_id = b.opportunity_id or lead.opportunity_id
    return b


def release_hold(db: Session, b: Booking, *, by: str, admin_id: int) -> None:
    """Raises ValueError when there's nothing to release. Caller commits."""
    a = amounts(b)
    if b.cancelled_at:
        raise ValueError("This booking was cancelled.")
    if a["status"] in (AWAITING_AMOUNT, AWAITING_RATE):
        raise ValueError("The brokerage isn't known yet: " + (
            "Salesforce hasn't sent the booking amount." if a["status"] == AWAITING_AMOUNT else "set the project's brokerage % first."))
    if b.hold_released_at or not a["hold"]:
        raise ValueError("Nothing is on hold for this booking.")
    b.hold_released_at, b.hold_released_by = utcnow(), by
    db.add(AuditLog(admin_id=admin_id, action="brokerage_release", sf_account_id=b.partner_id,
                    detail=f"Lead {b.lead_id}: released ₹{a['hold'] / 100:,.2f} on hold"))


def amounts(b: Booking) -> dict:
    """In paise: brokerage, withdrawable now, on hold; and what the booking shows."""
    if b.booking_amount is None or b.brokerage_bp is None:
        status = AWAITING_AMOUNT if b.booking_amount is None else AWAITING_RATE
        return {"status": CANCELLED if b.cancelled_at else status, "brokerage": None, "withdrawable": 0, "hold": 0}
    brokerage = (b.booking_amount * b.brokerage_bp + 50) // 100  # rupees x bp / 10000, in paise
    first = (brokerage * (b.release_bp or 0) + 5000) // 10000
    hold = brokerage - first
    if b.cancelled_at:
        return {"status": CANCELLED, "brokerage": brokerage, "withdrawable": 0, "hold": 0}
    if b.hold_released_at or not hold:
        return {"status": RELEASED, "brokerage": brokerage, "withdrawable": brokerage, "hold": 0}
    return {"status": ON_HOLD, "brokerage": brokerage, "withdrawable": first, "hold": hold}


def _rupees(paise: int | None) -> float | None:
    return None if paise is None else paise / 100


def booking_json(b: Booking, lead: LeadRecord | None) -> dict:
    a = amounts(b)
    return {
        "leadId": b.lead_id,
        "opportunityId": b.opportunity_id,
        "customer": " ".join(x for x in ((lead.first_name, lead.last_name) if lead else ()) if x) or None,
        "projectId": b.project_id,
        "projectName": lead.project_name if lead else None,
        "partnerId": b.partner_id,
        "partnerName": lead.partner_name if lead else None,
        "bookedAt": as_utc(b.booked_at).isoformat(),
        "bookingAmount": b.booking_amount,
        "brokeragePercent": percent(b.brokerage_bp),
        "withdrawablePercent": percent(b.release_bp),
        "status": a["status"],
        "brokerage": _rupees(a["brokerage"]),
        "withdrawable": _rupees(a["withdrawable"]),
        "onHold": _rupees(a["hold"]),
        "holdReleasedAt": as_utc(b.hold_released_at).isoformat() if b.hold_released_at else None,
        "holdReleasedBy": b.hold_released_by,
        "cancelledAt": as_utc(b.cancelled_at).isoformat() if b.cancelled_at else None,
    }


def bookings(db: Session, *, partner_id: str | None = None, projects: set[str] | None = None) -> list[dict]:
    """Newest first. `projects`: limit to these (a sales manager's); None = all."""
    q = select(Booking, LeadRecord).join(LeadRecord, LeadRecord.id == Booking.lead_id).order_by(Booking.booked_at.desc())
    if partner_id:
        q = q.where(Booking.partner_id == partner_id)
    if projects is not None:
        q = q.where(Booking.project_id.in_(projects or {""}))
    return [booking_json(b, lead) for b, lead in db.execute(q)]


def for_lead(db: Session, lead_id: str) -> dict | None:
    b = db.get(Booking, lead_id)
    return booking_json(b, db.get(LeadRecord, lead_id)) if b else None


def summary(rows: list[dict]) -> dict:
    """Totals over bookings (as booking_json gives them). Cancelled ones and those not worked out yet aren't counted."""
    live = [r for r in rows if r["status"] in (ON_HOLD, RELEASED)]
    return {
        "bookings": len(rows),
        "totalBrokerage": round(sum(r["brokerage"] for r in live), 2),
        "withdrawable": round(sum(r["withdrawable"] for r in live), 2),
        "onHold": round(sum(r["onHold"] for r in live), 2),
        "pending": sum(1 for r in rows if r["status"] in (AWAITING_AMOUNT, AWAITING_RATE)),
        "cancelled": sum(1 for r in rows if r["status"] == CANCELLED),
    }


def backfill(db: Session, partner_id: str | None = None) -> int:
    """Bookings for leads already at a booked stage before brokerage existed (or whose webhook was missed). Their
    amount comes with the next refresh of the broker's leads. Returns how many were added. Caller commits."""
    q = select(LeadRecord).outerjoin(Booking, Booking.lead_id == LeadRecord.id).where(Booking.lead_id.is_(None))
    if partner_id:
        q = q.where(LeadRecord.partner_id == partner_id)
    added = 0
    for lead in db.scalars(q):
        if (lead.opportunity_stage or "").strip().lower() in _BOOKED and observe(db, lead, when=lead.last_changed_at):
            added += 1
    return added
