"""
Endpoints for a logged-in broker. Every record is scoped to the account in the session; the
client never chooses whose data it gets.
"""

import hmac
import logging
from html import escape
import mimetypes
import time
from typing import Annotated, Any
from urllib.parse import quote, urlencode

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, Response

from app import account_form, brokerage, withdrawals, lead_approvals, lead_form, lead_rules, privacy, project_content, rera, sales_managers, staff_emails, status_visibility
from app.deps import Broker, Db, Salesforce
from app.email_settings import get_email
from app.lead_refresh import refresh_customers, refresh_partner
from app.notify import EmailSender
from app.models import Booking, BrokerCredential, PartnerRecord
from app.metrics import broker_stats
from app.project_access import can_see, visible_to
from app.project_media import media_by_project, with_media, with_media_all
from app.routers.auth import broker_profile
from app.config import get_settings
from app.salesforce.base import Record, SalesforceError
from app.security import file_link_signature

router = APIRouter(tags=["Broker"])
Mailer = Annotated[EmailSender, Depends(get_email)]
log = logging.getLogger("broker_app.broker")


def _own_request(db: Db, ctx: Broker, enquiry_id: str):
    """A lead still waiting for a sales manager (or rejected by one), if `enquiry_id` is one of this broker's."""
    req = lead_approvals.get(db, enquiry_id)
    if not req or req.partner_id != ctx.account_id:
        raise HTTPException(404, "Enquiry not found")
    return req


def _own_enquiry(sf: Salesforce, ctx: Broker, enquiry_id: str) -> Record:
    e = sf.get_enquiry(enquiry_id)
    # Another broker's enquiry looks the same as one that doesn't exist.
    if not e or e.get("Channel_Partner__c") != ctx.account_id:
        raise HTTPException(404, "Enquiry not found")
    return e


@router.get("/me")
def me(ctx: Broker, db: Db, sf: Salesforce):
    partner = sf.get_partner(ctx.account_id)
    if not partner:
        raise HTTPException(401, "Your account is no longer active.")
    return broker_profile(partner, db.get(BrokerCredential, ctx.account_id) is not None, account_form.load(db))


@router.get("/dashboard/summary")
def dashboard(ctx: Broker, db: Db, sf: Salesforce, tasks: BackgroundTasks, mailer: Mailer):
    refresh_partner(db, sf, ctx.account_id)
    staff_emails.announce_bookings(db, tasks, mailer)  # bookings whose webhook was missed
    shown = status_visibility.load(db)
    mine = status_visibility.annotate(db, sf.list_enquiries(partner_id=ctx.account_id), shown)
    stats = broker_stats(mine)
    requests = lead_approvals.for_broker(db, ctx.account_id)
    return {
        # The RERA application number, while the broker can't submit leads because of it.
        "reraPending": rera.blocking(db, sf, ctx.account_id),
        "totalEnquiries": len(mine),
        # Not approved, so never in Salesforce. Apart from totalEnquiries: app versions before 17 Dec 2026 work out the
        # open leads from that. Newer ones add these to the total they show.
        "rejectedLeads": sum(1 for e in requests if e["Approval_Status"] == lead_approvals.REJECTED),
        "siteVisits": stats["siteVisits"],
        "visitsConfirmed": stats["visitsConfirmed"],
        "visitsDone": stats["visitsDone"],
        "bookings": stats["bookings"],  # Qualified
        "booked": stats["booked"],  # Opportunity stage Booked / Closed Won
        # Leads not converted yet, by the Lead Status the broker sees (statuses an admin hasn't hidden)...
        "pipeline": status_visibility.pipeline(mine, shown),
        # ...and converted ones, by the Opportunity stage the broker sees.
        "opportunityPipeline": status_visibility.opportunity_pipeline(mine, shown),
        "opportunities": sum(1 for e in mine if status_visibility.is_converted(e)),
        # With the ones waiting for approval, so a broker sees what they just submitted (not counted above).
        "recentEnquiries": sorted(mine + requests, key=lambda e: e["CreatedDate"], reverse=True)[:4],
    }


@router.get("/enquiries")
def list_enquiries(ctx: Broker, db: Db, sf: Salesforce, tasks: BackgroundTasks, mailer: Mailer, search: str | None = None):
    refresh_partner(db, sf, ctx.account_id)
    staff_emails.announce_bookings(db, tasks, mailer)
    records = status_visibility.annotate(db, sf.list_enquiries(partner_id=ctx.account_id, search=search))
    # Plus the ones waiting for a sales manager's approval, or rejected (not in Salesforce).
    records += lead_approvals.for_broker(db, ctx.account_id, search)
    return {"records": sorted(records, key=lambda e: e["CreatedDate"], reverse=True)}


