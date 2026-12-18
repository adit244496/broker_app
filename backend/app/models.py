"""Tables owned by this backend. Broker and enquiry data itself stays in Salesforce."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, LargeBinary, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, utcnow


ADMIN = "admin"
HEAD = "head"  # HOD: an admin limited to their projects
SALES_MANAGER = "hod"  # its value in the database from when sales managers were called HODs; not today's HOD (HEAD)
PROJECT_ROLES = (HEAD, SALES_MANAGER)  # limited to the projects an admin gives them
STAFF = (ADMIN, *PROJECT_ROLES)


class AdminUser(Base):
    """
    Staff. "admin" runs the portal. HODs (HEAD) and sales managers (SALES_MANAGER) work on their projects only, see
    app/sales_managers.py: from the email links, or in the portal once an admin has set a password for them (empty
    password_hash = email links only).
    """

    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(10), default=ADMIN, server_default=ADMIN)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuthSession(Base):
    """A login token. Only its SHA-256 hash is stored, so a database leak can't be replayed."""

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(10))  # "broker" | "admin"
    admin_id: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"))
    sf_account_id: Mapped[str | None] = mapped_column(String(18), index=True)
    # How a broker logged in: "otp" (proved they own the mobile or email) or "password".
    method: Mapped[str | None] = mapped_column(String(10))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OtpCode(Base):
    """
    A login code, keyed by where it was sent: a 10-digit mobile (SMS) or a lower-case email. The column
    keeps its original name, "email", so existing databases need no migration.
    """

    __tablename__ = "otp_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    recipient: Mapped[str] = mapped_column("email", String(254), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SmsMessage(Base):
    """A login (or test) SMS or WhatsApp message and what became of it (app/sms_delivery.py). Neither the text nor the full number is kept."""

    __tablename__ = "sms_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(10), default="sms", server_default="sms")  # sms | whatsapp
    external_id: Mapped[str | None] = mapped_column(String(80), index=True)  # Gupshup's "<transaction>-<message>" id
    purpose: Mapped[str] = mapped_column(String(10))  # login | test
    mobile_end: Mapped[str] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(10))  # accepted | refused | sent | delivered | read | failed | unknown
    cause: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PartnerRecord(Base):
    """
    Our copy of a Channel Partner's onboarding state: what Salesforce last told us, plus the
    push token, which only we hold. Salesforce remains the source of truth for the account.
    """

    __tablename__ = "partners"

    sf_account_id: Mapped[str] = mapped_column(String(18), primary_key=True)
    # Not unique: Salesforce has a few accounts sharing a mobile or email.
    mobile: Mapped[str] = mapped_column(String(10), index=True)
    email: Mapped[str | None] = mapped_column(String(254), index=True)
    name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(30))
    added_in_salesforce: Mapped[bool] = mapped_column(Boolean, default=False)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    push_token: Mapped[str | None] = mapped_column(String(255))
    account_ready_push_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The broker deleted their account in the app (app/account_deletion.py): they can't log in to it again.
    deletion_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BrokerCredential(Base):
    """A broker's optional password, set after logging in with a code."""

    __tablename__ = "broker_credentials"

    sf_account_id: Mapped[str] = mapped_column(String(18), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AppSetting(Base):
    """Settings admins change from the portal (e.g. the SMTP account), stored as JSON by key."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ReviewLink(Base):
    """
    An Approve/Deny link emailed to one reviewer (HOD or admin) for one registration. Only the token's hash is
    stored; it works once and expires. The first decision retires every open link for the registration.
    """

    __tablename__ = "review_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    sf_account_id: Mapped[str] = mapped_column(String(18), index=True)
    hod_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"))  # the reviewer: an HOD or an admin
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    admin_id: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"))
    action: Mapped[str] = mapped_column(String(50))
    sf_account_id: Mapped[str | None] = mapped_column(String(18), index=True)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProjectAccess(Base):
    """
    Which brokers see a Salesforce project, set by an admin. No row (or restricted=False) = every broker.
    Salesforce still decides which projects exist for the app at all (its projects endpoint).
    """

    __tablename__ = "project_access"

    sf_project_id: Mapped[str] = mapped_column(String(18), primary_key=True)
    restricted: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ProjectBroker(Base):
    """A broker allowed to see a restricted project."""

    __tablename__ = "project_brokers"

    sf_project_id: Mapped[str] = mapped_column(ForeignKey("project_access.sf_project_id", ondelete="CASCADE"), primary_key=True)
    sf_account_id: Mapped[str] = mapped_column(String(18), primary_key=True, index=True)


class BrokerAccess(Base):
    """A broker with their own list of projects (BrokerProject), chosen by an HOD or admin. No row = every project open
    to brokers. `sf_account_id` is the registration's Id until Salesforce has the account."""

    __tablename__ = "broker_access"

    sf_account_id: Mapped[str] = mapped_column(String(18), primary_key=True)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BrokerProject(Base):
    """A project on a broker's own list."""

    __tablename__ = "broker_projects"

    sf_account_id: Mapped[str] = mapped_column(String(18), primary_key=True)
    sf_project_id: Mapped[str] = mapped_column(String(18), primary_key=True, index=True)


class ProjectMedia(Base):
    """Admin-added look for a project in the app: an icon, a cover image and video links."""

    __tablename__ = "project_media"

    sf_project_id: Mapped[str] = mapped_column(String(18), primary_key=True)
    icon_file: Mapped[str | None] = mapped_column(String(64))
    cover_file: Mapped[str | None] = mapped_column(String(64))
    # JSON list of {"id", "title", "url"}.
    videos: Mapped[str] = mapped_column(Text, default="[]")
    # Whether brokers also see the documents and files Salesforce has for the project. Off until an admin or HOD turns it on.
    show_salesforce_docs: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Registration(Base):
    """
    A broker's self-registration, held here until an HOD or admin decides. Salesforce only gets the
    Channel Partner account once it's approved (created as Approved, Type Partner, Is Broker Yes);
    rejected registrations never reach Salesforce.
    """

    __tablename__ = "registrations"

    id: Mapped[str] = mapped_column(String(18), primary_key=True)  # "REG" + 15 hex, fits the 18-char id columns
    fields: Mapped[str] = mapped_column(Text)  # JSON, Salesforce Account field names
    name: Mapped[str] = mapped_column(String(255))
    mobile: Mapped[str] = mapped_column(String(10), index=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    # "Pending Approval" | "Approved" | "Rejected"
    status: Mapped[str] = mapped_column(String(30), default="Pending Approval")
    # These three are from the former two-step approval (sales manager, then admin). Either one decides now; not used any more.
    stage: Mapped[str] = mapped_column(String(10), default="hod")
    hod_approved_by: Mapped[str | None] = mapped_column(String(255))
    hod_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    push_token: Mapped[str | None] = mapped_column(String(255))
    # Set once the approved account exists in Salesforce; until then `sync_error` says why not.
    sf_account_id: Mapped[str | None] = mapped_column(String(18), index=True)
    sync_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BrokerDocument(Base):
    """A file a broker uploaded for one of their numbers (app/broker_documents.py). Only reviewers can open it."""

    __tablename__ = "broker_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Given to the app on upload; the registration names it to attach the file.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    registration_id: Mapped[str | None] = mapped_column(String(18), index=True)  # none = uploaded, not submitted yet
    field_key: Mapped[str] = mapped_column(String(40))  # account form field: rera_no, pan, ...
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(40))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)  # read only when someone opens it
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LeadRecord(Base):
    """
    A lead a broker submitted through the app, as Salesforce created it. Salesforce's leads API can create
    leads but not list them, and doesn't link a lead to the broker yet, so this is where "my leads", the
    dashboards and the broker attribution come from.
    """

    __tablename__ = "leads"

    id: Mapped[str] = mapped_column(String(18), primary_key=True)  # Salesforce Lead Id
    partner_id: Mapped[str] = mapped_column(String(18), index=True)  # the submitting broker's Account Id
    partner_name: Mapped[str | None] = mapped_column(String(255))
    project_id: Mapped[str] = mapped_column(String(18), index=True)
    project_name: Mapped[str | None] = mapped_column(String(255))
    first_name: Mapped[str | None] = mapped_column(String(80))
    last_name: Mapped[str] = mapped_column(String(80))
    mobile: Mapped[str] = mapped_column(String(10), index=True)
    email: Mapped[str | None] = mapped_column(String(254))
    fields: Mapped[str] = mapped_column(Text)  # JSON, lead form values by Salesforce field name
    # Updated when Salesforce reports a status change (POST /webhooks/salesforce/lead-updated).
    status: Mapped[str] = mapped_column(String(40), default="New")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The one site visit date shown everywhere ("2026-11-12", or with a time): the latest of the date the broker
    # entered and those Salesforce reported since (Lead, then the Opportunity). Changes: site_visit_events.
    site_visit_date: Mapped[str | None] = mapped_column(String(40))
    # The Opportunity the lead was converted to (Salesforce sends it once converted; later updates may use it).
    opportunity_id: Mapped[str | None] = mapped_column(String(18), index=True)
    # That Opportunity's Stage (StageName): a separate picklist from the Lead Status (Visit Done, Booked, ...).
    opportunity_stage: Mapped[str | None] = mapped_column(String(40))
    # Salesforce's time of the update now shown (status, visit date): an older update arriving late doesn't win.
    last_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LeadStatusEvent(Base):
    """A lead status change Salesforce reported (POST /webhooks/salesforce/lead-updated): the lead's history."""

    __tablename__ = "lead_status_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[str] = mapped_column(String(18), ForeignKey("leads.id"), index=True)
    status: Mapped[str] = mapped_column(String(40))
    site_visit_date: Mapped[str | None] = mapped_column(String(40))  # as of this change
    opportunity_stage: Mapped[str | None] = mapped_column(String(40))  # as of this change
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # Salesforce's time, else when we heard
    changed_by: Mapped[str | None] = mapped_column(String(255))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SiteVisitEvent(Base):
    """
    One change of a lead's site visit date: the date the broker entered on the lead form, then each new date
    Salesforce reported (Lead, or the Opportunity once converted). `leads.site_visit_date` is the latest one.
    """

    __tablename__ = "site_visit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[str] = mapped_column(String(18), ForeignKey("leads.id"), index=True)
    site_visit_date: Mapped[str] = mapped_column(String(40))  # "2026-11-12", or with a time
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # Salesforce's time, else when we heard
    changed_by: Mapped[str | None] = mapped_column(String(255))
    # Where it came from: "app" (the broker, on the lead form), "lead" or "opportunity" (Salesforce).
    source: Mapped[str] = mapped_column(String(20))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProjectBrokerage(Base):
    """
    A project's brokerage terms (app/brokerage.py). Percentages are stored in basis points (2.5% = 250). Of each
    booking's brokerage, `release_bp` can be withdrawn once it's booked; the rest is on hold until released.
    """

    __tablename__ = "project_brokerage"

    sf_project_id: Mapped[str] = mapped_column(String(18), primary_key=True)
    brokerage_bp: Mapped[int | None] = mapped_column(Integer)  # of the booking amount; set by admins only
    release_bp: Mapped[int] = mapped_column(Integer, default=9000)  # admins and the project's HODs
    updated_by: Mapped[str | None] = mapped_column(String(255))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Booking(Base):
    """
    A lead whose Opportunity Salesforce reported as booked, and the broker's brokerage on it. The project's rates
    are copied in when the booking (or, if the project had none yet, the first rate) is recorded, so later
    changes don't move amounts brokers have seen. Money is in paise.
    """

    __tablename__ = "bookings"

    lead_id: Mapped[str] = mapped_column(String(18), ForeignKey("leads.id"), primary_key=True)
    opportunity_id: Mapped[str | None] = mapped_column(String(18))
    partner_id: Mapped[str] = mapped_column(String(18), index=True)
    project_id: Mapped[str] = mapped_column(String(18), index=True)
    booked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The unit's total price, whole rupees, from Salesforce. Fixed once known; None until Salesforce sends it.
    booking_amount: Mapped[int | None] = mapped_column(BigInteger)
    brokerage_bp: Mapped[int | None] = mapped_column(Integer)
    release_bp: Mapped[int | None] = mapped_column(Integer)
    # When the rest (beyond the first part) could be withdrawn: the first part was paid, or, formerly, someone released it.
    hold_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hold_released_by: Mapped[str | None] = mapped_column(String(255))
    # Salesforce moved the Opportunity to Booking Cancelled: nothing more is withdrawable.
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A new booking the admins and the project's HODs and sales managers haven't been emailed about yet.
    booked_email_due: Mapped[bool] = mapped_column(Boolean, default=False)


