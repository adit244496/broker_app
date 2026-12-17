"""
The pages behind the Approve/Reject buttons in the brokerage claim email (admins and the project's HODs). Opening a link
only shows the request; the decision needs a click on the page, so mail scanners that open links decide nothing.
"""

from html import escape
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select

from app import brokerage, sales_managers, staff_emails, withdrawals
from app.db import as_utc, utcnow
from app.deps import Db
from app.models import AdminUser, Booking, Withdrawal, WithdrawalReviewLink
from app.notify import PushSender, get_push
from app.routers.hod import _page, _test_page
from app.security import hash_token

router = APIRouter(prefix="/withdrawal-review", tags=["Brokerage claim review"])


def _usable(db: Db, token: str) -> tuple[Withdrawal, Booking, AdminUser] | HTMLResponse:
    if test := _test_page(token):
        return test
    link = db.scalar(select(WithdrawalReviewLink).where(WithdrawalReviewLink.token_hash == hash_token(token)))
    user = db.get(AdminUser, link.admin_id) if link else None
    w = db.get(Withdrawal, link.withdrawal_id) if link else None
    b = db.get(Booking, w.lead_id) if w else None
    # Checked now, not when it was sent: someone removed, made a sales manager or taken off the project can't decide.
    if not user or not user.is_active or not b or not staff_emails.decides_brokerage(user) or not sales_managers.has_project(db, user, b.project_id):
        return _page("Link not valid", "<h1>This link isn't valid</h1><p>Please use the buttons in the latest email.</p>", 404)
    if as_utc(link.expires_at) <= utcnow():
        return _page("Link expired", "<h1>This link has expired</h1><p>The request is in the Partner Admin portal, under Withdrawals.</p>", 410)
    return w, b, user


def _decided_page(w: Withdrawal) -> HTMLResponse:
    if w.status == withdrawals.CANCELLED:
        return _page("Cancelled", "<h1>Cancelled by the broker</h1><p>Nothing more to do.</p>")
    if w.status == withdrawals.REJECTED:
        return _page("Already decided", f"<h1>Already rejected</h1><p>Rejected by {escape(w.rejected_by or 'the team')}. Reason: {escape(w.reject_reason or '')}</p>")
    paid = " It has been paid." if w.status == withdrawals.PAID else " Once transferred, mark it paid in the Partner Admin portal."
    return _page("Already decided", f"<h1>Already approved</h1><p>Approved by {escape(w.acknowledged_by or 'the team')}.{paid}</p>")


@router.get("", response_class=HTMLResponse)
def review_page(db: Db, token: Annotated[str, Query(max_length=100)], action: str = ""):
    found = _usable(db, token)
    if isinstance(found, HTMLResponse):
        return found
    w, b, user = found
    if w.status != withdrawals.REQUESTED:
        return _decided_page(w)
    t = escape(token)
    cells = "".join(f"<tr><td>{escape(k)}</td><td><strong>{escape(v)}</strong></td></tr>" for k, v in staff_emails.claim_rows(db, w, b) if v and k != "Bills")
    bill = "<br>".join(
        f'<a href="withdrawal-review/bill?token={t}&amp;n={i}" target="_blank" rel="noopener">{escape(x.filename)}</a>'
        for i, x in enumerate(withdrawals.bills(w))
    ) or "Not attached"
    warning = ('<p class="bad"><strong>This booking was cancelled in Salesforce after the request was made.</strong></p>'
               if brokerage.amounts(b)["status"] == brokerage.CANCELLED else "")
    return _page("Brokerage claim", f"""
<h1>Brokerage claim</h1>
<p>Hello {escape(user.name)}, please approve or reject this request. After approving, transfer the money and mark it paid in the Partner Admin portal.</p>
{warning}
<table>{cells}<tr><td>Bills</td><td>{bill}</td></tr></table>
<form method="post" action="withdrawal-review" class="{'focus' if action == 'approve' else ''}">
  <input type="hidden" name="token" value="{t}"><input type="hidden" name="decision" value="approve">
  <button class="approve" type="submit">Approve {staff_emails.rupees(w.amount)}</button>
</form>
<form method="post" action="withdrawal-review" class="{'focus' if action == 'reject' else ''}">
  <input type="hidden" name="token" value="{t}"><input type="hidden" name="decision" value="reject">
  <label for="reason"><strong>Reason for rejecting</strong> <span class="muted">(shown to the broker)</span></label>
  <textarea id="reason" name="reason" required minlength="3" maxlength="500"></textarea>
  <p><button class="deny" type="submit">Reject request</button></p>
</form>""")


@router.get("/bill")
def review_bill(db: Db, token: Annotated[str, Query(max_length=100)], n: Annotated[int, Query(ge=0)] = 0) -> Response:
    """A bill of the request this link is for, while it's waiting for a decision."""
    found = _usable(db, token)
    if isinstance(found, HTMLResponse):
        return found
    w, _, _ = found
    bills = withdrawals.bills(w)
    if w.status != withdrawals.REQUESTED or n >= len(bills):
        raise HTTPException(404, "Bill not available. Sign in to the Partner Admin portal to see it.")
    return withdrawals.bill_response(bills[n])


@router.post("", response_class=HTMLResponse)
def submit_review(
    db: Db,
    push: Annotated[PushSender, Depends(get_push)],
    token: Annotated[str, Form(max_length=100)],
    decision: Annotated[str, Form(pattern="^(approve|reject)$")],
    reason: Annotated[str, Form(max_length=500)] = "",
):
    found = _usable(db, token)
    if isinstance(found, HTMLResponse):
        return found
    w, _, user = found
    if w.status != withdrawals.REQUESTED:
        return _decided_page(w)
    if decision == "reject" and len(reason.strip()) < 3:
        return _page("Reason needed", "<h1>Please give a reason</h1><p>Go back and enter why the request is rejected.</p>", 422)
    try:
        if decision == "approve":
            withdrawals.acknowledge(db, w, by=user.name, admin_id=user.id, via="email")
        else:
            withdrawals.reject(db, w, by=user.name, admin_id=user.id, reason=reason, via="email")
    except withdrawals.WithdrawalError:
        db.rollback()
        return _decided_page(w)  # decided meanwhile
    db.commit()
    withdrawals.tell_broker(db, push, w)
    if decision == "approve":
        return _page("Approved", f'<h1 class="ok">Approved</h1><p>{staff_emails.rupees(w.amount)} for {escape(w.partner_name or "the broker")} is approved. '
                     "Once transferred, mark it paid in the Partner Admin portal, under Withdrawals.</p>")
    return _page("Rejected", '<h1 class="bad">Rejected</h1><p>The broker will see your reason in the app, and can ask again.</p>')
