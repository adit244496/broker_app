"""Brokerage on bookings (app/brokerage.py): what brokers see, and what admins and HODs manage."""

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

from app import brokerage, org_scope, sales_managers, staff_emails, withdrawals
from app.deps import Broker, Db, Head, Salesforce
from app.email_settings import get_email
from app.lead_refresh import refresh_partner
from app.broker_documents import MAX_MB
from app.models import Booking, LeadRecord, PartnerRecord, Withdrawal
from app.notify import EmailSender, PushSender, get_push

router = APIRouter(tags=["Brokerage"])


# ---------- Broker app ----------


@router.get("/brokerage")
def my_brokerage(ctx: Broker, db: Db, sf: Salesforce, tasks: BackgroundTasks, mailer: Annotated[EmailSender, Depends(get_email)]):
    """The broker's bookings with their brokerage, and the totals: withdrawable, and what opens after the first part is paid."""
    refresh_partner(db, sf, ctx.account_id)
    staff_emails.announce_bookings(db, tasks, mailer)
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
    tasks: BackgroundTasks,
    mailer: Annotated[EmailSender, Depends(get_email)],
    amount: Annotated[str, Form(max_length=20, description="Rupees, up to two decimals")],
    note: Annotated[str, Form(max_length=1000)] = "",
    filename: Annotated[str, Form(max_length=300)] = "",
    filenames: Annotated[list[str] | None, Form(description="The names of `files`, in the same order")] = None,
    files: list[UploadFile] | None = File(default=None, description="Bills: up to 10 PDF, JPG or PNG files, 5 MB each, 30 MB together"),
    file: UploadFile | None = File(default=None, description="One bill, with `filename`: apps from before `files`"),
):
    """Asks to be paid brokerage on one booking, up to what it has left to withdraw. The admins and the project's
    HODs are emailed to approve or reject it, its sales managers to know."""
    booking = db.get(Booking, lead_id)
    if not booking or booking.partner_id != ctx.account_id:
        raise HTTPException(404, "Booking not found")
    uploads = [(filename or file.filename, file)] if file else []
    names = filenames or []
    uploads += [((names[i] if i < len(names) else "") or f.filename, f) for i, f in enumerate(files or [])]
    if len(uploads) > withdrawals.MAX_BILLS:
        raise HTTPException(422, f"Attach up to {withdrawals.MAX_BILLS} files.")
    bills = [(name, await f.read(MAX_MB * 1024 * 1024 + 1)) for name, f in uploads]
    partner = db.get(PartnerRecord, ctx.account_id)
    try:
        w = withdrawals.request(db, booking, partner.name if partner else None, amount, note, bills)
    except withdrawals.WithdrawalError as e:
        raise HTTPException(422, str(e)) from None
    db.flush()
    emails = staff_emails.claim_emails(db, w, booking)
    db.commit()
    tasks.add_task(staff_emails.send_all, mailer, emails)
    return {**withdrawals.as_json(w, db.get(LeadRecord, lead_id)),
            "balance": withdrawals.balance_json(withdrawals.booking_balance(db, booking))}


def _own(db, ctx, withdrawal_id: int) -> Withdrawal:
    w = db.get(Withdrawal, withdrawal_id)
    if not w or w.partner_id != ctx.account_id:
        raise HTTPException(404, "Withdrawal request not found")
    return w


@router.post("/brokerage/withdrawals/{withdrawal_id}/cancel")
def cancel_withdrawal(withdrawal_id: int, ctx: Broker, db: Db):
    """Until it's approved."""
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
def list_bookings(ctx: Head, db: Db, sf: Salesforce, status: Annotated[StatusFilter, Query()] = "all", projectId: str | None = None):
    """Bookings and their brokerage: every project for admins, their own for HODs. Not for sales managers."""
    if brokerage.backfill(db):
        db.commit()
    rows = brokerage.bookings(db, projects=sales_managers.project_ids(db, ctx.admin), partners=org_scope.partner_ids(sf))
    if projectId:
        rows = [r for r in rows if r["projectId"] == projectId]
    totals = brokerage.summary(rows)
    if status == "pending":
        rows = [r for r in rows if r["status"] in (brokerage.AWAITING_AMOUNT, brokerage.AWAITING_RATE)]
    elif status != "all":
        rows = [r for r in rows if r["status"] == status]
    return {"summary": totals, "records": rows}


class TermsIn(BaseModel):
    # Percentages, up to two decimals. Left out = unchanged.
    brokeragePercent: float | None = None
    withdrawablePercent: float | None = None


