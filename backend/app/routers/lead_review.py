"""
The pages behind the Approve/Reject buttons in the lead approval email (admins and sales managers). Opening a link only shows the
lead; the decision needs a click on the page, so mail scanners that open links don't approve anything.
"""

from datetime import datetime
from html import escape
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Query
from fastapi.responses import HTMLResponse

from app import lead_approvals
from app.db import as_utc, utcnow
from app.lead_refresh import refresh_customers
from app.deps import Db, Salesforce
from app.models import STAFF, AdminUser, LeadRequest, LeadReviewLink
from app.notify import PushSender, get_push
from app.routers.hod import _page, _test_page

router = APIRouter(prefix="/lead-review", tags=["Lead approval"])


def _usable(db: Db, token: str) -> tuple[LeadReviewLink, LeadRequest] | HTMLResponse:
    if test := _test_page(token):
        return test
    link = lead_approvals.find_link(db, token)
    req = db.get(LeadRequest, link.request_id) if link else None
    admin = db.get(AdminUser, link.admin_id) if link and link.admin_id else None
    removed = bool(link and link.admin_id) and (not admin or not admin.is_active or admin.role not in STAFF)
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


def _may_decide(db: Db, link: LeadReviewLink, req: LeadRequest):
    """Which of the customer's waiting submissions this link may settle: admins all, HODs and sales managers those of
    their projects. (Links sent to the former email-only contacts have no user: the project they were emailed about.)"""
    user = db.get(AdminUser, link.admin_id) if link.admin_id else None
    return lambda r: r.id == req.id or (lead_approvals.may_review(db, user, r) if user else r.project_id == req.project_id)


DATE_STYLE = "font:inherit;padding:8px;border:1px solid #D2DEEF;border-radius:10px;margin-top:6px"


