"""Admin portal endpoints. Only admin sessions get in; broker tokens are rejected."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from app.config import get_settings
from app.db import as_utc, utcnow
from app.deps import Admin, Db, Head, Reviewer, Salesforce
from app.lead_refresh import refresh_customers
from app.metrics import broker_stats, monthly, pipeline
from app.models import ADMIN, HEAD, SALES_MANAGER, STAFF, AdminUser, AuditLog, AuthSession, ProjectContent
from app.email_settings import get_email
from app.notify import EmailSender, PushSender, get_push
from app.project_access import Access, access_by_project, broker_json, brokers_given, set_access
from app.project_media import MediaError, as_json as media_json, media_by_project, remove_image, save_image, set_show_salesforce_docs, set_videos
from app.ratelimit import admin_login_limit
from app import account_deletion, account_form, broker_documents, brokerage, lead_approvals, metrics, org_scope, privacy, project_content, registrations, rera, reviews, sales_managers
from app.reviews import NotPending, decide, get_record
from app.salesforce.base import ACTIVE, APPROVED, PENDING, Record, SalesforceNotConnected
from app.security import hash_password, new_token, verify_password

# Portal passwords (admins and sales managers).
PORTAL_MIN_PASSWORD = 8

router = APIRouter(prefix="/admin", tags=["Admin"])

DATE = r"^\d{4}-\d{2}-\d{2}$"
DateParam = Annotated[str | None, Query(pattern=DATE)]
FromParam = Annotated[str | None, Query(alias="from", pattern=DATE)]
StatusParam = Literal["Active", "Pending Approval", "Approved", "Inactive", "Rejected"]


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


@router.post("/auth/login", dependencies=[Depends(admin_login_limit)])
def login(body: LoginIn, db: Db):
    settings = get_settings()
    admin = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == body.email.strip().lower()))
    if admin and admin.locked_until and as_utc(admin.locked_until) > utcnow():
        raise HTTPException(423, "Too many failed attempts. Try again in a few minutes.")

    # Same message for an unknown email and a wrong password. Sales managers and HODs can sign in once an admin has set them a password.
    if (
        not verify_password(body.password, admin.password_hash if admin else None)
        or not admin
        or not admin.is_active
        or admin.role not in STAFF
    ):
        if admin:
            admin.failed_logins += 1
            if admin.failed_logins >= settings.admin_max_failed_logins:
                admin.locked_until = utcnow() + timedelta(minutes=settings.admin_lockout_minutes)
                admin.failed_logins = 0
            db.commit()
        raise HTTPException(401, "Incorrect email or password.")

    admin.failed_logins = 0
    admin.locked_until = None
    token, token_hash = new_token()
    db.add(
        AuthSession(
            token_hash=token_hash,
            kind="admin",
            admin_id=admin.id,
            expires_at=utcnow() + timedelta(hours=settings.admin_session_hours),
        )
    )
    db.commit()
    return {"token": token, "user": _portal_user(admin)}


def _portal_user(user: AdminUser) -> dict:
    return {"Id": str(user.id), "Name": user.name, "Email": user.email, "Role": user.role}


@router.get("/auth/me")
def me(ctx: Reviewer):
    return _portal_user(ctx.admin)


@router.post("/auth/logout", status_code=204)
def logout(ctx: Reviewer, db: Db):
    ctx.session.revoked_at = utcnow()
    db.commit()


class ChangePasswordIn(BaseModel):
    currentPassword: str = Field(max_length=200)
    newPassword: str = Field(min_length=PORTAL_MIN_PASSWORD, max_length=200)


@router.post("/auth/password", status_code=204)
def change_password(body: ChangePasswordIn, ctx: Reviewer, db: Db):
    """Any portal user changes their own password; their other sessions are signed out."""
    user = ctx.admin
    if not verify_password(body.currentPassword, user.password_hash):
        raise HTTPException(400, "Your current password is incorrect.")
    if body.newPassword == body.currentPassword:
        raise HTTPException(400, "Choose a password different from your current one.")
    user.password_hash = hash_password(body.newPassword)
    revoke_portal_sessions(db, user.id, keep=ctx.session.id)
    db.add(AuditLog(admin_id=user.id, action="password_change", detail=user.email))
    db.commit()


def revoke_portal_sessions(db: Db, user_id: int, keep: int | None = None) -> None:
    """Signs a portal user out everywhere (except the session `keep`). Caller commits."""
    q = update(AuthSession).where(AuthSession.kind == "admin", AuthSession.admin_id == user_id, AuthSession.revoked_at.is_(None))
    if keep is not None:
        q = q.where(AuthSession.id != keep)
    db.execute(q.values(revoked_at=utcnow()))


def _with_stats(partner: Record, enquiries: list[Record]) -> Record:
    mine = [e for e in enquiries if e.get("Channel_Partner__c") == partner["Id"]]
    return {**partner, "stats": broker_stats(mine)}


def _mark_deleted(db: Db, rows: list[Record], only: bool = False) -> list[Record]:
    """Adds `deletedAt` to brokers who deleted their account in the app. `only`: just those."""
    when = account_deletion.deleted_at(db, [r["Id"] for r in rows if r.get("Id")])
    rows = [{**r, "deletedAt": when[r["Id"]].isoformat() if r.get("Id") in when else None} for r in rows]
    return [r for r in rows if r["deletedAt"]] if only else rows


def _enquiries_if_connected(sf: Salesforce, **filters) -> list[Record]:
    """Broker lists and approvals must keep working while enquiries aren't connected; stats show zero."""
    try:
        return sf.list_enquiries(**filters)
    except SalesforceNotConnected:
        return []


