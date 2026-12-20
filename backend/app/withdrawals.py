"""
Withdrawals: a broker asks to be paid the brokerage on one booking (lead), up to what that booking has withdrawable,
optionally with bills (PDFs or photos). Each booking is withdrawn separately, never pooled with others. An admin or one of
the project's HODs approves the request ("acknowledged") or rejects it with a reason, in the portal or from the email
(app/staff_emails.py); once approved, they transfer the money outside the app and close it as paid (with the transfer's
reference). A broker can cancel a request until it's approved, and ask again after a rejection.

Paying the booking's first part in full opens the rest of its brokerage (brokerage.open_rest).

What a booking has left to withdraw = its withdrawable part (app/brokerage.py) minus its requests not cancelled or
rejected (waiting, approved or paid). If the booking is cancelled after being paid, this can go below zero: it shows as
zero, and the admin recovers the money outside the app.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.parse import quote

from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import brokerage, org_scope
from app.broker_documents import MAX_MB, DocumentError, _content_type
from app.db import as_utc, utcnow
from app.models import AuditLog, Booking, LeadRecord, PartnerRecord, Withdrawal, WithdrawalBill
from app.notify import PushSender, send_withdrawal_update

# ACKNOWLEDGED is shown as "Approved".
REQUESTED, ACKNOWLEDGED, PAID, CANCELLED, REJECTED = "requested", "acknowledged", "paid", "cancelled", "rejected"
SHOWN = {ACKNOWLEDGED: "approved"}
OPEN = (REQUESTED, ACKNOWLEDGED)

# Bills on one request (each up to MAX_MB). The app's withdraw screen has the same limits; nginx allows 60 MB.
MAX_BILLS = 10
MAX_TOTAL_MB = 30


class WithdrawalError(ValueError):
    """The message is shown as is."""


def to_paise(rupees) -> int:
    """"1500.5" -> 150050. Positive, at most two decimals. Raises WithdrawalError."""
    try:
        d = Decimal(str(rupees).replace(",", "").strip())
    except InvalidOperation:
        raise WithdrawalError("Enter the amount in rupees.") from None
    if not d.is_finite() or d <= 0:
        raise WithdrawalError("Enter an amount above zero.")
    if d != d.quantize(Decimal("0.01")):
        raise WithdrawalError("Use at most two decimals (paise).")
    return int((d * 100).to_integral_value(rounding=ROUND_HALF_UP))


# ---------- Balances (paise) ----------


def _sums(db: Session, *, lead_id: str | None = None, partner_id: str | None = None) -> dict[str, dict[str, int]]:
    """{lead_id: {"pending": paise, "paid": paise}} for requests not cancelled or rejected."""
    q = select(Withdrawal.lead_id, Withdrawal.status, func.sum(Withdrawal.amount)).where(Withdrawal.status.not_in((CANCELLED, REJECTED)))
    if lead_id:
        q = q.where(Withdrawal.lead_id == lead_id)
    if partner_id:
        q = q.where(Withdrawal.partner_id == partner_id)
    out: dict[str, dict[str, int]] = {}
    for lid, status, total in db.execute(q.group_by(Withdrawal.lead_id, Withdrawal.status)):
        s = out.setdefault(lid, {"pending": 0, "paid": 0})
        s["paid" if status == PAID else "pending"] += int(total or 0)
    return out


def _balance(b: Booking, sums: dict[str, int] | None) -> dict:
    earned = brokerage.amounts(b)["withdrawable"]
    pending, paid = (sums or {}).get("pending", 0), (sums or {}).get("paid", 0)
    return {"earned": earned, "pending": pending, "paid": paid, "available": max(0, earned - pending - paid)}


def booking_balance(db: Session, b: Booking) -> dict:
    return _balance(b, _sums(db, lead_id=b.lead_id).get(b.lead_id))


def balances(db: Session, partner_id: str) -> dict[str, dict]:
    """Each of the broker's bookings, by lead id."""
    sums = _sums(db, partner_id=partner_id)
    return {b.lead_id: _balance(b, sums.get(b.lead_id)) for b in db.scalars(select(Booking).where(Booking.partner_id == partner_id))}


def total(per_booking: dict[str, dict]) -> dict:
    return {k: sum(b[k] for b in per_booking.values()) for k in ("earned", "pending", "paid", "available")}


def balance_json(b: dict) -> dict:
    return {"withdrawable": b["earned"] / 100, "requested": b["pending"] / 100, "paid": b["paid"] / 100, "available": b["available"] / 100}


# ---------- Requests ----------