@router.get("/enquiries/{enquiry_id}")
def get_enquiry(enquiry_id: str, ctx: Broker, db: Db, sf: Salesforce):
    if lead_approvals.is_request_id(enquiry_id):
        return lead_approvals.as_enquiry(_own_request(db, ctx, enquiry_id))
    refresh_partner(db, sf, ctx.account_id)
    record = status_visibility.annotate(db, [_own_enquiry(sf, ctx, enquiry_id)])[0]
    if brokerage.backfill(db, ctx.account_id):
        db.commit()
    booking = brokerage.for_lead(db, enquiry_id)
    if booking:
        booking.pop("partnerName", None)
        b = db.get(Booking, enquiry_id)
        booking["balance"] = withdrawals.balance_json(withdrawals.booking_balance(db, b))
        booking["withdrawals"] = [withdrawals.as_json(w, lead) for w, lead in withdrawals.for_partner(db, ctx.account_id, enquiry_id)]
    return {**record, "Brokerage": booking}


@router.get("/enquiries/{enquiry_id}/status-history")
def status_history(enquiry_id: str, ctx: Broker, db: Db, sf: Salesforce):
    if lead_approvals.is_request_id(enquiry_id):
        return {"records": lead_approvals.history(_own_request(db, ctx, enquiry_id))}
    _own_enquiry(sf, ctx, enquiry_id)
    # Only the steps an admin hasn't hidden (Settings -> Statuses shown to brokers).
    return {"records": status_visibility.visible_history(sf.enquiry_status_history(enquiry_id), status_visibility.load(db))}


def _require_rera(db: Db, sf: Salesforce, ctx: Broker) -> None:
    """No transactions until RERA has approved the broker."""
    application = rera.blocking(db, sf, ctx.account_id)
    if application:
        raise HTTPException(403, f"You can submit leads once your RERA registration is approved (application {application}). "
                                 "Share your RERA number with Ambuja Neotia when you receive it.")


@router.get("/lead-form")
def lead_form_fields(ctx: Broker, db: Db, sf: Salesforce):
    """The fields the app shows on "create lead", in order. Admins manage them in the portal."""
    _require_rera(db, sf, ctx)  # told before they fill it in
    return {"fields": [f.model_dump(exclude={"enabled"}) for f in lead_form.load(db) if f.enabled]}


@router.post("/enquiries", status_code=201)
def create_enquiry(
    ctx: Broker,
    db: Db,
    sf: Salesforce,
    mailer: Annotated[EmailSender, Depends(get_email)],
    tasks: BackgroundTasks,
    body: Annotated[dict[str, Any], Body(description="Field values by form key: {\"fields\": {...}}")],
):
    """
    Submits a lead from the admin-defined lead form. It waits for an admin or one of the project's sales managers to
    approve it; only then is it created in Salesforce. A customer who is already registered (same mobile) can
    be submitted too: the reviewers then see every lead for that customer side by side, and pick which to keep. (With
    LEAD_LOCK_DAYS set, they're locked for that long after the newest lead: 409.) The broker isn't told who has the
    customer. A customer who has booked (any time) or has a site visit (Opportunity stage Site Visit or later), until the days admins set
    after it (Settings -> Lead rules), in any project, can't be submitted at all: 409. The broker's Salesforce Account Id is added here, never taken from the app.
    """
    _require_rera(db, sf, ctx)
    values = body.get("fields") if isinstance(body.get("fields"), dict) else body  # older apps send a flat object
    form = lead_form.load(db)
    # Only projects this broker can see (Salesforce's list, narrowed by the admin's per-project setting).
    projects = {p["Id"]: p for p in visible_to(db, sf.list_projects(), ctx.account_id)}
    sf_values, errors = lead_form.parse_submission(form, values, set(projects))
    if errors:
        raise HTTPException(422, " ".join(errors))

    by_key = {f.key: f for f in form}
    project_id = sf_values[by_key["project"].sfField]
    project = projects[project_id]
    mobile = sf_values[by_key["mobile"].sfField]

    partner = db.get(PartnerRecord, ctx.account_id)
    first, last = (sf_values.get(by_key[k].sfField) or None for k in ("first_name", "last_name"))
    refresh_customers(db, sf, {mobile})  # reviewers compare the site visits on the other leads
    history = lead_approvals.customer_leads(db, sf, mobile)
    # Booked any time, or a site visit coming up or recently done, in any project: nobody can bring this customer as a new lead.
    # The broker isn't told why, nor by whom.
    closed = lead_approvals.closed_to_new_leads(history, lead_rules.block_after_visit_days(db))
    if closed:
        _, until = closed
        again = f" You can submit them again from {until.astimezone(lead_approvals.IST).strftime('%d %b %Y')}." if until else ""
        raise HTTPException(409, f"This customer is already registered with Ambuja Neotia.{again}")
    locked = lead_approvals.lock(history)
    if locked:
        newest, until = locked
        again = f"You can submit them again from {until.astimezone(lead_approvals.IST).strftime('%d %b %Y')}."
        managers = [(m.name, m.email) for m in sales_managers.by_project(db).get(project_id, [])]
        if managers:
            tasks.add_task(lead_approvals.send_lock_alert, mailer, managers, broker=(partner.name if partner else None) or ctx.account_id,
                           customer=" ".join(str(x) for x in (first, last) if x), mobile=privacy.mask_mobile(mobile), project=project.get("Name"), until=until, history=history)
        own = newest["partnerId"] == ctx.account_id
        message = "You have already submitted this customer." if own else "This customer is already registered with Ambuja Neotia."
        # Returned, not raised: background tasks (the email) only run with a returned response.
        return JSONResponse({"message": f"{message} {again}"}, status_code=409, background=tasks)

    email_field = by_key.get("email")
    req = lead_approvals.create(
        db, partner_id=ctx.account_id, partner_name=partner.name if partner else None, project=project, values=sf_values,
        endpoint_keys=lead_form.endpoint_keys(form), customer=(first, last or ""), mobile=mobile,
        email=sf_values.get(email_field.sfField) if email_field else None,
    )
    linked = lead_approvals.customer_leads(db, sf, mobile, req=req)
    emails = lead_approvals.create_links(db, req)
    rows = lead_approvals.display_rows(db, req)
    db.commit()
    tasks.add_task(lead_approvals.send_review_emails, mailer, lead_approvals.customer_name(req), req.project_name, rows, linked, emails)
    return {"id": req.id, "success": True, "pendingApproval": True, "record": lead_approvals.as_enquiry(req)}