# Projects chosen in the portal, comma separated (Salesforce IDs have no commas).
ProjectsParam = Annotated[str | None, Query(max_length=4000, pattern=r"^[A-Za-z0-9,]*$")]


def _scope(db: Db, user: AdminUser, projects: str | None) -> set[str] | None:
    """The projects to count: those chosen, within the user's own (HODs and sales managers can't widen theirs). None = all."""
    mine = sales_managers.project_ids(db, user)
    chosen = {p for p in (projects or "").split(",") if p}
    if not chosen:
        return mine
    return chosen if mine is None else mine & chosen


@router.get("/overview")
def overview(ctx: Reviewer, db: Db, sf: Salesforce, from_: FromParam = None, projects: ProjectsParam = None):
    """HODs and sales managers: their projects, and the brokers with leads in them. `projects` narrows it to some projects."""
    mine = sales_managers.project_ids(db, ctx.admin)
    scope = _scope(db, ctx.admin, projects)
    partners = sf.list_partners()
    waiting = 0 if ctx.admin.role == SALES_MANAGER else len(registrations.list_open(db, status=PENDING))
    try:
        enquiries, connected = sf.list_enquiries(created_from=from_), True
    except SalesforceNotConnected:
        enquiries, connected = [], False
    in_salesforce = sum(1 for p in partners if p["Partner_Status__c"] == PENDING) if mine is None else 0  # admins decide those
    if scope is not None:
        known = sales_managers.broker_ids(db, _enquiries_if_connected(sf), scope)
        partners = [p for p in partners if p["Id"] in known]
        enquiries = sales_managers.leads_in(enquiries, scope)
    totals = broker_stats(enquiries)
    ranked = sorted(
        (b for b in (_with_stats(p, enquiries) for p in partners) if b["stats"]["enquiries"]),
        key=lambda b: (b["stats"]["bookings"], b["stats"]["enquiries"]),
        reverse=True,
    )
    by_project = []
    for project in sf.list_projects():
        if scope is not None and project["Id"] not in scope:
            continue
        s = broker_stats([e for e in enquiries if e.get("Project__c") == project["Id"]])
        by_project.append(
            {
                "projectId": project["Id"],
                "projectName": project["Name"],
                "enquiries": s["enquiries"],
                "siteVisits": s["siteVisits"],
                "bookings": s["bookings"],
                "booked": s["booked"],
            }
        )
    return {
        "enquiriesConnected": connected,
        "activeBrokers": sum(1 for p in partners if p["Partner_Status__c"] == ACTIVE),
        "pendingApprovals": waiting + in_salesforce,
        "enquiries": totals["enquiries"],
        "siteVisits": totals["siteVisits"],
        "visitsConfirmed": totals["visitsConfirmed"],
        "visitsDone": totals["visitsDone"],
        "bookings": totals["bookings"],
        "booked": totals["booked"],
        "pipeline": pipeline(enquiries),
        "monthly": monthly(enquiries, from_),
        "topBrokers": ranked[:5],
        "byProject": sorted(by_project, key=lambda p: p["enquiries"], reverse=True),
    }