class Withdrawal(Base):
    """A broker's request to be paid the brokerage on one booking (app/withdrawals.py): an admin or HOD approves
    ("acknowledged") or rejects it, then closes it once paid."""

    __tablename__ = "withdrawals"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[str] = mapped_column(String(18), ForeignKey("bookings.lead_id"), index=True)
    partner_id: Mapped[str] = mapped_column(String(18), index=True)
    partner_name: Mapped[str | None] = mapped_column(String(255))
    amount: Mapped[int] = mapped_column(BigInteger)  # paise
    note: Mapped[str | None] = mapped_column(Text)  # the broker's
    status: Mapped[str] = mapped_column(String(20), default="requested", index=True)  # requested, acknowledged, paid, cancelled, rejected
    # The first bill the broker attached (PDF, JPG or PNG), kept in the database like registration documents. Any others
    # are in more_bills; withdrawals.bills() gives them all.
    filename: Mapped[str | None] = mapped_column(String(200))
    content_type: Mapped[str | None] = mapped_column(String(40))
    size: Mapped[int | None] = mapped_column(Integer)
    data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[str | None] = mapped_column(String(255))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_by: Mapped[str | None] = mapped_column(String(255))
    reference: Mapped[str | None] = mapped_column(String(100))  # the transfer's UTR / reference, from the admin
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_by: Mapped[str | None] = mapped_column(String(255))
    reject_reason: Mapped[str | None] = mapped_column(Text)  # shown to the broker
    more_bills: Mapped[list["WithdrawalBill"]] = relationship(order_by="WithdrawalBill.id", lazy="selectin", cascade="all, delete-orphan")


