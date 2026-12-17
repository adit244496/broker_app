"""
The pages behind the Approve/Deny buttons in the registration email HODs and admins get. Opening a link only shows
the registration; the decision needs a click on the page, so mail scanners that open links don't
approve anyone.
"""

from html import escape
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query
from fastapi.responses import HTMLResponse, Response

from app import account_form, broker_documents, registrations
from app.db import as_utc, utcnow
from app.deps import Db, Salesforce
from app.models import ADMIN, HEAD, AdminUser, ReviewLink
from app.notify import PushSender, get_push
from app.rera import application_waiting
from app.reviews import RERA_NOTE, BadProjects, NotPending, decide, find_link, get_record, give_projects, last_decision, projects_to_give
from app.salesforce.base import PENDING
from app.security import TEST_TOKEN

router = APIRouter(tags=["Broker registration review"])  # mounted at /broker-review


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>{escape(title)} · AmbujaNeotia Partner360</title>
<style>
  body {{ margin:0; font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif; background:#F5F7FA; color:#14293B; }}
  header {{ background:#1C4F78; border-bottom:3px solid #F7941D; color:#fff; padding:16px 20px; font-weight:700; font-size:18px; }}
  main {{ max-width:560px; margin:24px auto; padding:0 16px; }}
  .card {{ background:#fff; border-radius:14px; box-shadow:0 4px 12px rgba(20,58,89,.06); padding:22px; }}
  h1 {{ font-size:20px; margin:0 0 6px; }} p {{ line-height:1.5; }}
  table {{ border-collapse:collapse; margin:14px 0; width:100%; }}
  td {{ padding:6px 0; vertical-align:top; }} td:first-child {{ color:#5B6B7C; width:110px; }}
  button {{ font:inherit; font-weight:700; border:0; border-radius:10px; padding:12px 22px; color:#fff; cursor:pointer; }}
  .approve {{ background:#15803D; }} .deny {{ background:#B91C1C; }}
  textarea {{ width:100%; box-sizing:border-box; min-height:80px; border:1px solid #D2DEEF; border-radius:10px; padding:10px; font:inherit; }}
  .muted {{ color:#5B6B7C; font-size:13px; }} .ok {{ color:#15803D; }} .bad {{ color:#B91C1C; }}
  .picks {{ max-height:260px; overflow-y:auto; border:1px solid #D2DEEF; border-radius:10px; padding:6px 12px; }} .pick {{ display:block; padding:6px 0; }}
  form {{ margin-top:16px; }} .focus {{ outline:3px solid #F7941D; outline-offset:6px; border-radius:6px; }}
</style></head>
<body><header>AmbujaNeotia Partner360</header><main><div class="card">{body}</div></main></body></html>"""
    return HTMLResponse(html, status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _test_page(token: str) -> HTMLResponse | None:
    """What the buttons of a test email open."""
    if token != TEST_TOKEN:
        return None
    return _page("Test email", '<h1 class="ok">The link works</h1><p>This button is from a test email. In a real one, the details and your decision '
                 "would be here.</p>")


def _usable(db: Db, token: str) -> tuple[ReviewLink, AdminUser] | HTMLResponse:
    if test := _test_page(token):
        return test
    link = find_link(db, token)
    hod = db.get(AdminUser, link.hod_id) if link else None  # the reviewer: an HOD or an admin
    if not link or not hod or hod.role not in (HEAD, ADMIN) or not hod.is_active:
        return _page("Link not valid", "<h1>This link isn't valid</h1><p>Please use the buttons in the latest email.</p>", 404)
    if link.used_at is None and as_utc(link.expires_at) <= utcnow():
        return _page(
            "Link expired",
            "<h1>This link has expired</h1><p>An admin can still review this registration in the Partner Admin portal.</p>",
            410,
        )
    return link, hod


def _decided_page(db: Db, account_id: str, status: str) -> HTMLResponse:
    decision = last_decision(db, account_id)
    if decision:
        action, who = decision
        word = "approved" if action == "approve" else "rejected"
        by = f" by {escape(who)}" if who else ""
        return _page("Already decided", f"<h1>Already {word}</h1><p>This registration was {word}{by}. Nothing more to do.</p>")
    return _page("Already decided", f"<h1>No longer pending</h1><p>This registration is now <strong>{escape(status)}</strong>.</p>")


@router.get("/review", response_class=HTMLResponse)
def review_page(db: Db, sf: Salesforce, token: Annotated[str, Query(max_length=100)], action: str = ""):
    found = _usable(db, token)
    if isinstance(found, HTMLResponse):
        return found
    link, hod = found
    partner = get_record(db, sf, link.sf_account_id)
    if not partner:
        return _page("Not found", "<h1>Registration not found</h1>", 404)
    if link.used_at or partner["Partner_Status__c"] != PENDING:
        return _decided_page(db, link.sf_account_id, partner["Partner_Status__c"])

    # The fields on the admin's account form, addresses joined into one line each.
    rows = account_form.summary(account_form.display_rows(account_form.load(db), partner))
    cells = "".join(f"<tr><td>{escape(k)}</td><td><strong>{escape(str(v))}</strong></td></tr>" for k, v in rows if v)
    t = escape(token)
    reg = registrations.get(db, link.sf_account_id)
    documents = broker_documents.for_review(db, reg, account_form.load(db)) if reg else []
    doc_rows = "".join(
        f"<tr><td>{escape(d['label'])}</td><td>"
        + (f'<a href="document?token={t}&amp;id={d["id"]}" target="_blank" rel="noopener">{escape(d["filename"])}</a>' if d["id"] else "Not uploaded")
        + "</td></tr>"
        for d in documents
    )
    doc_table = f"<h2 style='font-size:16px;margin:18px 0 0'>Documents</h2><table>{doc_rows}</table>" if doc_rows else ""
    rera_note = f'<p class="bad"><strong>{escape(RERA_NOTE)}</strong></p>' if application_waiting(reg) else ""
    boxes = "".join(
        f'<label class="pick"><input type="checkbox" name="projects" value="{escape(p["Id"])}"> {escape(str(p.get("Name") or p["Id"]))}</label>'
        for p in projects_to_give(db, sf, hod)
    )
    if hod.role == ADMIN:
        boxes = '<label class="pick"><input type="checkbox" name="all_projects" value="true"> <strong>All projects, also ones added later</strong></label>' + boxes
    approve_form = f"""
  <p><strong>Projects for this broker</strong> <span class="muted">They see, and submit leads for, only these. You can change them later in the portal.</span></p>
  <div class="picks">{boxes}</div>
  <p><button class="approve" type="submit">Approve registration</button></p>""" if boxes else """
  <p class="bad">You have no projects to give this broker yet. Ask an admin to add you to your projects, or to approve this registration.</p>"""
    body = f"""
<h1>Broker registration</h1>
<p>Hello {escape(hod.name)}, please review this Channel Partner registration. An HOD or an admin can approve it; approving creates the broker's account in Salesforce.</p>
{rera_note}
<table>{cells}</table>
{doc_table}
<form method="post" action="review" class="{'focus' if action == 'approve' else ''}">
  <input type="hidden" name="token" value="{t}"><input type="hidden" name="decision" value="approve">{approve_form}
</form>
<form method="post" action="review" class="{'focus' if action == 'deny' else ''}">
  <input type="hidden" name="token" value="{t}"><input type="hidden" name="decision" value="deny">
  <label for="reason"><strong>Reason for denying</strong> <span class="muted">(shown to the broker)</span></label>
  <textarea id="reason" name="reason" required minlength="3" maxlength="500"></textarea>
  <p><button class="deny" type="submit">Deny registration</button></p>
</form>"""
    return _page("Review registration", body)


@router.get("/document")
def review_document(db: Db, token: Annotated[str, Query(max_length=100)], id: int) -> Response:
    """A document of the registration this link is for, while it's waiting for a decision."""
    found = _usable(db, token)
    if isinstance(found, HTMLResponse):
        return found
    link, _ = found
    doc = broker_documents.get(db, id)
    if link.used_at or not doc or doc.registration_id != link.sf_account_id:
        raise HTTPException(404, "Document not available. Sign in to the Partner Admin portal to see it.")
    return broker_documents.as_response(doc)


@router.post("/review", response_class=HTMLResponse)
def submit_review(
    db: Db,
    sf: Salesforce,
    push: Annotated[PushSender, Depends(get_push)],
    token: Annotated[str, Form(max_length=100)],
    decision: Annotated[str, Form(pattern="^(approve|deny)$")],
    reason: Annotated[str, Form(max_length=500)] = "",
    projects: Annotated[list[str], Form(max_length=500)] = [],
    all_projects: Annotated[bool, Form()] = False,
):
    found = _usable(db, token)
    if isinstance(found, HTMLResponse):
        return found
    link, hod = found
    if link.used_at:
        partner = get_record(db, sf, link.sf_account_id)
        return _decided_page(db, link.sf_account_id, partner["Partner_Status__c"] if partner else "")
    approve = decision == "approve"
    reason = reason.strip()
    if not approve and len(reason) < 3:
        return _page("Reason needed", '<h1>Please give a reason</h1><p>Go back and enter why the registration is denied.</p>', 422)
    if approve:
        partner = get_record(db, sf, link.sf_account_id)
        if not partner or partner["Partner_Status__c"] != PENDING:
            return _decided_page(db, link.sf_account_id, partner["Partner_Status__c"] if partner else "")
        try:
            give_projects(db, sf, hod, link.sf_account_id, None if all_projects else set(projects), new=True)
        except BadProjects as e:
            return _page("Choose projects", f"<h1>Not approved yet</h1><p>{escape(str(e))} Go back to the previous page to do that.</p>", 422)
    via = "admin email" if hod.role == ADMIN else "HOD email"
    try:
        partner = decide(db, sf, push, link.sf_account_id, approve, actor=hod, reason=reason or None, via=via)
    except NotPending:
        partner = get_record(db, sf, link.sf_account_id)
        return _decided_page(db, link.sf_account_id, partner["Partner_Status__c"] if partner else "")
    db.commit()
    name = escape(partner.get("Name") or "The broker")
    if approve and partner.get("syncError"):
        return _page("Approved", f'<h1 class="ok">Approved</h1><p>{name} is approved, but Salesforce didn\'t accept the account yet: '
                     f'{escape(partner["syncError"])}. It can be retried from the Approvals page in the admin portal.</p>')
    if approve:
        return _page("Approved", f'<h1 class="ok">Approved</h1><p>{name} has been approved and created in Salesforce. They can now log in to the app.</p>')
    return _page("Denied", f'<h1 class="bad">Denied</h1><p>{name}\'s registration has been denied. They will see your reason in the app.</p>')