def _registration_view(db: Db, reg: registrations.Registration, partner: Record | None = None, enquiries: list[Record] | None = None) -> Record:
    """A broker who registered in the app, with the documents to check their numbers against."""
    return {
        **_with_stats(partner or registrations.as_partner(reg), enquiries or []),
        "documents": broker_documents.for_review(db, reg, account_form.load(db)),
        "reraPending": bool(rera.application_waiting(reg)),
    }


@router.get("/brokers")
def list_brokers(
    ctx: Reviewer,
    db: Db,
    sf: Salesforce,
    search: str | None = None,
    status: StatusParam | None = None,
    from_: FromParam = None,
    projects: ProjectsParam = None,
    deleted: Annotated[bool, Query(description="Only brokers who deleted their account in the app")] = False,
):
    mine = sales_managers.project_ids(db, ctx.admin)
    scope = _scope(db, ctx.admin, projects)
    if scope is not None:
        # HODs: registrations being worked on (they have no project yet), and the brokers with leads in their projects.
        # Sales managers: only those brokers. Admins who chose projects: those projects' brokers.
        local = [_registration_view(db, r) for r in registrations.list_open(db, status=status, search=search)] if ctx.admin.role == HEAD else []
        leads = _enquiries_if_connected(sf)
        known = sales_managers.broker_ids(db, leads, scope)
        if ctx.admin.role == HEAD:
            known |= brokers_given(db, scope)  # also before their first lead, to change their projects
        partners = [p for p in sf.list_partners(status=status, search=search) if p["Id"] in known and p["Partner_Status__c"] != PENDING]
        shown = [e for e in sales_managers.leads_in(leads, scope) if not from_ or e["CreatedDate"][:10] >= from_]
        return {"records": _mark_deleted(db, local + [_with_stats(p, shown) for p in partners], deleted)}
    # Registrations not yet in Salesforce (pending, or approved but the Salesforce post failed) come first.
    local = [_registration_view(db, r) for r in registrations.list_open(db, status=status, search=search)]
    partners = sf.list_partners(status=status, search=search)
    enquiries = _enquiries_if_connected(sf, created_from=from_)
    return {"records": _mark_deleted(db, local + [_with_stats(p, enquiries) for p in partners], deleted)}


def _may_see_broker(db: Db, sf: Salesforce, user: AdminUser, reg: registrations.Registration | None, account_id: str) -> bool:
    mine = sales_managers.project_ids(db, user)
    if mine is None or sales_managers.may_see_registration(user, reg):
        return True
    if user.role == HEAD and account_id in brokers_given(db, mine):
        return True
    return account_id in sales_managers.broker_ids(db, _enquiries_if_connected(sf), mine)


@router.get("/brokers/{account_id}")
def get_broker(account_id: str, ctx: Reviewer, db: Db, sf: Salesforce):
    reg = rera.registration_for(db, account_id)
    if not _may_see_broker(db, sf, ctx.admin, reg, account_id):
        raise HTTPException(404, "Broker not found")
    if reg and reg.id == account_id:
        return _registration_view(db, reg)
    partner = sf.get_partner(account_id)
    if not partner:
        raise HTTPException(404, "Broker not found")
    enquiries = sales_managers.leads_in(_enquiries_if_connected(sf, partner_id=account_id), sales_managers.project_ids(db, ctx.admin))
    view = _registration_view(db, reg, partner, enquiries) if reg else _with_stats(partner, enquiries)
    [view] = _mark_deleted(db, [view])
    return {**view, "projectAccess": _broker_projects(db, sf, ctx.admin, account_id)}


@router.post("/brokers/{account_id}/restore")
def restore_broker(account_id: str, ctx: Admin, db: Db, tasks: BackgroundTasks, mailer: Annotated[EmailSender, Depends(get_email)]):
    """Admins only: a broker who deleted their account in the app can use it again (log in with a code). Emails them."""
    record = account_deletion.restore(db, account_id, ctx.admin)
    if not record:
        raise HTTPException(409, "This account isn't deleted.")
    db.commit()
    tasks.add_task(account_deletion.notify_restored, mailer, name=record.name, email=record.email)
    return {"id": account_id, "deletedAt": None}