def _review(db: Db, sf: Salesforce, token: str, link: LeadReviewLink, req: LeadRequest, action: str = "", note: str = "", status: int = 200,
            visit_date: str = "") -> HTMLResponse:
    linked = lead_approvals.customer_leads(db, sf, req.mobile, req=req)
    duplicate = lead_approvals.is_duplicate(linked)
    today = datetime.now(lead_approvals.IST).date().isoformat()
    may_decide = _may_decide(db, link, req)
    waiting = {d["id"]: db.get(LeadRequest, d["id"]) for d in linked if d["kind"] == "request" and d["active"]}
    mine = {i for i, r in waiting.items() if may_decide(r)}
    cells = "".join(f"<tr><td>{escape(k)}</td><td><strong>{escape(v)}</strong></td></tr>" for k, v in lead_approvals.display_rows(db, req))
    if req.sync_error:
        note += f'<p class="bad">Salesforce didn\'t accept this lead last time: {escape(req.sync_error)} Approving tries again.</p>'
    t = escape(token)
    accept = '<input type="hidden" name="accept_duplicate" value="true">' if duplicate else ""
    label = "Approve this lead too" if duplicate else "Approve lead"
    suggested = escape(lead_approvals.ALREADY_REGISTERED) if duplicate else ""

    def actions(d: dict) -> str:
        """Settles the customer in one click: this one stays, the other waiting ones are rejected."""
        if not duplicate or not d["active"]:
            return ""
        if d["kind"] == "request" and d["id"] not in mine:
            return '<p class="muted">Waiting for the approvers of its project.</p>'
        others = len(mine - {d["id"]})
        effect = f" and reject the other {others} waiting" if others else ""
        if d["kind"] == "request":
            return f"""<form method="post" action="lead-review"><input type="hidden" name="token" value="{t}">
<input type="hidden" name="decision" value="pick"><input type="hidden" name="pick" value="{escape(d['id'])}">
<label>New site visit date <span class="muted">(optional)</span><br><input type="date" name="visit_date" min="{today}" style="{DATE_STYLE}"></label>
<p><button class="approve" type="submit">Pick this lead{effect}</button></p></form>"""
        return f"""<form method="post" action="lead-review"><input type="hidden" name="token" value="{t}">
<input type="hidden" name="decision" value="keep"><input type="hidden" name="pick" value="{escape(d['id'] or '')}">
<button class="approve" type="submit">Keep this lead and reject the {len(mine)} waiting</button></form>"""

    only = "<h2 style='font-size:16px;margin:26px 0 0'>Or decide only this lead</h2><p class='muted'>The customer's other leads stay as they are.</p>" if duplicate else ""
    body = f"""
<h1>New lead for {escape(req.project_name or 'your project')}</h1>
<p>Hello {escape(link.manager_name)}, please review this lead from a channel partner. Approving sends it to Salesforce.</p>
{note}
{lead_approvals.history_html(linked, actions)}
<table>{cells}</table>
{only}
<form method="post" action="lead-review" class="{'focus' if action == 'approve' else ''}">
  <input type="hidden" name="token" value="{t}"><input type="hidden" name="decision" value="approve">{accept}
  <p><label for="visit_date"><strong>Suggest a new site visit date</strong> <span class="muted">(optional; leave empty to keep the broker's date)</span></label><br>
  <input type="date" id="visit_date" name="visit_date" min="{today}" value="{escape(visit_date)}" style="{DATE_STYLE}"></p>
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
    refresh_customers(db, sf, {req.mobile})
    return _review(db, sf, token, link, req, action)


@router.post("", response_class=HTMLResponse)
def submit_review(
    db: Db,
    sf: Salesforce,
    push: Annotated[PushSender, Depends(get_push)],
    token: Annotated[str, Form(max_length=100)],
    decision: Annotated[str, Form(pattern="^(approve|reject|pick|keep)$")],
    reason: Annotated[str, Form(max_length=500)] = "",
    accept_duplicate: Annotated[bool, Form()] = False,
    visit_date: Annotated[str, Form(max_length=10)] = "",
    pick: Annotated[str, Form(max_length=18)] = "",
):
    found = _usable(db, token)
    if isinstance(found, HTMLResponse):
        return found
    link, req = found
    if link.used_at or req.status != lead_approvals.PENDING:
        return _decided_page(req)
    may_decide = _may_decide(db, link, req)
    target, settle = req, decision in ("pick", "keep")  # settle: one lead stays, the customer's other waiting ones go
    if decision == "pick":
        target = lead_approvals.get(db, pick)
        if not target or target.mobile != req.mobile or not may_decide(target):
            return _page("Not available", "<h1>That lead isn't available</h1><p>Open the link in the email again to see the current list.</p>", 404)
    approve = decision in ("approve", "pick")
    reason = lead_approvals.ALREADY_REGISTERED if decision == "keep" else reason.strip()
    via = f"email ({link.manager_email})" + (f", kept {pick or 'the lead in Salesforce'}" if decision == "keep" else "")
    if not approve and len(reason) < 3:
        return _page("Reason needed", "<h1>Please give a reason</h1><p>Go back and enter why the lead is rejected.</p>", 422)
    try:
        lead_approvals.decide(db, sf, push, target, approve, by=link.manager_name, admin_id=link.admin_id, reason=reason or None,
                              via=via, accept_duplicate=accept_duplicate or decision == "pick", visit_date=visit_date)
    except lead_approvals.NotPending:
        return _decided_page(target)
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
    db.commit()  # the picked lead is in Salesforce: kept even if rejecting the others fails
    customer = escape(lead_approvals.customer_name(target))
    if settle:
        count = lead_approvals.reject_others(db, sf, push, target, may_decide, by=link.manager_name, admin_id=link.admin_id, via=via)
        db.commit()
        if decision == "pick":
            others = f" The other {count} waiting for this customer {'was' if count == 1 else 'were'} rejected." if count else ""
            return _page("Picked", f'<h1 class="ok">Done</h1><p>{escape(target.partner_name or "The channel partner")}\'s lead for {customer} has been sent to Salesforce.{others}</p>')
        return _page("Kept", f'<h1 class="ok">Done</h1><p>The existing lead for {customer} stays, and {count + 1} waiting {"was" if not count else "were"} rejected.</p>')
    if approve:
        return _page("Approved", f'<h1 class="ok">Approved</h1><p>Thank you. {customer}\'s lead has been sent to Salesforce.</p>')
    return _page("Rejected", f'<h1 class="bad">Rejected</h1><p>{customer}\'s lead was rejected. The channel partner will see your reason in the app.</p>')