def _checked_bills(files: list[tuple[str | None, bytes]]) -> list[dict]:
    if len(files) > MAX_BILLS:
        raise WithdrawalError(f"Attach up to {MAX_BILLS} files.")
    if sum(len(data) for _, data in files) > MAX_TOTAL_MB * 1024 * 1024:
        raise WithdrawalError(f"The files are too large together. The limit is {MAX_TOTAL_MB} MB.")
    result = []
    for filename, data in files:
        name = "".join(c for c in (filename or "") if c.isprintable() and c not in '/\\"')[-120:].strip() or "bill"
        if not data:
            raise WithdrawalError(f"{name} is empty. Attach it again.")
        if len(data) > MAX_MB * 1024 * 1024:
            raise WithdrawalError(f"{name} is too large. The limit is {MAX_MB} MB per file.")
        try:
            content_type = _content_type(data)
        except DocumentError:
            raise WithdrawalError(f"{name} can't be used. Attach bills as PDF, JPG or PNG.") from None
        result.append({"filename": name, "content_type": content_type, "size": len(data), "data": data})
    return result


def request(db: Session, booking: Booking, partner_name: str | None, amount, note: str | None,
            files: list[tuple[str | None, bytes]]) -> Withdrawal:
    """For one booking, up to what it has left. `files`: the bills, as (name, content). Raises WithdrawalError (amount,
    bills). Caller commits."""
    paise = to_paise(amount)
    # Two requests at once mustn't both pass the check: the booking's row is locked until commit (PostgreSQL).
    db.execute(select(Booking.lead_id).where(Booking.lead_id == booking.lead_id).with_for_update())
    available = booking_balance(db, booking)["available"]
    if paise > available:
        rest = brokerage.amounts(booking)["hold"]
        raise WithdrawalError((f"You can withdraw up to ₹{available / 100:,.2f} on this booking." if available
                               else "There's nothing to withdraw on this booking right now.")
                              + (f" The remaining ₹{rest / 100:,.2f} can be withdrawn once the first part is paid." if rest else ""))
    w = Withdrawal(lead_id=booking.lead_id, partner_id=booking.partner_id, partner_name=partner_name, amount=paise,
                   note=(note or "").strip()[:1000] or None, status=REQUESTED)
    for i, bill in enumerate(_checked_bills(files)):
        if i == 0:
            w.filename, w.content_type, w.size, w.data = bill["filename"], bill["content_type"], bill["size"], bill["data"]
        else:
            w.more_bills.append(WithdrawalBill(**bill))
    db.add(w)
    return w


def bills(w: Withdrawal) -> list[Withdrawal | WithdrawalBill]:
    """The attached files in the broker's order, each with filename, content_type, size and data."""
    return [w, *w.more_bills] if w.filename else []


def _lock(db: Session, w: Withdrawal) -> None:
    """Two people deciding at once (or the broker cancelling meanwhile) mustn't both pass: re-reads the status under a lock."""
    db.refresh(w, attribute_names=["status"], with_for_update=True)


def _already(w: Withdrawal) -> WithdrawalError:
    return WithdrawalError(f"This request is already {SHOWN.get(w.status, w.status)}.")


def cancel(db: Session, w: Withdrawal) -> None:
    """By the broker, until it's approved. Caller commits."""
    _lock(db, w)
    if w.status == ACKNOWLEDGED:
        raise WithdrawalError("This request has already been approved; contact Ambuja Neotia to change it.")
    if w.status != REQUESTED:
        raise _already(w)
    w.status, w.cancelled_at = CANCELLED, utcnow()


def acknowledge(db: Session, w: Withdrawal, *, by: str, admin_id: int, via: str = "portal") -> None:
    """Approves it: the transfer is next. Caller commits."""
    _lock(db, w)
    if w.status != REQUESTED:
        raise _already(w)
    w.status, w.acknowledged_at, w.acknowledged_by = ACKNOWLEDGED, utcnow(), by
    db.add(AuditLog(admin_id=admin_id, action="withdrawal_acknowledged", sf_account_id=w.partner_id,
                    detail=f"Withdrawal #{w.id}, lead {w.lead_id}: ₹{w.amount / 100:,.2f} approved via {via}"))


def reject(db: Session, w: Withdrawal, *, by: str, admin_id: int, reason: str, via: str = "portal") -> None:
    """Until it's paid. The amount can be asked for again. Caller commits."""
    _lock(db, w)
    if w.status not in OPEN:
        raise _already(w)
    w.status, w.rejected_at, w.rejected_by, w.reject_reason = REJECTED, utcnow(), by, reason.strip()[:500]
    db.add(AuditLog(admin_id=admin_id, action="withdrawal_rejected", sf_account_id=w.partner_id,
                    detail=f"Withdrawal #{w.id}, lead {w.lead_id}: ₹{w.amount / 100:,.2f} rejected via {via}: {w.reject_reason}"))


