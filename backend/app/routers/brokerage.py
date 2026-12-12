"""Brokerage on bookings (app/brokerage.py): what brokers see, and what admins and sales managers manage."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app import brokerage, sales_managers
from app.deps import Broker, Db, Reviewer, Salesforce
from app.lead_refresh import refresh_partner
from app.models import ADMIN, Booking, LeadRecord, PartnerRecord
from app.notify import PushSender, get_push, send_brokerage_released

router = APIRouter(tags=["Brokerage"])


# ---------- Broker app ----------


@router.get("/brokerage")
def my_brokerage(ctx: Broker, db: Db, sf: Salesforce):
    """The broker's bookings with their brokerage, and the totals: withdrawable now and on hold."""
    refresh_partner(db, sf, ctx.account_id)
    if brokerage.backfill(db, ctx.account_id):
        db.commit()
    rows = brokerage.bookings(db, partner_id=ctx.account_id)
    for r in rows:
        r.pop("partnerName", None)
    return {"summary": brokerage.summary(rows), "records": rows}


# ---------- Portal ----------


StatusFilter = Literal["all", "on_hold", "released", "pending", "cancelled"]


@router.get("/admin/brokerage")
def list_bookings(ctx: Reviewer, db: Db, status: Annotated[StatusFilter, Query()] = "all", projectId: str | None = None):
    """Bookings and their brokerage: every project for admins, their own for sales managers."""
    if brokerage.backfill(db):
        db.commit()
    rows = brokerage.bookings(db, projects=sales_managers.project_ids(db, ctx.admin))
    if projectId:
        rows = [r for r in rows if r["projectId"] == projectId]
    totals = brokerage.summary(rows)
    if status == "pending":
        rows = [r for r in rows if r["status"] in (brokerage.AWAITING_AMOUNT, brokerage.AWAITING_RATE)]
    elif status != "all":
        rows = [r for r in rows if r["status"] == status]
    return {"summary": totals, "records": rows}


@router.post("/admin/brokerage/{lead_id}/release")
def release(lead_id: str, ctx: Reviewer, db: Db, push: Annotated[PushSender, Depends(get_push)]):
    """Lets the broker withdraw the part of a booking's brokerage that was on hold."""
    b = db.get(Booking, lead_id)
    if not b or not sales_managers.has_project(db, ctx.admin, b.project_id):
        raise HTTPException(404, "Booking not found, or it isn't in one of your projects.")
    held = brokerage.amounts(b)["hold"]
    try:
        brokerage.release_hold(db, b, by=ctx.admin.name, admin_id=ctx.admin.id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    lead = db.get(LeadRecord, lead_id)
    partner = db.get(PartnerRecord, b.partner_id)
    db.commit()
    pushed = False
    if partner and partner.push_token and lead:
        customer = " ".join(x for x in (lead.first_name, lead.last_name) if x) or "your customer"
        pushed = send_brokerage_released(push, partner.push_token, lead_id, customer, lead.project_name, held / 100)
    return {**brokerage.booking_json(b, lead), "pushSent": pushed}


class TermsIn(BaseModel):
    # Percentages, up to two decimals. Left out = unchanged.
    brokeragePercent: float | None = None
    withdrawablePercent: float | None = None


@router.put("/admin/projects/{project_id}/brokerage")
def set_project_terms(project_id: str, body: TermsIn, ctx: Reviewer, db: Db, sf: Salesforce):
    """Admins set the brokerage %; admins and the project's sales managers set how much of it is withdrawable once
    booked (the rest is on hold). New bookings take them; existing ones keep theirs."""
    if not sales_managers.has_project(db, ctx.admin, project_id) or not sf.get_project(project_id):
        raise HTTPException(404, "Project not found, or it isn't one of yours.")
    if body.brokeragePercent is not None and ctx.admin.role != ADMIN:
        raise HTTPException(403, "Only an admin can change the brokerage percentage.")
    if body.brokeragePercent is None and body.withdrawablePercent is None:
        raise HTTPException(422, "Nothing to change.")
    try:
        brokerage_bp = None if body.brokeragePercent is None else brokerage.to_bp(body.brokeragePercent)
        release_bp = None if body.withdrawablePercent is None else brokerage.to_bp(body.withdrawablePercent)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    t = brokerage.set_terms(db, project_id, by=ctx.admin.name, admin_id=ctx.admin.id, brokerage_bp=brokerage_bp, release_bp=release_bp)
    db.commit()
    return brokerage.terms_json(t)