def _broker_projects(db: Db, sf: Salesforce, user: AdminUser, account_id: str) -> dict:
    """What the broker sees, of the projects this user may know about."""
    mine = sales_managers.project_ids(db, user)
    return broker_json(db, [p for p in sf.list_projects() if mine is None or p["Id"] in mine], account_id)


class BrokerProjectsIn(BaseModel):
    """`all`: every project, also ones added later (admins only). Otherwise exactly `projectIds`."""

    all: bool = False
    projectIds: list[str] = Field(default_factory=list, max_length=500)


def _give_projects(db: Db, sf: Salesforce, user: AdminUser, account_id: str, body: BrokerProjectsIn, new: bool) -> None:
    try:
        reviews.give_projects(db, sf, user, account_id, None if body.all else set(body.projectIds), new=new)
    except reviews.BadProjects as e:
        raise HTTPException(400, str(e)) from None


@router.put("/brokers/{account_id}/projects")
def update_broker_projects(account_id: str, body: BrokerProjectsIn, ctx: Head, db: Db, sf: Salesforce):
    """Which projects the broker sees in the app and can submit leads for. An HOD changes only their own projects;
    the broker's other ones stay."""
    reg = rera.registration_for(db, account_id)
    if not _may_see_broker(db, sf, ctx.admin, reg, account_id) or not get_record(db, sf, account_id):
        raise HTTPException(404, "Broker not found")
    _give_projects(db, sf, ctx.admin, account_id, body, new=False)
    db.commit()
    return _broker_projects(db, sf, ctx.admin, account_id)


@router.get("/documents/{document_id}")
def open_document(document_id: int, ctx: Reviewer, db: Db, sf: Salesforce):
    doc = broker_documents.get(db, document_id)
    reg = registrations.get(db, doc.registration_id) if doc and doc.registration_id else None
    if not doc or not reg or not _may_see_broker(db, sf, ctx.admin, reg, reg.sf_account_id or reg.id):
        raise HTTPException(404, "Document not found")
    return broker_documents.as_response(doc)


@router.get("/rera-pending")
def list_rera_pending(ctx: Head, db: Db):
    """Approved brokers who can't submit leads yet: they only gave a RERA application number."""
    return {"records": [{**_registration_view(db, r), "Id": r.sf_account_id or r.id} for r in rera.waiting_list(db)]}


class ReraIn(BaseModel):
    reraNo: str = Field(min_length=3, max_length=255)


@router.post("/brokers/{account_id}/rera")
def record_rera_number(account_id: str, body: ReraIn, ctx: Head, db: Db, push: Annotated[PushSender, Depends(get_push)]):
    """RERA approved the broker: records the number, and they can submit leads. Salesforce has no endpoint to update an
    account, so the number has to be entered there too."""
    reg = rera.registration_for(db, account_id)
    if not reg or reg.status != APPROVED or not rera.application_waiting(reg):
        raise HTTPException(409, "This broker isn't waiting for a RERA number.")
    number = body.reraNo.strip()
    if len(number) < 3:
        raise HTTPException(422, "Enter the RERA number.")
    rera.record_number(db, push, reg, number, ctx.admin)
    db.commit()
    return {"id": account_id, "reraNo": number}


@router.post("/brokers/{account_id}/sync")
def retry_sync(account_id: str, ctx: Head, db: Db, sf: Salesforce, push: Annotated[PushSender, Depends(get_push)]):
    """Retries creating an approved registration in Salesforce after the first attempt failed."""
    reg = registrations.get(db, account_id)
    if not reg:
        raise HTTPException(404, "Registration not found")
    if reg.status != APPROVED or reg.sf_account_id:
        raise HTTPException(409, "This registration doesn't need syncing.")
    partner = registrations.push_to_salesforce(db, sf, push, reg)
    db.commit()
    if not partner:
        raise HTTPException(502, f"Salesforce didn't accept the account: {reg.sync_error}")
    return {"id": account_id, "salesforceId": partner["Id"], "status": partner["Partner_Status__c"]}


