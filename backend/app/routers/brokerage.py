"""Brokerage on bookings (app/brokerage.py): what brokers see, and what admins and sales managers manage."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

from app import brokerage, sales_managers, withdrawals
from app.deps import Admin, Broker, Db, Reviewer, Salesforce
from app.lead_refresh import refresh_partner
from app.broker_documents import MAX_MB
from app.models import ADMIN, Booking, LeadRecord, PartnerRecord, Withdrawal
from app.notify import PushSender, get_push, send_brokerage_released, send_withdrawal_update

router = APIRouter(tags=["Brokerage"])


# ---------- Broker app ----------


@router.get("/brokerage")
def my_brokerage(ctx: Broker, db: Db, sf: Salesforce):
    """The broker's bookings with their brokerage, and the totals: withdrawable now and on hold."""
    refresh_partner(db, sf, ctx.account_id)
    if brokerage.backfill(db, ctx.account_id):
        db.commit()
    rows = brokerage.bookings(db, partner_id=ctx.account_id)
    per_booking = withdrawals.balances(db, ctx.account_id)
    for r in rows:
        r.pop("partnerName", None)
        # Each booking is withdrawn on its own: what it has left, requested and paid.
        r["balance"] = withdrawals.balance_json(per_booking[r["leadId"]])
    return {
        "summary": brokerage.summary(rows),
        "records": rows,
        "balance": withdrawals.balance_json(withdrawals.total(per_booking)),
        "withdrawals": [withdrawals.as_json(w, lead) for w, lead in withdrawals.for_partner(db, ctx.account_id)],
    }


@router.post("/brokerage/{lead_id}/withdrawals", status_code=201)
async def request_withdrawal(
    lead_id: str,
    ctx: Broker,
    db: Db,
    amount: Annotated[str, Form(max_length=20, description="Rupees, up to two decimals")],
    note: Annotated[str, Form(max_length=1000)] = "",
    filename: Annotated[str, Form(max_length=300)] = "",
    file: UploadFile | None = File(default=None, description="The bill: PDF, JPG or PNG, up to 5 MB"),
):
    """Asks to be paid brokerage on one booking, up to what it has left to withdraw. An admin acknowledges it and
    closes it once paid."""
    booking = db.get(Booking, lead_id)
    if not booking or booking.partner_id != ctx.account_id:
        raise HTTPException(404, "Booking not found")
    data = await file.read(MAX_MB * 1024 * 1024 + 1) if file else None
    partner = db.get(PartnerRecord, ctx.account_id)
    try:
        w = withdrawals.request(db, booking, partner.name if partner else None, amount, note,
                                filename or (file.filename if file else None), data)
    except withdrawals.WithdrawalError as e:
        raise HTTPException(422, str(e)) from None
    db.commit()
    return {**withdrawals.as_json(w, db.get(LeadRecord, lead_id)),
            "balance": withdrawals.balance_json(withdrawals.booking_balance(db, booking))}


def _own(db, ctx, withdrawal_id: int) -> Withdrawal:
    w = db.get(Withdrawal, withdrawal_id)
    if not w or w.partner_id != ctx.account_id:
        raise HTTPException(404, "Withdrawal request not found")
    return w


@router.post("/brokerage/withdrawals/{withdrawal_id}/cancel")
def cancel_withdrawal(withdrawal_id: int, ctx: Broker, db: Db):
    """Until an admin acknowledges it."""
    w = _own(db, ctx, withdrawal_id)
    try:
        withdrawals.cancel(db, w)
    except withdrawals.WithdrawalError as e:
        raise HTTPException(409, str(e)) from None
    db.commit()
    return {**withdrawals.as_json(w, db.get(LeadRecord, w.lead_id)),
            "balance": withdrawals.balance_json(withdrawals.booking_balance(db, db.get(Booking, w.lead_id)))}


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


# ---------- Withdrawals (admins) ----------


WithdrawalFilter = Literal["open", "requested", "acknowledged", "paid", "cancelled", "all"]


@router.get("/admin/withdrawals")
def list_withdrawals(ctx: Admin, db: Db, status: Annotated[WithdrawalFilter, Query()] = "open"):
    """Brokers' requests to be paid. 'open' (the default): waiting or acknowledged, oldest first."""
    rows = withdrawals.listing(db, status)
    # The booking's own figures, to check the request against.
    left = {lid: withdrawals.booking_balance(db, db.get(Booking, lid)) for lid in {w.lead_id for w, _ in rows}}
    return {
        "waiting": withdrawals.count_waiting(db),
        "records": [{**withdrawals.as_json(w, lead, admin=True), "booking": withdrawals.balance_json(left[w.lead_id])} for w, lead in rows],
    }


def _withdrawal(db, withdrawal_id: int) -> Withdrawal:
    w = db.get(Withdrawal, withdrawal_id)
    if not w:
        raise HTTPException(404, "Withdrawal request not found")
    return w


def _tell_broker(db, push: PushSender, w: Withdrawal) -> bool:
    partner = db.get(PartnerRecord, w.partner_id)
    if not partner or not partner.push_token:
        return False
    lead = db.get(LeadRecord, w.lead_id)
    customer = " ".join(x for x in (lead.first_name, lead.last_name) if x) if lead else None
    return send_withdrawal_update(push, partner.push_token, w.id, w.lead_id, customer or None, w.amount / 100, w.status, w.reference)


@router.post("/admin/withdrawals/{withdrawal_id}/acknowledge")
def acknowledge_withdrawal(withdrawal_id: int, ctx: Admin, db: Db, push: Annotated[PushSender, Depends(get_push)]):
    """The request has been seen and the transfer is on its way. The broker can no longer cancel it."""
    w = _withdrawal(db, withdrawal_id)
    try:
        withdrawals.acknowledge(db, w, by=ctx.admin.name, admin_id=ctx.admin.id)
    except withdrawals.WithdrawalError as e:
        raise HTTPException(409, str(e)) from None
    db.commit()
    return {**withdrawals.as_json(w, db.get(LeadRecord, w.lead_id), admin=True), "pushSent": _tell_broker(db, push, w)}


class CloseIn(BaseModel):
    reference: str | None = None  # the transfer's UTR or reference number


@router.post("/admin/withdrawals/{withdrawal_id}/close")
def close_withdrawal(withdrawal_id: int, body: CloseIn, ctx: Admin, db: Db, push: Annotated[PushSender, Depends(get_push)]):
    """The money has been transferred: closes the request as paid."""
    w = _withdrawal(db, withdrawal_id)
    try:
        withdrawals.close(db, w, by=ctx.admin.name, admin_id=ctx.admin.id, reference=body.reference)
    except withdrawals.WithdrawalError as e:
        raise HTTPException(409, str(e)) from None
    db.commit()
    return {**withdrawals.as_json(w, db.get(LeadRecord, w.lead_id), admin=True), "pushSent": _tell_broker(db, push, w)}


@router.get("/admin/withdrawals/{withdrawal_id}/bill")
def open_bill(withdrawal_id: int, ctx: Admin, db: Db):
    w = _withdrawal(db, withdrawal_id)
    if not w.filename:
        raise HTTPException(404, "No bill was attached to this request.")
    return withdrawals.bill_response(w)
