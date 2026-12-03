"""
The pages behind the Approve/Reject buttons in the lead approval email (admins, HODs and sales managers). Opening a link only shows the
lead; the decision needs a click on the page, so mail scanners that open links don't approve anything.
"""

from datetime import datetime
from html import escape
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Query
from fastapi.responses import HTMLResponse

from app import lead_approvals
from app.db import as_utc, utcnow
from app.deps import Db, Salesforce
from app.models import ADMIN, HOD, AdminUser, LeadRequest, LeadReviewLink
from app.notify import PushSender, get_push
from app.routers.hod import _page

router = APIRouter(prefix="/lead-review", tags=["Lead approval"])


def _usable(db: Db, token: str) -> tuple[LeadReviewLink, LeadRequest] | HTMLResponse:
    link = lead_approvals.find_link(db, token)
    req = db.get(LeadRequest, link.request_id) if link else None
    admin = db.get(AdminUser, link.admin_id) if link and link.admin_id else None
    removed = bool(link and link.admin_id) and (not admin or not admin.is_active or admin.role not in (ADMIN, HOD))
    if not link or not req or removed:
        return _page("Link not valid", "<h1>This link isn't valid</h1><p>Please use the buttons in the latest email.</p>", 404)
    if link.used_at is None and as_utc(link.expires_at) <= utcnow():
        return _page("Link expired", "<h1>This link has expired</h1><p>An admin can still approve this lead in the Partner Admin portal.</p>", 410)
    return link, req


def _decided_page(req: LeadRequest) -> HTMLResponse:
    by = f" by {escape(req.decided_by)}" if req.decided_by else ""
    if req.status == lead_approvals.APPROVED:
        return _page("Already decided", f"<h1>Already approved</h1><p>This lead was approved{by} and sent to Salesforce. Nothing more to do.</p>")
    reason = f" Reason: {escape(req.rejection_reason)}" if req.rejection_reason else ""
    return _page("Already decided", f"<h1>Already rejected</h1><p>This lead was rejected{by}.{reason}</p>")


def _review(db: Db, sf: Salesforce, token: str, link: LeadReviewLink, req: LeadRequest, action: str = "", note: str = "", status: int = 200,
            visit_date: str = "") -> HTMLResponse:
    earlier = lead_approvals.earlier_submissions(db, sf, req)
    duplicate = lead_approvals.is_duplicate(earlier)
    cells = "".join(f"<tr><td>{escape(k)}</td><td><strong>{escape(v)}</strong></td></tr>" for k, v in lead_approvals.display_rows(db, req))
    if req.sync_error:
        note += f'<p class="bad">Salesforce didn\'t accept this lead last time: {escape(req.sync_error)} Approving tries again.</p>'
    t = escape(token)
    accept = '<input type="hidden" name="accept_duplicate" value="true">' if duplicate else ""
    label = "Approve duplicate anyway" if duplicate else "Approve lead"
    suggested = escape(lead_approvals.ALREADY_REGISTERED) if duplicate else ""
    body = f"""
<h1>New lead for {escape(req.project_name or 'your project')}</h1>
<p>Hello {escape(link.manager_name)}, please review this lead from a channel partner. Approving sends it to Salesforce.</p>
{note}
{lead_approvals.history_html(earlier)}
<table>{cells}</table>
<form method="post" action="lead-review" class="{'focus' if action == 'approve' else ''}">
  <input type="hidden" name="token" value="{t}"><input type="hidden" name="decision" value="approve">{accept}
  <p><label for="visit_date"><strong>Suggest a new site visit date</strong> <span class="muted">(optional; leave empty to keep the broker's date)</span></label><br>
  <input type="date" id="visit_date" name="visit_date" min="{datetime.now(lead_approvals.IST).date().isoformat()}" value="{escape(visit_date)}" style="font:inherit;padding:8px;border:1px solid #D2DEEF;border-radius:10px;margin-top:6px"></p>
  <button class="approve" type="submit">{label}</button>
</form>
<form method="post" action="lead-review" class="{'focus' if action == 'reject' else ''}">
  <input type="hidden" name="token" value="{t}"><input type="hidden" name="decision" value="reject">
  <label for="reason"><strong>Reason for rejecting</strong> <span class="muted">(shown to the channel partner)</span></label>
  <textarea id="reason" name="reason" required minlength="3" maxlength="500">{suggested}</textarea>
  <p><button class="deny" type="submit">Reject lead</button></p>
</form>"""
    return _page("Review lead", body, status)


@router.get("", response_class=HTMLResponse)
def review_page(db: Db, sf: Salesforce, token: Annotated[str, Query(max_length=100)], action: str = ""):
    found = _usable(db, token)
    if isinstance(found, HTMLResponse):
        return found
    link, req = found
    if req.status != lead_approvals.PENDING:
        return _decided_page(req)
    return _review(db, sf, token, link, req, action)


@router.post("", response_class=HTMLResponse)
def submit_review(
    db: Db,
    sf: Salesforce,
    push: Annotated[PushSender, Depends(get_push)],
    token: Annotated[str, Form(max_length=100)],
    decision: Annotated[str, Form(pattern="^(approve|reject)$")],
    reason: Annotated[str, Form(max_length=500)] = "",
    accept_duplicate: Annotated[bool, Form()] = False,
    visit_date: Annotated[str, Form(max_length=10)] = "",
):
    found = _usable(db, token)
    if isinstance(found, HTMLResponse):
        return found
    link, req = found
    if link.used_at or req.status != lead_approvals.PENDING:
        return _decided_page(req)
    approve = decision == "approve"
    reason = reason.strip()
    if not approve and len(reason) < 3:
        return _page("Reason needed", "<h1>Please give a reason</h1><p>Go back and enter why the lead is rejected.</p>", 422)
    try:
        lead_approvals.decide(db, sf, push, req, approve, by=link.manager_name, admin_id=link.admin_id, reason=reason or None,
                              via=f"email ({link.manager_email})", accept_duplicate=accept_duplicate, visit_date=visit_date)
    except lead_approvals.NotPending:
        return _decided_page(req)
    except lead_approvals.BadVisitDate as e:
        db.rollback()
        return _review(db, sf, token, link, req, "approve", f'<p class="bad"><strong>{escape(str(e))}</strong></p>', 422)
    except lead_approvals.IsDuplicate:
        db.commit()  # keeps what Salesforce told us, so the page now shows it
        return _review(db, sf, token, link, req, "approve", '<p class="bad"><strong>Not sent yet: this customer is already registered.</strong> '
                       "Check the history, then approve it anyway or reject it.</p>", 409, visit_date)
    except lead_approvals.NotSynced as e:
        db.commit()  # keeps the sync error, for the next try
        return _page("Not sent yet", f"<h1>Salesforce didn't accept the lead</h1><p>{escape(str(e))}</p>"
                     "<p>Nothing was lost: the lead is still waiting, and you can approve it again with the same link.</p>", 502)
    db.commit()
    customer = escape(lead_approvals.customer_name(req))
    if approve:
        return _page("Approved", f'<h1 class="ok">Approved</h1><p>Thank you. {customer}\'s lead has been sent to Salesforce.</p>')
    return _page("Rejected", f'<h1 class="bad">Rejected</h1><p>{customer}\'s lead was rejected. The channel partner will see your reason in the app.</p>')