def _pending_partner(db: Db, sf: Salesforce, account_id: str) -> Record:
    partner = get_record(db, sf, account_id)
    if not partner:
        raise HTTPException(404, "Broker not found")
    if partner["Partner_Status__c"] != PENDING:
        raise HTTPException(409, "This registration is no longer pending.")
    return partner


def _check_hod_may_decide(ctx, account_id: str) -> None:
    if ctx.admin.role != ADMIN and not registrations.is_registration_id(account_id):
        raise HTTPException(403, "HODs decide registrations from the app only. An admin decides this one.")


def _via(ctx) -> str:
    return {HEAD: "HOD portal", SALES_MANAGER: "sales manager portal"}.get(ctx.admin.role, "admin portal")


@router.post("/brokers/{account_id}/approve")
def approve(
    account_id: str,
    body: BrokerProjectsIn,
    ctx: Head,
    db: Db,
    sf: Salesforce,
    push: Annotated[PushSender, Depends(get_push)],
):
    """An HOD's or admin's approval creates the account in Salesforce. `body`: the projects the broker gets."""
    _check_hod_may_decide(ctx, account_id)
    _pending_partner(db, sf, account_id)
    _give_projects(db, sf, ctx.admin, account_id, body, new=True)

    try:
        partner = decide(db, sf, push, account_id, True, actor=ctx.admin, via=_via(ctx))
    except NotPending:
        raise HTTPException(409, "This registration is no longer pending.") from None
    db.commit()
    out = {"id": account_id, "status": partner["Partner_Status__c"]}
    if partner.get("syncError"):
        out["syncError"] = partner["syncError"]  # approved, but Salesforce didn't take it: retry from Approvals
    elif partner["Id"] != account_id:
        out["salesforceId"] = partner["Id"]
    return out


class RejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/brokers/{account_id}/reject")
def reject(account_id: str, body: RejectIn, ctx: Head, db: Db, sf: Salesforce, push: Annotated[PushSender, Depends(get_push)]):
    _check_hod_may_decide(ctx, account_id)
    _pending_partner(db, sf, account_id)
    try:
        partner = decide(db, sf, push, account_id, False, actor=ctx.admin, reason=body.reason.strip(), via=_via(ctx))
    except NotPending:
        raise HTTPException(409, "This registration is no longer pending.") from None
    db.commit()
    return {"id": account_id, "status": partner["Partner_Status__c"]}


@router.get("/enquiries")
def list_enquiries(
    ctx: Reviewer,
    db: Db,
    sf: Salesforce,
    search: str | None = None,
    status: str | None = None,
    brokerId: str | None = None,
    projectId: str | None = None,
    from_: FromParam = None,
    to: DateParam = None,
    # The dashboard's derived figures, which aren't statuses: visit coming up, visit done, booked.
    stage: Annotated[str | None, Query(pattern="^(visit_confirmed|visit_done|booked)$")] = None,
    projects: ProjectsParam = None,
):
    records = sf.list_enquiries(
        partner_id=brokerId,
        status=status,
        project_id=projectId,
        created_from=from_,
        created_to=to,
        search=search,
    )
    records = sales_managers.leads_in(records, _scope(db, ctx.admin, projects))
    if stage == "booked":
        records = [e for e in records if metrics.is_booked(e)]
    elif stage:
        now = datetime.now(UTC)
        want = stage.removeprefix("visit_")
        records = [e for e in records if metrics.visit_stage(e, now) == want]
    phones = privacy.phone_fields(db)  # reviewers never see a customer's full number
    return {"records": [privacy.masked_lead(e, phones) for e in sorted(records, key=lambda e: e["CreatedDate"], reverse=True)]}