@router.get("/projects")
def list_projects(ctx: Broker, db: Db, sf: Salesforce):
    return {"records": with_media_all(db, visible_to(db, sf.list_projects(), ctx.account_id))}


@router.get("/projects/{project_id}")
def get_project(project_id: str, ctx: Broker, db: Db, sf: Salesforce):
    project = sf.get_project(project_id)
    # A project the admin hasn't opened to this broker looks the same as one that doesn't exist.
    if not project or not can_see(db, project, ctx.account_id):
        raise HTTPException(404, "Project not found")
    for f in project.get("Files") or []:
        if not f.get("DownloadUrl"):
            f["DownloadUrl"] = file_link(f["Id"], f.get("Title") or "file", f.get("FileExtension") or "")
    return project_content.with_content(db, with_media(project, media_by_project(db).get(project["Id"])))


def _file_page(title: str, message: str, status: int) -> HTMLResponse:
    """Opened in the broker's browser, so a readable page rather than JSON."""
    html = (
        f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title></head><body style=\"font-family:system-ui,sans-serif;max-width:480px;margin:48px auto;"
        f'padding:0 16px;color:#14293B"><h1 style="font-size:20px">{escape(title)}</h1><p>{escape(message)}</p></body></html>'
    )
    return HTMLResponse(html, status_code=status, headers={"Cache-Control": "no-store"})


def file_link(version_id: str, title: str, extension: str) -> str:
    """
    A link to download a project file through us: Salesforce's file download needs our Salesforce token, which
    never leaves the backend. Signed and short-lived, so the app can open it in a browser or share sheet.
    """
    settings = get_settings()
    name = f"{title}.{extension}" if extension else title
    expires = int(time.time()) + settings.file_link_minutes * 60
    query = urlencode({"name": name, "exp": expires, "sig": file_link_signature(version_id, name, expires)})
    return f"{settings.public_base_url}/files/{version_id}?{query}"


@router.get("/files/{version_id}")
def download_file(version_id: str, sf: Salesforce, name: str = "file", exp: int = 0, sig: str = ""):
    """A project file, streamed from Salesforce. Only links we signed (see file_link) work, until they expire."""
    if exp < time.time() or not hmac.compare_digest(file_link_signature(version_id, name, exp), sig):
        return _file_page("Link expired", "This link has expired. Open the project in the app again to get a new one.", 403)
    try:
        content, content_type = sf.download_file(version_id)
    except SalesforceError as e:
        log.error("Project file %s couldn't be downloaded from Salesforce: %s", version_id, e)
        return _file_page("File not available", "This file can't be opened right now. Please try again later.", 502)
    guessed = mimetypes.guess_type(name)[0]
    # Salesforce answers "application/octetstream" for images: use the file's extension instead.
    if "octet" in content_type and guessed:
        content_type = guessed
    # Images and PDFs open in the browser; anything else downloads.
    inline = content_type.startswith(("image/", "application/pdf"))
    disposition = f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(name)}"
    return Response(content, media_type=content_type, headers={"Content-Disposition": disposition, "Cache-Control": "private, max-age=300"})