class WithdrawalBill(Base):
    """A second or later bill attached to a withdrawal request."""

    __tablename__ = "withdrawal_bills"

    id: Mapped[int] = mapped_column(primary_key=True)
    withdrawal_id: Mapped[int] = mapped_column(ForeignKey("withdrawals.id"), index=True)
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(40))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class WithdrawalReviewLink(Base):
    """An Approve/Reject link emailed to one admin or HOD for one withdrawal request. Only the token's hash is stored. It
    expires, and decides nothing once the request is no longer waiting."""

    __tablename__ = "withdrawal_review_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    withdrawal_id: Mapped[int] = mapped_column(ForeignKey("withdrawals.id"), index=True)
    admin_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProjectSalesManager(Base):
    """Former email-only contacts of a project. Converted to sales managers on start (sales_managers.merge_contacts)."""

    __tablename__ = "project_sales_managers"

    id: Mapped[int] = mapped_column(primary_key=True)
    sf_project_id: Mapped[str] = mapped_column(String(18), index=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProjectHod(Base):
    """An HOD or sales manager assigned to a project (app/sales_managers.py)."""

    __tablename__ = "project_hods"

    sf_project_id: Mapped[str] = mapped_column(String(18), primary_key=True)
    hod_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"), primary_key=True, index=True)


class ProjectContent(Base):
    """A photo, document, scheme or video uploaded for a project (app/project_content.py)."""

    __tablename__ = "project_content"

    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    sf_project_id: Mapped[str] = mapped_column(String(18), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # scheme | photo | document | video
    title: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text)
    valid_until: Mapped[str | None] = mapped_column(String(10))  # a scheme's last day, YYYY-MM-DD
    file: Mapped[str | None] = mapped_column(String(64))  # name in the media folder; a scheme can be text only
    extension: Mapped[str | None] = mapped_column(String(5))
    size: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LeadRequest(Base):
    """
    A lead a broker submitted, held here until an admin or one of the project's sales managers decides. Approving
    creates it in Salesforce (then it's a LeadRecord like any other); a rejected one never reaches Salesforce, and
    the broker sees the reason.
    """

    __tablename__ = "lead_requests"

    id: Mapped[str] = mapped_column(String(18), primary_key=True)  # "LRQ" + 15 hex
    partner_id: Mapped[str] = mapped_column(String(18), index=True)
    partner_name: Mapped[str | None] = mapped_column(String(255))
    project_id: Mapped[str] = mapped_column(String(18), index=True)
    project_name: Mapped[str | None] = mapped_column(String(255))
    first_name: Mapped[str | None] = mapped_column(String(80))
    last_name: Mapped[str] = mapped_column(String(80))
    mobile: Mapped[str] = mapped_column(String(10), index=True)
    email: Mapped[str | None] = mapped_column(String(254))
    fields: Mapped[str] = mapped_column(Text)  # JSON, lead form values by Salesforce field name
    endpoint_keys: Mapped[str] = mapped_column(Text, default="{}")  # JSON, the lead form's keys when submitted
    # "Pending" | "Approved" | "Rejected"
    status: Mapped[str] = mapped_column(String(20), default="Pending", index=True)
    decided_by: Mapped[str | None] = mapped_column(String(255))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    lead_id: Mapped[str | None] = mapped_column(String(18))  # the Salesforce Lead, once approved
    # Why Salesforce didn't take an approved lead yet (it stays pending, to try again).
    sync_error: Mapped[str | None] = mapped_column(Text)
    # The lead Salesforce refused this one over (409, same mobile), or "unknown". Duplicates we know of ourselves are
    # looked up when needed.
    duplicate_lead_id: Mapped[str | None] = mapped_column(String(18))
    # The site visit date the reviewer suggested instead of the broker's (YYYY-MM-DD), when approving.
    suggested_visit_date: Mapped[str | None] = mapped_column(String(10))
    # Approved although the customer was already registered.
    duplicate_accepted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LeadReviewLink(Base):
    """An Approve/Reject link emailed to one admin or sales manager for one lead request. Hash only; works once, expires."""

    __tablename__ = "lead_review_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    request_id: Mapped[str] = mapped_column(String(18), ForeignKey("lead_requests.id"), index=True)
    manager_name: Mapped[str] = mapped_column(String(200))
    manager_email: Mapped[str] = mapped_column(String(254))
    admin_id: Mapped[int | None] = mapped_column(Integer)  # set when the reviewer is an admin or sales manager
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