@router.get("/projects")
def list_projects(ctx: Reviewer, db: Db, sf: Salesforce):
    """Projects Salesforce makes available to the app (an HOD's or sales manager's own), with who can see each one and its media."""
    mine = sales_managers.project_ids(db, ctx.admin)
    access = access_by_project(db)
    media = media_by_project(db)
    managers = sales_managers.by_project(db)
    terms = brokerage.all_terms(db)
    return {
        "records": [
            {
                "Id": p["Id"],
                "Name": p["Name"],
                "Location__c": p.get("Location__c"),
                "Project_Type__c": p.get("Project_Type__c"),
                "access": access.get(p["Id"], Access()).as_json(),
                "media": {
                    **media_json(media.get(p["Id"])),
                    "salesforceImageUrl": p.get("Cover_Image_URL__c"),
                    # What Salesforce has for the project, shown to brokers only when showSalesforceDocs is on.
                    "salesforceDocuments": len(p.get("Documents") or []) + len(p.get("Files") or []),
                },
                # The project's HODs and sales managers.
                "salesManagers": [sales_managers.as_json(m) for m in managers.get(p["Id"], [])],
                # Not for sales managers: brokerage is the HODs' and admins'.
                "brokerage": None if ctx.admin.role == SALES_MANAGER else brokerage.terms_json(terms.get(p["Id"])),
            }
            for p in sf.list_projects()
            if mine is None or p["Id"] in mine
        ]
    }


def _project_or_404(sf: Salesforce, project_id: str) -> Record:
    project = sf.get_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found, or Salesforce no longer shows it in the app.")
    return project


def _my_project(db: Db, sf: Salesforce, ctx: Reviewer, project_id: str) -> Record:
    """A project this user may change the content of: any for admins, their own for HODs and sales managers."""
    if not sales_managers.has_project(db, ctx.admin, project_id):
        raise HTTPException(404, "Project not found, or it isn't one of yours.")
    return _project_or_404(sf, project_id)


def _media_response(db: Db, project: Record) -> dict:
    return {"Id": project["Id"], "media": media_json(media_by_project(db).get(project["Id"]))}


MediaKind = Literal["icon", "cover"]


@router.put("/projects/{project_id}/media/{kind}")
async def upload_project_image(project_id: str, kind: MediaKind, ctx: Reviewer, db: Db, sf: Salesforce, file: UploadFile = File(...)):
    """Uploads the project's icon (logo) or cover image: PNG, JPG or WebP."""
    project = _my_project(db, sf, ctx, project_id)
    limit = (get_settings().media_icon_max_kb if kind == "icon" else get_settings().media_cover_max_kb) * 1024
    data = await file.read(limit + 1)  # never read more than the limit
    try:
        save_image(db, project, kind, data, ctx.admin)
    except MediaError as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    return _media_response(db, project)


@router.delete("/projects/{project_id}/media/{kind}")
def delete_project_image(project_id: str, kind: MediaKind, ctx: Reviewer, db: Db, sf: Salesforce):
    project = _my_project(db, sf, ctx, project_id)
    remove_image(db, project, kind, ctx.admin)
    db.commit()
    return _media_response(db, project)


class VideoIn(BaseModel):
    id: str | None = Field(default=None, max_length=40)
    title: str = Field(max_length=200)
    url: str = Field(max_length=1000)


class VideosIn(BaseModel):
    videos: list[VideoIn] = Field(default_factory=list, max_length=50)


@router.put("/projects/{project_id}/videos")
def update_project_videos(project_id: str, body: VideosIn, ctx: Reviewer, db: Db, sf: Salesforce):
    """Replaces the project's video links (YouTube, Vimeo, ...), in order."""
    project = _my_project(db, sf, ctx, project_id)
    try:
        set_videos(db, project, [v.model_dump() for v in body.videos], ctx.admin)
    except MediaError as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    return _media_response(db, project)


class SalesforceDocsIn(BaseModel):
    show: bool


@router.put("/projects/{project_id}/salesforce-documents")
def update_salesforce_documents(project_id: str, body: SalesforceDocsIn, ctx: Head, db: Db, sf: Salesforce):
    """Whether brokers see the documents and files Salesforce holds for this project (off by default)."""
    project = _my_project(db, sf, ctx, project_id)
    set_show_salesforce_docs(db, project, body.show, ctx.admin)
    db.commit()
    return _media_response(db, project)


ContentKind = Literal["scheme", "photo", "document", "video"]


@router.get("/projects/{project_id}/content")
def list_project_content(project_id: str, ctx: Reviewer, db: Db, sf: Salesforce):
    """Schemes, photos, documents and videos uploaded for the project, newest first (expired schemes too)."""
    _my_project(db, sf, ctx, project_id)
    return {"records": [project_content.as_json(db, i) for i in project_content.for_project(db, project_id)]}