@router.put("/admin/projects/{project_id}/brokerage")
def set_project_terms(project_id: str, body: TermsIn, ctx: Head, db: Db, sf: Salesforce):
    """Admins and the project's HODs set the brokerage % and how much of it is withdrawable once booked (the rest
    once that's paid). New bookings take them; existing ones keep theirs."""
    if not sales_managers.has_project(db, ctx.admin, project_id) or not sf.get_project(project_id):
        raise HTTPException(404, "Project not found, or it isn't one of yours.")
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


# ---------- Withdrawals (admins, and HODs for their projects) ----------


WithdrawalFilter = Literal["open", "requested", "acknowledged", "paid", "cancelled", "rejected", "all"]


@router.get("/admin/withdrawals")
def list_withdrawals(ctx: Head, db: Db, sf: Salesforce, status: Annotated[WithdrawalFilter, Query()] = "open"):
    """Brokers' requests to be paid. 'open' (the default): waiting, or approved but not paid, oldest first."""
    mine = sales_managers.project_ids(db, ctx.admin)
    org = org_scope.partner_ids(sf)
    rows = withdrawals.listing(db, status, mine, org)
    # The booking's own figures, to check the request against.
    left = {lid: withdrawals.booking_balance(db, db.get(Booking, lid)) for lid in {w.lead_id for w, _ in rows}}
    return {
        "waiting": withdrawals.count_waiting(db, mine, org),
        "records": [{**withdrawals.as_json(w, lead, admin=True), "booking": withdrawals.balance_json(left[w.lead_id])} for w, lead in rows],
    }


def _withdrawal(db, ctx, withdrawal_id: int) -> Withdrawal:
    w = db.get(Withdrawal, withdrawal_id)
    booking = db.get(Booking, w.lead_id) if w else None
    if not w or not sales_managers.has_project(db, ctx.admin, booking.project_id if booking else None):
        raise HTTPException(404, "Withdrawal request not found")
    return w


@router.post("/admin/withdrawals/{withdrawal_id}/acknowledge")
def acknowledge_withdrawal(withdrawal_id: int, ctx: Head, db: Db, push: Annotated[PushSender, Depends(get_push)]):
    """Approves the request: the transfer is next, and the broker can no longer cancel it."""
    w = _withdrawal(db, ctx, withdrawal_id)
    try:
        withdrawals.acknowledge(db, w, by=ctx.admin.name, admin_id=ctx.admin.id)
    except withdrawals.WithdrawalError as e:
        raise HTTPException(409, str(e)) from None
    db.commit()
    return {**withdrawals.as_json(w, db.get(LeadRecord, w.lead_id), admin=True), "pushSent": withdrawals.tell_broker(db, push, w)}


class RejectIn(BaseModel):
    reason: str  # the broker sees it


@router.post("/admin/withdrawals/{withdrawal_id}/reject")
def reject_withdrawal(withdrawal_id: int, body: RejectIn, ctx: Head, db: Db, push: Annotated[PushSender, Depends(get_push)]):
    """Until it's paid. The broker is told why, and can ask again."""
    w = _withdrawal(db, ctx, withdrawal_id)
    if len(body.reason.strip()) < 3:
        raise HTTPException(422, "Give a reason; the broker sees it.")
    try:
        withdrawals.reject(db, w, by=ctx.admin.name, admin_id=ctx.admin.id, reason=body.reason)
    except withdrawals.WithdrawalError as e:
        raise HTTPException(409, str(e)) from None
    db.commit()
    return {**withdrawals.as_json(w, db.get(LeadRecord, w.lead_id), admin=True), "pushSent": withdrawals.tell_broker(db, push, w)}


class CloseIn(BaseModel):
    reference: str | None = None  # the transfer's UTR or reference number


@router.post("/admin/withdrawals/{withdrawal_id}/close")
def close_withdrawal(withdrawal_id: int, body: CloseIn, ctx: Head, db: Db, push: Annotated[PushSender, Depends(get_push)]):
    """The money has been transferred: closes the request as paid. Paying a booking's first part in full opens the rest."""
    w = _withdrawal(db, ctx, withdrawal_id)
    try:
        opened = withdrawals.close(db, w, by=ctx.admin.name, admin_id=ctx.admin.id, reference=body.reference)
    except withdrawals.WithdrawalError as e:
        raise HTTPException(409, str(e)) from None
    db.commit()
    return {**withdrawals.as_json(w, db.get(LeadRecord, w.lead_id), admin=True), "opened": opened / 100,
            "pushSent": withdrawals.tell_broker(db, push, w, opened)}


@router.get("/admin/withdrawals/{withdrawal_id}/bill")
def open_bill(withdrawal_id: int, ctx: Head, db: Db, n: Annotated[int, Query(ge=0, description="Which of `bills`, from 0")] = 0):
    bills = withdrawals.bills(_withdrawal(db, ctx, withdrawal_id))
    if n >= len(bills):
        raise HTTPException(404, "That bill isn't attached to this request.")
    return withdrawals.bill_response(bills[n])