def close(db: Session, w: Withdrawal, *, by: str, admin_id: int, reference: str | None) -> int:
    """The money has been transferred. Returns the rest of the booking's brokerage (paise) if this opened it, else 0.
    Caller commits."""
    _lock(db, w)
    if w.status != ACKNOWLEDGED:
        raise WithdrawalError("Approve the request first.") if w.status == REQUESTED else _already(w)
    w.status, w.paid_at, w.paid_by = PAID, utcnow(), by
    w.reference = (reference or "").strip()[:100] or None
    db.flush()
    opened = brokerage.open_rest(db, db.get(Booking, w.lead_id))
    db.add(AuditLog(admin_id=admin_id, action="withdrawal_paid", sf_account_id=w.partner_id,
                    detail=f"Withdrawal #{w.id}, lead {w.lead_id}: ₹{w.amount / 100:,.2f} paid"
                    + (f", reference {w.reference}" if w.reference else "")
                    + (f"; the remaining ₹{opened / 100:,.2f} can now be withdrawn" if opened else "")))
    return opened


def tell_broker(db: Session, push: PushSender, w: Withdrawal, opened: int = 0) -> bool:
    """Pushes the request's new status to the broker's phone. `opened`: from close()."""
    partner = db.get(PartnerRecord, w.partner_id)
    if not partner or not partner.push_token:
        return False
    return send_withdrawal_update(push, partner.push_token, w.id, w.lead_id, customer_name(db.get(LeadRecord, w.lead_id)),
                                  w.amount / 100, w.status, w.reference, w.reject_reason, opened / 100)


# ---------- Views ----------


def _iso(d) -> str | None:
    return as_utc(d).isoformat() if d else None


def customer_name(lead: LeadRecord | None) -> str | None:
    return " ".join(x for x in ((lead.first_name, lead.last_name) if lead else ()) if x) or None


def as_json(w: Withdrawal, lead: LeadRecord | None = None, *, admin: bool = False) -> dict:
    out = {
        "id": w.id,
        "leadId": w.lead_id,
        "customer": customer_name(lead),
        "projectName": lead.project_name if lead else None,
        "amount": w.amount / 100,
        "note": w.note,
        "status": w.status,
        "billName": w.filename,  # the first one: apps from before several could be attached
        "bills": [b.filename for b in bills(w)],
        "createdAt": _iso(w.created_at),
        "acknowledgedAt": _iso(w.acknowledged_at),
        "paidAt": _iso(w.paid_at),
        "reference": w.reference,
        "cancelledAt": _iso(w.cancelled_at),
        "rejectedAt": _iso(w.rejected_at),
        "rejectReason": w.reject_reason,
    }
    if admin:
        out |= {"partnerId": w.partner_id, "partnerName": w.partner_name, "acknowledgedBy": w.acknowledged_by, "paidBy": w.paid_by,
                "rejectedBy": w.rejected_by}
    return out


def _with_leads(db: Session, q) -> list[tuple[Withdrawal, LeadRecord | None]]:
    return [(w, lead) for w, lead in db.execute(q.add_columns(LeadRecord).outerjoin(LeadRecord, LeadRecord.id == Withdrawal.lead_id))]


def for_partner(db: Session, partner_id: str, lead_id: str | None = None) -> list[tuple[Withdrawal, LeadRecord | None]]:
    q = select(Withdrawal).where(Withdrawal.partner_id == partner_id)
    if lead_id:
        q = q.where(Withdrawal.lead_id == lead_id)
    return _with_leads(db, q.order_by(Withdrawal.created_at.desc(), Withdrawal.id.desc()))


def _in_projects(q, projects: set[str] | None):
    """Only withdrawals on these projects' bookings; None = all."""
    if projects is None:
        return q
    return q.where(Withdrawal.lead_id.in_(select(Booking.lead_id).where(Booking.project_id.in_(projects))))


def listing(
    db: Session, status: str = "open", projects: set[str] | None = None, partners: set[str] | None = None,
) -> list[tuple[Withdrawal, LeadRecord | None]]:
    """Newest first; 'open' = waiting or approved but not paid, oldest first so the queue is worked in order.
    `partners`: only these brokers' (the connected org's, org_scope); None = all."""
    q = _in_projects(select(Withdrawal), projects).where(org_scope.where(Withdrawal.partner_id, partners))
    if status == "open":
        return _with_leads(db, q.where(Withdrawal.status.in_(OPEN)).order_by(Withdrawal.created_at, Withdrawal.id))
    if status != "all":
        q = q.where(Withdrawal.status == status)
    return _with_leads(db, q.order_by(Withdrawal.created_at.desc(), Withdrawal.id.desc()))


def count_waiting(db: Session, projects: set[str] | None = None, partners: set[str] | None = None) -> int:
    q = select(func.count()).select_from(Withdrawal).where(Withdrawal.status == REQUESTED, org_scope.where(Withdrawal.partner_id, partners))
    return db.scalar(_in_projects(q, projects)) or 0


def bill_response(b: Withdrawal | WithdrawalBill) -> Response:
    """`b`: one of bills()."""
    return Response(b.data or b"", media_type=b.content_type or "application/octet-stream", headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(b.filename or 'bill')}",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
    })