@router.post("/projects/{project_id}/content", status_code=201)
def add_project_content(
    project_id: str, ctx: Reviewer, db: Db, sf: Salesforce,
    kind: Annotated[ContentKind, Form()],
    title: Annotated[str, Form(max_length=150)] = "",
    description: Annotated[str, Form(max_length=2000)] = "",
    validUntil: Annotated[str, Form(max_length=10)] = "",
    file: UploadFile | None = File(default=None),
):
    """Brokers who can see the project see it straight away. A scheme can be text only; the rest need a file."""
    project = _my_project(db, sf, ctx, project_id)
    try:
        item = project_content.add(
            db, project, ctx.admin, kind=kind, title=title, description=description, valid_until=validUntil,
            file=file.file if file else None, filename=(file.filename if file else None) or "", size=(file.size if file else None) or 0,
        )
    except MediaError as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    return project_content.as_json(db, item)


@router.delete("/projects/{project_id}/content/{content_id}", status_code=204)
def delete_project_content(project_id: str, content_id: str, ctx: Reviewer, db: Db, sf: Salesforce):
    project = _my_project(db, sf, ctx, project_id)
    item = db.get(ProjectContent, content_id)
    if not item or item.sf_project_id != project["Id"]:
        raise HTTPException(404, "Already removed.")
    name = project_content.remove(db, project, item, ctx.admin)
    db.commit()
    project_content.delete_file(name)


class ProjectAccessIn(BaseModel):
    restricted: bool
    brokerIds: list[Annotated[str, Field(pattern=r"^[a-zA-Z0-9]{1,18}$")]] = Field(default_factory=list, max_length=5000)


@router.get("/broker-options")
def list_broker_options(ctx: Head, sf: Salesforce):
    """Every broker's name and contact, to choose who sees a project (an HOD's /brokers only has those with leads there)."""
    keys = ("Id", "Name", "CP_Mobile__c", "CP_Email__c", "Partner_Status__c")
    return {"records": [{k: p.get(k) for k in keys} for p in sf.list_partners()]}


@router.put("/projects/{project_id}/access")
def update_project_access(project_id: str, body: ProjectAccessIn, ctx: Head, db: Db, sf: Salesforce):
    """restricted=false: every broker sees the project. restricted=true: only brokerIds (none = hidden from all)."""
    project = _my_project(db, sf, ctx, project_id)
    wanted = set(body.brokerIds) if body.restricted else set()
    if wanted:
        known = {p["Id"] for p in sf.list_partners()}
        # Approved ones Salesforce hasn't taken yet may be among them.
        unknown = {b for b in wanted - known if not registrations.get(db, b)}
        if unknown:
            raise HTTPException(400, f"{len(unknown)} selected broker(s) were not found in Salesforce.")
    access = set_access(db, project, body.restricted, wanted, ctx.admin)
    db.commit()
    return {"Id": project["Id"], "access": access.as_json()}


class SalesManagersIn(BaseModel):
    managerIds: list[int] = Field(default_factory=list, max_length=100)


@router.put("/projects/{project_id}/sales-managers")
def update_sales_managers(project_id: str, body: SalesManagersIn, ctx: Admin, db: Db, sf: Salesforce):
    """Replaces the project's HODs and sales managers (none = admins only). The portal does this per person instead, under
    Settings -> Users. Leads already waiting show up in the portal for a new one, without an email."""
    project = _my_project(db, sf, ctx, project_id)
    try:
        managers = sales_managers.set_for_project(db, project, set(body.managerIds), ctx.admin)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    return {"Id": project["Id"], "salesManagers": [sales_managers.as_json(m) for m in managers]}


@router.get("/lead-requests")
def list_lead_requests(ctx: Reviewer, db: Db, sf: Salesforce, status: Annotated[str, Query(pattern="^(Pending|Approved|Rejected)?$")] = "Pending"):
    """Leads waiting for approval (duplicates flagged, with the customer's history) or decided. `status` empty = all.
    HODs and sales managers get those of their projects."""
    org = org_scope.partner_ids(sf)
    requests = [r for r in lead_approvals.list_requests(db, status or None, org) if lead_approvals.may_review(db, ctx.admin, r)]
    waiting = {r.mobile for r in requests if r.status == lead_approvals.PENDING}
    refresh_customers(db, sf, waiting)
    leads = sf.list_enquiries() if waiting else []

    def linked(r) -> list[dict] | None:
        if r.status != lead_approvals.PENDING:
            return None
        items = lead_approvals.customer_leads(db, sf, r.mobile, leads, r)
        for d in items:
            # Waiting ones in a project this reviewer doesn't cover are shown, but not theirs to decide.
            d["canDecide"] = d["kind"] == "request" and d["active"] and lead_approvals.may_review(db, ctx.admin, lead_approvals.get(db, d["id"]))
        return items

    return {"records": [lead_approvals.admin_record(db, r, linked(r)) for r in requests]}


def _request_or_404(db: Db, ctx: Reviewer, request_id: str):
    req = lead_approvals.get(db, request_id)
    if not req or not lead_approvals.may_review(db, ctx.admin, req):
        raise HTTPException(404, "Lead request not found")
    return req


class ApproveLeadIn(BaseModel):
    acceptDuplicate: bool = False
    # Another site visit date, suggested to the broker.
    visitDate: str | None = Field(default=None, max_length=10)
    # Picked over the customer's other leads: reject the others still waiting (those this reviewer may decide).
    rejectOthers: bool = False


class RejectLeadIn(RejectIn):
    # The customer's existing lead stays: reject every one waiting. `keptLeadId` goes into the audit log.
    rejectOthers: bool = False
    keptLeadId: str | None = Field(default=None, max_length=18)


@router.post("/lead-requests/{request_id}/approve")
def approve_lead_request(
    request_id: str, ctx: Reviewer, db: Db, sf: Salesforce, push: Annotated[PushSender, Depends(get_push)], body: ApproveLeadIn | None = None,
):
    """Creates the lead in Salesforce. A duplicate needs acceptDuplicate: true (409 otherwise)."""
    req = _request_or_404(db, ctx, request_id)
    try:
        lead_approvals.decide(db, sf, push, req, True, by=ctx.admin.name, admin_id=ctx.admin.id, reason=None, via=_via(ctx),
                              accept_duplicate=bool(body and body.acceptDuplicate), visit_date=body.visitDate if body else None)
    except lead_approvals.NotPending:
        raise HTTPException(409, f"This lead was already {req.status.lower()}.") from None
    except lead_approvals.BadVisitDate as e:
        raise HTTPException(422, str(e)) from None
    except lead_approvals.IsDuplicate:
        db.commit()
        raise HTTPException(409, "This customer is already registered. Check the history, then approve it as a duplicate or reject it.") from None
    except lead_approvals.NotSynced as e:
        db.commit()
        raise HTTPException(502, f"Salesforce didn't accept the lead: {e}") from None
    db.commit()  # it's in Salesforce: kept even if rejecting the others fails
    others = _reject_others(db, sf, push, ctx, req, _via(ctx)) if body and body.rejectOthers else 0
    return {"record": lead_approvals.admin_record(db, req), "othersRejected": others}


def _reject_others(db: Db, sf: Salesforce, push: PushSender, ctx: Reviewer, req, via: str) -> int:
    count = lead_approvals.reject_others(db, sf, push, req, lambda r: lead_approvals.may_review(db, ctx.admin, r),
                                         by=ctx.admin.name, admin_id=ctx.admin.id, via=via)
    db.commit()
    return count


@router.post("/lead-requests/{request_id}/reject")
def reject_lead_request(request_id: str, body: RejectLeadIn, ctx: Reviewer, db: Db, sf: Salesforce, push: Annotated[PushSender, Depends(get_push)]):
    req = _request_or_404(db, ctx, request_id)
    via = _via(ctx) + (f", kept {body.keptLeadId}" if body.keptLeadId else "")
    try:
        lead_approvals.decide(db, sf, push, req, False, by=ctx.admin.name, admin_id=ctx.admin.id, reason=body.reason.strip(), via=via)
    except lead_approvals.NotPending:
        raise HTTPException(409, f"This lead was already {req.status.lower()}.") from None
    db.commit()
    others = _reject_others(db, sf, push, ctx, req, via) if body.rejectOthers else 0
    return {"record": lead_approvals.admin_record(db, req), "othersRejected": others}
