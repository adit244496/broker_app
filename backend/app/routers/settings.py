"""Admin settings: the SMTP, Gupshup SMS and Gupshup WhatsApp accounts login codes are sent from, and the sales managers who approve registrations."""

import re
from functools import partial
from typing import Literal

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, func, select, update
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.config import get_settings
from app.deps import Admin, Db, Reviewer, Salesforce
from app.email_settings import PRESETS, Provider, SavedSmtp, Security, active_config, load_saved, save
from app.db import utcnow
from app import account_form, lead_form, lead_rules, project_content, salesforce_data, salesforce_settings, sales_managers, sample_emails, sms_delivery, sms_settings, status_visibility, whatsapp_settings
from app.partners import MOBILE_RE, normalize_mobile
from app.sms import SmsError
from app.whatsapp import WhatsAppError, client_for
from app.salesforce.base import SalesforceError
from app.models import PROJECT_ROLES, AdminUser, AppSetting, AuditLog, LeadReviewLink, ProjectHod, ReviewLink, WithdrawalReviewLink
from app.notify import EmailError, SmtpEmail
from app.routers.admin import PORTAL_MIN_PASSWORD, revoke_portal_sessions
from app.security import encrypt_secret, hash_password, new_otp

router = APIRouter(prefix="/admin/settings", tags=["Admin settings"])


def _view(db: Db) -> dict:
    """Never includes the password."""
    _, source = active_config(db)
    saved = load_saved(db)
    if not saved:
        return {"source": source, "configured": source != "none", "hasPassword": False}
    smtp, row = saved
    by = db.get(AdminUser, row.updated_by) if row.updated_by else None
    return {
        "source": source,
        "configured": source != "none",
        "provider": smtp.provider,
        "email": smtp.email,
        "host": smtp.host,
        "port": smtp.port,
        "security": smtp.security,
        "fromName": smtp.from_name,
        "hasPassword": True,
        # The saved password can't be read, e.g. after SECRET_KEY changed: it must be entered again.
        "passwordUnreadable": smtp.to_config() is None,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
        "updatedBy": by.name if by else None,
    }


class EmailSettingsIn(BaseModel):
    provider: Provider = "google"
    email: EmailStr
    # Leave empty to keep the saved one. Spaces are removed (Google shows app passwords in groups of 4).
    appPassword: str | None = Field(default=None, max_length=200)
    fromName: str = Field(default="AmbujaNeotia Partner360", min_length=1, max_length=100)
    # Only for provider "other".
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    security: Security | None = None

    @model_validator(mode="after")
    def other_needs_server(self):
        if self.provider == "other" and not (self.host and self.host.strip()):
            raise ValueError("Enter the SMTP server for this provider")
        return self


@router.get("/email")
def get_email_settings(ctx: Admin, db: Db):
    return _view(db)


@router.put("/email")
def save_email_settings(body: EmailSettingsIn, ctx: Admin, db: Db):
    saved = load_saved(db)
    password = "".join((body.appPassword or "").split())
    if password:
        password_enc = encrypt_secret(password)
    elif saved and saved[0].to_config():
        password_enc = saved[0].password_enc
    else:
        raise HTTPException(422, "Enter the app password.")
    if body.provider in PRESETS:
        host, port, security = PRESETS[body.provider]
    else:
        host, port, security = body.host.strip(), body.port or 587, body.security or "starttls"  # type: ignore[union-attr]
    save(
        db,
        SavedSmtp(
            provider=body.provider,
            email=str(body.email).lower(),
            host=host,
            port=port,
            security=security,
            from_name=body.fromName.strip(),
            password_enc=password_enc,
        ),
        ctx.admin.id,
    )
    db.add(AuditLog(admin_id=ctx.admin.id, action="smtp_update", detail=f"{body.email} via {host}"))
    db.commit()
    return _view(db)


class TestEmailIn(BaseModel):
    to: EmailStr | None = None
    kind: sample_emails.Kind = "simple"  # or a sample of one of the notifications


@router.post("/email/test")
def send_test_email(body: TestEmailIn, ctx: Admin, db: Db):
    """Sends a test email, or a sample of a notification, with the account in use; to the admin unless another address is given."""
    config, _ = active_config(db)
    if not config:
        raise HTTPException(400, "Save the email and app password first.")
    to = str(body.to or ctx.admin.email)
    email = sample_emails.build(body.kind, to, ctx.admin)
    try:
        SmtpEmail(config).send(to, email.subject, email.text, email.html, email.attachments)
    except EmailError as e:
        db.add(AuditLog(admin_id=ctx.admin.id, action="smtp_test_failed", detail=str(e)[:500]))
        db.commit()
        raise HTTPException(400, f"Test email failed. {e}") from None
    db.add(AuditLog(admin_id=ctx.admin.id, action="smtp_test", detail=f"{to} ({body.kind})"))
    db.commit()
    return {"sent": True, "to": to}


# ---------- SMS (SMSCannon or Gupshup) ----------


def _sms_view(db: Db) -> dict:
    """Never includes the password or API key."""
    _, template, source = sms_settings.active(db)
    saved = sms_settings.load_saved(db)
    base = {"source": source, "configured": source != "none", "template": template,
            # To paste into the Gupshup account, so it tells us what became of each SMS.
            "deliveryReportUrl": sms_delivery.callback_url()}
    if not saved:
        s = get_settings()
        # Shows the .env account (minus the password) so admins can see what's in use before overriding it.
        env = {"userid": s.gupshup_userid, "senderId": s.gupshup_sender_id, "entityId": s.gupshup_entity_id, "templateId": s.gupshup_template_id}
        return {**base, **(env if source == "env" else {}), "provider": sms_settings.GUPSHUP if source == "env" else sms_settings.SMSCANNON,
                "hasPassword": False, "hasApiKey": False, "ready": False}
    g, row = saved
    by = db.get(AdminUser, row.updated_by) if row.updated_by else None
    readable = g.to_config() is not None
    return {
        **base,
        "provider": g.provider,
        "hasApiKey": bool(g.api_key_enc),
        # Saved and readable: a test SMS can be sent.
        "ready": readable,
        "userid": g.userid,
        "senderId": g.sender_id,
        "entityId": g.entity_id,
        "templateId": g.template_id,
        "template": g.template,
        "hasPassword": bool(g.password_enc),
        # The saved password or API key can't be read, e.g. after SECRET_KEY changed: it must be entered again.
        "passwordUnreadable": not readable,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
        "updatedBy": by.name if by else None,
    }


def _digits(label: str, v: str, max_len: int = 30) -> str:
    v = v.strip()
    if not v.isdigit() or len(v) > max_len:
        raise ValueError(f"{label} must be digits only")
    return v


class SmsSettingsIn(BaseModel):
    provider: Literal["gupshup", "smscannon"] = "gupshup"
    # Gupshup only.
    userid: str = Field(default="", max_length=30)
    # Leave empty to keep the saved one.
    password: str | None = Field(default=None, max_length=200)
    # SMSCannon only; leave empty to keep the saved one.
    apiKey: str | None = Field(default=None, max_length=300)
    # These three can be left empty when Gupshup keeps them with the account.
    senderId: str = Field(default="", max_length=6)
    entityId: str = Field(default="", max_length=30)
    templateId: str = Field(default="", max_length=30)
    template: str = Field(min_length=10, max_length=500)

    @field_validator("userid")
    @classmethod
    def userid_digits(cls, v: str) -> str:
        return _digits("Gupshup user ID", v) if v.strip() else ""

    @model_validator(mode="after")
    def needed_for_provider(self):
        if self.provider == "gupshup" and not self.userid:
            raise ValueError("Enter the Gupshup user ID")
        # SMSCannon's API takes the sender ID and template ID with every message: it doesn't keep them.
        if self.provider == "smscannon" and (not self.senderId or not self.templateId):
            raise ValueError("SMSCannon needs the sender ID and the DLT template ID")
        return self

    @field_validator("entityId")
    @classmethod
    def entity_digits(cls, v: str) -> str:
        return _digits("DLT entity ID", v) if v.strip() else ""

    @field_validator("templateId")
    @classmethod
    def template_id_digits(cls, v: str) -> str:
        return _digits("DLT template ID", v) if v.strip() else ""

    @field_validator("senderId")
    @classmethod
    def sender_letters(cls, v: str) -> str:
        v = v.strip().upper()
        if v and (not v.isalpha() or len(v) != 6):
            raise ValueError("Sender ID is the 6-letter DLT header, e.g. AMBNEO")
        return v

    @field_validator("template")
    @classmethod
    def template_has_code(cls, v: str) -> str:
        v = sms_settings.normalize_template(v)
        if v.count(sms_settings.CODE) != 1:
            raise ValueError("Template must contain the code placeholder exactly once: {#var#} or {code}")
        return v


@router.get("/sms")
def get_sms_settings(ctx: Admin, db: Db):
    return _sms_view(db)


@router.put("/sms")
def save_sms_settings(body: SmsSettingsIn, ctx: Admin, db: Db):
    saved = sms_settings.load_saved(db)
    old = saved[0] if saved else None
    # The other provider's password or key is kept, so switching back doesn't need it again.
    password_enc = old.password_enc if old else ""
    api_key_enc = old.api_key_enc if old else ""
    password, api_key = (body.password or "").strip(), (body.apiKey or "").strip()
    if password:
        password_enc = encrypt_secret(password)
    if api_key:
        api_key_enc = encrypt_secret(api_key)
    candidate = sms_settings.SavedGupshup(
        userid=body.userid if body.provider == sms_settings.GUPSHUP else (old.userid if old else ""),
        password_enc=password_enc,
        sender_id=body.senderId,
        entity_id=body.entityId,
        template_id=body.templateId,
        template=body.template,
        provider=body.provider,
        api_key_enc=api_key_enc,
    )
    if candidate.to_config() is None:
        raise HTTPException(422, "Enter the SMSCannon API key." if body.provider == sms_settings.SMSCANNON else "Enter the Gupshup password.")
    sms_settings.save(db, candidate, ctx.admin.id)
    who = f"user {body.userid}" if body.provider == sms_settings.GUPSHUP else "API key"
    detail = f"{sms_settings.PROVIDER_NAMES[body.provider]}: {who}, sender {body.senderId}, template {body.templateId}"
    db.add(AuditLog(admin_id=ctx.admin.id, action="sms_update", detail=detail))
    db.commit()
    return _sms_view(db)


class TestSmsIn(BaseModel):
    mobile: str

    @field_validator("mobile")
    @classmethod
    def valid_mobile(cls, v: str) -> str:
        v = normalize_mobile(v)
        if not MOBILE_RE.match(v):
            raise ValueError("Enter a valid 10-digit mobile number")
        return v


@router.post("/sms/test")
def send_test_sms(body: TestSmsIn, ctx: Admin, db: Db):
    """Sends the login template with a made-up code through the saved account. A different one each time: Gupshup
    refuses a message that's the same as the previous one (error 223). `reply`: SMSCannon's answer, as its format
    isn't documented."""
    saved = sms_settings.load_saved(db)
    config = saved[0].to_config() if saved else None
    if not saved or not config:
        raise HTTPException(400, "Save the SMS account first.")
    text = saved[0].template.replace(sms_settings.CODE, code := new_otp())
    sender = sms_settings.sender_for(config, on_result=partial(sms_delivery.record_sent, "test"))
    try:
        sender.send(body.mobile, text)
    except SmsError as e:
        db.add(AuditLog(admin_id=ctx.admin.id, action="sms_test_failed", detail=str(e)[:500]))
        db.commit()
        raise HTTPException(400, f"Test SMS failed. {e}") from None
    masked = f"+91 ******{body.mobile[-4:]}"
    db.add(AuditLog(admin_id=ctx.admin.id, action="sms_test", detail=masked))
    db.commit()
    return {"sent": True, "to": masked, "code": code, "provider": saved[0].provider, "reply": getattr(sender, "last_reply", None)}


@router.get("/sms/messages")
def list_sms_messages(ctx: Admin, db: Db):
    """The latest login and test SMS, and whether they arrived."""
    return {"records": sms_delivery.latest(db)}


# ---------- WhatsApp (Gupshup) ----------


def _whatsapp_view(db: Db) -> dict:
    """Never includes the API key or password."""
    saved = whatsapp_settings.load_saved(db)
    if not saved:
        return {"deliveryReportUrl": sms_delivery.callback_url(sms_delivery.WHATSAPP), "enabled": False, "active": False, "method": "password", "hasApiKey": False, "hasPassword": False, "codeInButton": True,
                "autoOptIn": False, "body": whatsapp_settings.DEFAULT_BODY, "footer": ""}
    wa, row = saved
    by = db.get(AdminUser, row.updated_by) if row.updated_by else None
    readable = wa.to_config() is not None
    return {
        # To save in the Gupshup console (App > Integration > Webhooks, delivery events).
        "deliveryReportUrl": sms_delivery.callback_url(sms_delivery.WHATSAPP),
        "enabled": wa.enabled,
        # Login codes are going by WhatsApp right now.
        "active": wa.enabled and readable,
        "method": wa.method,
        "source": wa.source,
        "appName": wa.app_name,
        "templateId": wa.template_id,
        "userid": wa.userid,
        "body": wa.body,
        "footer": wa.footer,
        "autoOptIn": wa.auto_opt_in,
        "codeInButton": wa.code_in_button,
        "hasApiKey": bool(wa.api_key_enc),
        "hasPassword": bool(wa.password_enc),
        # The saved key or password in use can't be read, e.g. after SECRET_KEY changed: it must be entered again.
        "apiKeyUnreadable": not readable,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
        "updatedBy": by.name if by else None,
    }


class WhatsAppSettingsIn(BaseModel):
    # How the Gupshup account signs in; only that kind's fields are needed.
    method: Literal["api_key", "password"] = "api_key"
    # Leave empty to keep the saved one.
    apiKey: str | None = Field(default=None, max_length=200)
    source: str = Field(default="", max_length=20)
    appName: str = Field(default="", max_length=100)
    templateId: str = Field(default="", max_length=100)
    userid: str = Field(default="", max_length=30)
    # Leave empty to keep the saved one.
    password: str | None = Field(default=None, max_length=200)
    body: str = Field(default="", max_length=1024)
    footer: str = Field(default="", max_length=60)
    autoOptIn: bool = False
    codeInButton: bool = True
    enabled: bool = False

    @field_validator("appName", "templateId", "userid", "footer")
    @classmethod
    def no_spaces_around(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def needed_for_the_method(self):
        if self.method == "password":
            if not self.userid.isdigit():
                raise ValueError("Enter the Gupshup user ID (digits only)")
            self.body = whatsapp_settings.normalize_body(self.body)
            if self.body.count(whatsapp_settings.CODE) != 1:
                raise ValueError("The template text must contain the code placeholder exactly once: {{1}}")
            return self
        digits = "".join(ch for ch in self.source if ch.isdigit())
        if len(digits) == 10:
            digits = "91" + digits
        if len(digits) < 11 or len(digits) > 15:
            raise ValueError("Enter the WhatsApp business number with country code, e.g. 916292224947")
        self.source = digits
        if not self.appName or not self.templateId:
            raise ValueError("Enter the Gupshup app name and the template ID")
        return self


@router.get("/whatsapp")
def get_whatsapp_settings(ctx: Admin, db: Db):
    return _whatsapp_view(db)


@router.put("/whatsapp")
def save_whatsapp_settings(body: WhatsAppSettingsIn, ctx: Admin, db: Db):
    saved = whatsapp_settings.load_saved(db)
    # What this kind of account doesn't use stays as it was saved.
    wa = saved[0] if saved else whatsapp_settings.SavedWhatsApp(api_key_enc="", source="", app_name="", template_id="", code_in_button=True, enabled=False)
    wa.method, wa.code_in_button, wa.enabled = body.method, body.codeInButton, body.enabled
    if body.method == "password":
        # A new user ID needs its own password: the saved one would only fail, and count towards a lockout.
        same_account = body.userid == wa.userid
        wa.userid, wa.body, wa.footer, wa.auto_opt_in = body.userid, body.body, body.footer, body.autoOptIn
        if secret := (body.password or "").strip():
            wa.password_enc = encrypt_secret(secret)
        elif not same_account or not wa.password():
            raise HTTPException(422, "Enter the password of this Gupshup WhatsApp account.")
        detail = f"user {wa.userid}"
    else:
        wa.source, wa.app_name, wa.template_id = body.source, body.appName, body.templateId
        if secret := (body.apiKey or "").strip():
            wa.api_key_enc = encrypt_secret(secret)
        detail = f"app {wa.app_name}, number {wa.source}, template {wa.template_id}"
        if not wa.to_config():
            raise HTTPException(422, "Enter the Gupshup API key.")
    whatsapp_settings.save(db, wa, ctx.admin.id)
    db.add(AuditLog(admin_id=ctx.admin.id, action="whatsapp_update", detail=f"{'on' if body.enabled else 'off'}, {detail}"[:500]))
    db.commit()
    return _whatsapp_view(db)


@router.post("/whatsapp/test")
def send_test_whatsapp(body: TestSmsIn, ctx: Admin, db: Db):
    """Sends the Authentication template with a made-up code, whether or not WhatsApp is switched on yet."""
    saved = whatsapp_settings.load_saved(db)
    config = saved[0].to_config() if saved else None
    if not config:
        raise HTTPException(400, "Save the WhatsApp details first.")
    try:
        client_for(config, on_result=partial(sms_delivery.record_sent, "test", channel=sms_delivery.WHATSAPP)).send_code(body.mobile, code := new_otp())
    except WhatsAppError as e:
        db.add(AuditLog(admin_id=ctx.admin.id, action="whatsapp_test_failed", detail=str(e)[:500]))
        db.commit()
        raise HTTPException(400, f"Test message failed. {e}") from None
    masked = f"+91 ******{body.mobile[-4:]}"
    db.add(AuditLog(admin_id=ctx.admin.id, action="whatsapp_test", detail=masked))
    db.commit()
    return {"sent": True, "to": masked, "code": code}


@router.get("/whatsapp/messages")
def list_whatsapp_messages(ctx: Admin, db: Db):
    """The latest login and test WhatsApp messages, and whether they arrived."""
    return {"records": sms_delivery.latest(db, channel=sms_delivery.WHATSAPP)}


# ---------- People: HODs and sales managers ----------


def _hod_view(db: Db, u: AdminUser) -> dict:
    return {
        "id": u.id,
        "name": u.name,
        "email": u.email,
        "role": sales_managers.ROLE_NAMES[u.role],
        "createdAt": u.created_at.isoformat() if u.created_at else None,
        # Set = they can also sign in to the portal, limited to their projects.
        "hasPassword": bool(u.password_hash),
        "projectIds": sorted(sales_managers.project_ids(db, u) or ()),
    }


@router.get("/sales-managers")
def list_hods(ctx: Admin, db: Db):
    return {"records": [_hod_view(db, u) for u in sales_managers.active(db)]}


def _person(db: Db, person_id: int) -> AdminUser:
    user = db.get(AdminUser, person_id)
    if not user or user.role not in PROJECT_ROLES or not user.is_active:
        raise HTTPException(404, "This person is no longer on the list. Reload the page.")
    return user


def _projects(sf: Salesforce, ids: list[str]) -> list[dict]:
    projects = [p for p in sf.list_projects() if p["Id"] in set(ids)] if ids else []
    if len(projects) != len(set(ids)):
        raise HTTPException(400, "One of the selected projects is no longer in the app. Reload the page and try again.")
    return projects


RoleName = Literal["sales_manager", "head"]


class HodIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    role: RoleName = "sales_manager"
    # Optional: lets the person sign in to the portal too. They can change it after signing in.
    password: str | None = Field(default=None, min_length=PORTAL_MIN_PASSWORD, max_length=200)
    projectIds: list[str] = Field(default_factory=list, max_length=500)


class HodPasswordIn(BaseModel):
    password: str = Field(min_length=PORTAL_MIN_PASSWORD, max_length=200)


@router.post("/sales-managers", status_code=201)
def add_hod(body: HodIn, ctx: Admin, db: Db, sf: Salesforce):
    """Adds an HOD or a sales manager, on the given projects. With a password they can also sign in."""
    email = str(body.email).lower()
    user = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == email))
    if user and user.role not in PROJECT_ROLES:
        raise HTTPException(409, "This email belongs to a portal admin. Use a different address.")
    if user and user.is_active:
        raise HTTPException(409, "This person is already on the list.")
    projects = _projects(sf, body.projectIds)
    if user:  # re-adding someone who was removed
        user.is_active = True
        user.name = body.name.strip()
        user.role = sales_managers.ROLES[body.role]
    else:
        user = AdminUser(email=email, name=body.name.strip(), role=sales_managers.ROLES[body.role], password_hash="")
        db.add(user)
    if body.password:
        user.password_hash = hash_password(body.password)
    db.flush()
    db.add(AuditLog(admin_id=ctx.admin.id, action="hod_add", detail=f"{email} ({body.role})"))
    if projects:
        sales_managers.set_projects(db, user, projects, ctx.admin)
    db.commit()
    return _hod_view(db, user)


@router.put("/sales-managers/{hod_id}/password", status_code=204)
def set_hod_password(hod_id: int, body: HodPasswordIn, ctx: Admin, db: Db):
    """Sets or resets a person's portal password. They're signed out everywhere and can change it after signing in."""
    user = _person(db, hod_id)
    user.password_hash = hash_password(body.password)
    user.failed_logins = 0
    user.locked_until = None
    revoke_portal_sessions(db, user.id)
    db.add(AuditLog(admin_id=ctx.admin.id, action="hod_password_set", detail=user.email))
    db.commit()


class RoleIn(BaseModel):
    role: RoleName


@router.put("/sales-managers/{hod_id}/role")
def set_person_role(hod_id: int, body: RoleIn, ctx: Admin, db: Db):
    """Makes a sales manager an HOD, or the reverse. Their projects stay; they're signed out so the portal shows the new role."""
    user = _person(db, hod_id)
    role = sales_managers.ROLES[body.role]
    if user.role != role:
        user.role = role
        revoke_portal_sessions(db, user.id)
        db.add(AuditLog(admin_id=ctx.admin.id, action="role_change", detail=f"{user.email}: {body.role}"))
        db.commit()
    return _hod_view(db, user)


class ManagerProjectsIn(BaseModel):
    projectIds: list[str] = Field(default_factory=list, max_length=500)


@router.put("/sales-managers/{hod_id}/projects")
def set_manager_projects(hod_id: int, body: ManagerProjectsIn, ctx: Admin, db: Db, sf: Salesforce):
    """Replaces the projects this person runs."""
    user = _person(db, hod_id)
    sales_managers.set_projects(db, user, _projects(sf, body.projectIds), ctx.admin)
    db.commit()
    return _hod_view(db, user)


class PersonIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    role: RoleName
    # Left out = unchanged.
    projectIds: list[str] | None = Field(default=None, max_length=500)
    password: str | None = Field(default=None, min_length=PORTAL_MIN_PASSWORD, max_length=200)


@router.put("/sales-managers/{hod_id}")
def edit_person(hod_id: int, body: PersonIn, ctx: Admin, db: Db, sf: Salesforce):
    """
    Saves everything about a person at once, or nothing. A new email, role or password signs them out; a new email also
    retires the links sent to the old address, which may not be theirs.
    """
    user = _person(db, hod_id)
    name, email, role = body.name.strip(), str(body.email).lower(), sales_managers.ROLES[body.role]
    if len(name) < 2:
        raise HTTPException(400, "Enter the person's name.")
    other = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == email, AdminUser.id != user.id))
    if other:
        detail = ("This email belongs to a portal admin. Use a different address." if other.role not in PROJECT_ROLES
                  else f"{other.name} already uses this email." if other.is_active
                  else "This email belongs to someone who was removed. Add them again instead.")
        raise HTTPException(409, detail)
    projects = None if body.projectIds is None else _projects(sf, body.projectIds)

    changes = []
    if name != user.name:
        changes.append(f"name {user.name} -> {name}")
        user.name = name
    new_email = email != user.email.lower()
    if new_email:
        changes.append(f"email {user.email} -> {email}")
        user.email = email
        for link, reviewer in ((ReviewLink, ReviewLink.hod_id), (LeadReviewLink, LeadReviewLink.admin_id)):
            db.execute(update(link).where(reviewer == user.id, link.used_at.is_(None)).values(used_at=utcnow()))
        db.execute(delete(WithdrawalReviewLink).where(WithdrawalReviewLink.admin_id == user.id))
    new_role = role != user.role
    if new_role:
        changes.append(f"role {body.role}")
        user.role = role
    if body.password:
        changes.append("password")
        user.password_hash = hash_password(body.password)
        user.failed_logins = 0
        user.locked_until = None
    if new_email or new_role or body.password:
        revoke_portal_sessions(db, user.id)
    if changes:
        db.add(AuditLog(admin_id=ctx.admin.id, action="hod_edit", detail=f"{user.email}: {', '.join(changes)}"[:2000]))
    if projects is not None and {p["Id"] for p in projects} != sales_managers.project_ids(db, user):
        sales_managers.set_projects(db, user, projects, ctx.admin)
    db.commit()
    return _hod_view(db, user)


@router.delete("/sales-managers/{hod_id}", status_code=204)
def remove_hod(hod_id: int, ctx: Admin, db: Db):
    user = _person(db, hod_id)
    user.is_active = False
    revoke_portal_sessions(db, user.id)
    # Their unused Approve/Deny links stop working straight away.
    db.execute(update(ReviewLink).where(ReviewLink.hod_id == hod_id, ReviewLink.used_at.is_(None)).values(used_at=utcnow()))
    db.execute(delete(ProjectHod).where(ProjectHod.hod_id == hod_id))
    db.add(AuditLog(admin_id=ctx.admin.id, action="hod_remove", detail=user.email))
    db.commit()


# ---------- Account (registration) form ----------


@router.get("/account-form")
def get_account_form(ctx: Reviewer, db: Db):
    """All fields, including ones switched off, plus whether the form is still the default."""
    return {
        "fields": [f.model_dump() for f in account_form.load(db)],
        "coreKeys": sorted(account_form.CORE),
        "sections": account_form.SECTION_LABELS,
        "customized": db.get(AppSetting, account_form.KEY) is not None,
    }


class AccountFormIn(BaseModel):
    fields: list[account_form.AccountField]


@router.put("/account-form")
def save_account_form(body: AccountFormIn, ctx: Admin, db: Db, sf: Salesforce):
    """
    Saves the registration form. In live mode every Account API name is checked against Salesforce, so a typo
    is caught here rather than when a broker is approved.
    """
    try:
        known = sf.account_field_names()
    except SalesforceError as e:
        raise HTTPException(502, f"Couldn't check the fields with Salesforce: {e}") from None
    try:
        fields = account_form.check_definition(body.fields, known)
    except account_form.FormError as e:
        raise HTTPException(422, str(e)) from None
    account_form.save(db, fields, ctx.admin.id)
    detail = ", ".join(f"{f.key}->{f.sfField}/{f.endpointKey or '-'}" for f in fields)
    db.add(AuditLog(admin_id=ctx.admin.id, action="account_form_update", detail=detail[:2000]))
    db.commit()
    return get_account_form(ctx, db)


@router.post("/account-form/reset")
def reset_account_form(ctx: Admin, db: Db):
    """Back to the default fields (the Salesforce team's broker-accounts spec)."""
    row = db.get(AppSetting, account_form.KEY)
    if row:
        db.delete(row)
        db.add(AuditLog(admin_id=ctx.admin.id, action="account_form_reset"))
        db.commit()
        account_form._cache.clear()
    return get_account_form(ctx, db)


# ---------- Lead form ----------


@router.get("/lead-form")
def get_lead_form(ctx: Admin, db: Db):
    """All fields, including ones switched off, plus whether the form is still the default."""
    return {
        "fields": [f.model_dump() for f in lead_form.load(db)],
        "alwaysRequired": sorted(lead_form.ALWAYS_REQUIRED),
        "customized": db.get(AppSetting, lead_form.KEY) is not None,
    }


class LeadFormIn(BaseModel):
    fields: list[lead_form.LeadField]


@router.put("/lead-form")
def save_lead_form(body: LeadFormIn, ctx: Admin, db: Db):
    try:
        fields = lead_form.check_definition(body.fields)
    except lead_form.FormError as e:
        raise HTTPException(422, str(e)) from None
    lead_form.save(db, fields, ctx.admin.id)
    db.add(AuditLog(admin_id=ctx.admin.id, action="lead_form_update", detail=", ".join(f"{f.key}->{f.sfField}" for f in fields)[:2000]))
    db.commit()
    return get_lead_form(ctx, db)


@router.post("/lead-form/reset")
def reset_lead_form(ctx: Admin, db: Db):
    """Back to the default fields (what the Salesforce team first asked for)."""
    row = db.get(AppSetting, lead_form.KEY)
    if row:
        db.delete(row)
        db.add(AuditLog(admin_id=ctx.admin.id, action="lead_form_reset"))
        db.commit()
    return get_lead_form(ctx, db)



# ---------- Statuses shown to brokers ----------


def _statuses_view(db: Db) -> dict:
    v = status_visibility.load(db)
    row = db.get(AppSetting, status_visibility.KEY)
    by = db.get(AdminUser, row.updated_by) if row and row.updated_by else None

    def options(known: list[str], hidden: frozenset[str]) -> list[dict]:
        # Hidden values Salesforce no longer lists stay here, so they can be shown again.
        extra = sorted(h for h in hidden if h.lower() not in {k.lower() for k in known})
        return [{"value": value, "visible": value.lower() not in {h.lower() for h in hidden}} for value in known + extra]

    return {
        "leadStatuses": options(status_visibility.LEAD_STATUSES, v.hidden_statuses),
        "opportunityStages": options(status_visibility.OPPORTUNITY_STAGES, v.hidden_stages),
        "updatedAt": row.updated_at.isoformat() if row and row.updated_at else None,
        "updatedBy": by.name if by else None,
    }


class StatusVisibilityIn(BaseModel):
    hiddenStatuses: list[str] = Field(default_factory=list, max_length=100)
    hiddenStages: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("hiddenStatuses", "hiddenStages")
    @classmethod
    def clean(cls, values: list[str]) -> list[str]:
        out = [v.strip() for v in values if isinstance(v, str) and v.strip()]
        if any(len(v) > 80 for v in out):
            raise ValueError("Status names are at most 80 characters")
        return out


@router.get("/statuses")
def get_status_visibility(ctx: Admin, db: Db):
    return _statuses_view(db)


@router.put("/statuses")
def save_status_visibility(body: StatusVisibilityIn, ctx: Admin, db: Db):
    status_visibility.save(db, body.hiddenStatuses, body.hiddenStages, ctx.admin.id)
    hidden = ", ".join(body.hiddenStatuses + body.hiddenStages) or "none"
    db.add(AuditLog(admin_id=ctx.admin.id, action="status_visibility_update", detail=f"Hidden from brokers: {hidden}"[:500]))
    db.commit()
    return _statuses_view(db)


# ---------- Lead rules: which customers brokers may submit ----------


def _lead_rules_view(db: Db) -> dict:
    row = db.get(AppSetting, lead_rules.KEY)
    by = db.get(AdminUser, row.updated_by) if row and row.updated_by else None
    return {
        "blockAfterVisitDays": lead_rules.block_after_visit_days(db),
        "updatedAt": row.updated_at.isoformat() if row and row.updated_at else None,
        "updatedBy": by.name if by else None,
    }


class LeadRulesIn(BaseModel):
    blockAfterVisitDays: int = Field(ge=0, le=lead_rules.MAX_DAYS)


@router.get("/lead-rules")
def get_lead_rules(ctx: Admin, db: Db):
    return _lead_rules_view(db)


@router.put("/lead-rules")
def save_lead_rules(body: LeadRulesIn, ctx: Admin, db: Db):
    lead_rules.save(db, body.blockAfterVisitDays, ctx.admin.id)
    days = body.blockAfterVisitDays
    db.add(AuditLog(admin_id=ctx.admin.id, action="lead_rules_update",
                    detail=f"After a site visit, new leads blocked for {days} days" if days else "A site visit doesn't block new leads"))
    db.commit()
    return _lead_rules_view(db)


# ---------- Salesforce: the org connected, and data it doesn't have ----------

@router.get("/salesforce")
def get_salesforce_status(ctx: Admin, db: Db, sf: Salesforce):
    return salesforce_data.status(db, sf, salesforce_settings.effective_settings().salesforce_mode)


class SalesforceCleanIn(BaseModel):
    brokers: bool = False  # brokers this org doesn't have, with their leads and withdrawals
    projects: bool = False  # setup of projects this org doesn't list for the app, with their leads
    allActivity: bool = False  # every lead, lead request, booking and withdrawal
    confirm: str  # must be "DELETE"


@router.post("/salesforce/clean")
def clean_salesforce_data(body: SalesforceCleanIn, ctx: Admin, db: Db, sf: Salesforce):
    if body.confirm.strip().upper() != "DELETE":
        raise HTTPException(400, "Type DELETE to confirm.")
    if not (body.brokers or body.projects or body.allActivity):
        raise HTTPException(400, "Choose what to remove.")
    try:
        counts, files = salesforce_data.clean(db, sf, ctx.admin, brokers=body.brokers, projects=body.projects, all_activity=body.allActivity)
    except salesforce_data.CleanupRefused as e:
        db.rollback()
        raise HTTPException(409, str(e)) from e
    db.commit()
    for name in files:
        project_content.delete_file(name)
    return {"removed": counts, "status": salesforce_data.status(db, sf, salesforce_settings.effective_settings().salesforce_mode)}


@router.post("/salesforce/confirm-org")
def confirm_salesforce_org(ctx: Admin, db: Db, sf: Salesforce):
    """Records the connected org as the data's own, removing nothing (e.g. after checking the data is right)."""
    try:
        salesforce_data.confirm_org(db, sf, ctx.admin)
    except salesforce_data.CleanupRefused as e:
        raise HTTPException(409, str(e)) from e
    db.commit()
    return salesforce_data.status(db, sf, salesforce_settings.effective_settings().salesforce_mode)


# ---------- Salesforce credentials (production and sandbox), and which this server uses ----------

class SalesforceCredentialsIn(BaseModel):
    loginUrl: str = Field(default="", max_length=200)
    clientId: str = Field(default="", max_length=300)
    clientSecret: str | None = Field(default=None, max_length=300)  # empty = keep the saved one
    webhookSecret: str | None = Field(default=None, max_length=300)  # empty = keep the saved one
    partnerRecordTypeId: str = Field(default="", max_length=18)
    partnerOwnerId: str = Field(default="", max_length=18)

    @field_validator("loginUrl")
    @classmethod
    def salesforce_only(cls, v: str) -> str:
        # The client secret is sent to it: only Salesforce's own login hosts.
        v = v.strip()
        if not v:
            return v
        from urllib.parse import urlparse

        url = urlparse(v)
        host = (url.hostname or "").lower()
        if url.scheme != "https" or not (host == "login.salesforce.com" or host == "test.salesforce.com" or host.endswith(".salesforce.com")):
            raise ValueError("Use the org's Salesforce login address, e.g. https://login.salesforce.com or https://yourcompany.my.salesforce.com")
        return v

    @field_validator("partnerRecordTypeId", "partnerOwnerId")
    @classmethod
    def salesforce_id(cls, v: str) -> str:
        v = v.strip()
        if v and not re.fullmatch(r"[A-Za-z0-9]{15}([A-Za-z0-9]{3})?", v):
            raise ValueError("A Salesforce ID has 15 or 18 letters and digits.")
        return v


class SalesforceActiveIn(BaseModel):
    env: salesforce_settings.Env | None  # None = the SALESFORCE_* values in .env


def _try_credentials(plain: dict) -> dict:
    from app.salesforce.live import LiveSalesforce

    if not (plain["clientId"] and plain["clientSecret"]):
        raise HTTPException(400, "Enter the client ID and client secret.")
    try:
        return LiveSalesforce(salesforce_settings.settings_for(get_settings(), plain)).connection_info()
    except Exception as e:  # noqa: BLE001 - shown to the admin
        raise HTTPException(400, f"Couldn't log in to Salesforce with these details: {e}") from None


@router.get("/salesforce/credentials")
def get_salesforce_credentials(ctx: Admin, db: Db):
    return salesforce_settings.view(db)


@router.put("/salesforce/credentials/{env}")
def save_salesforce_credentials(env: salesforce_settings.Env, body: SalesforceCredentialsIn, ctx: Admin, db: Db):
    if not body.clientId.strip():
        raise HTTPException(400, "Enter the client ID.")
    plain = salesforce_settings.merged_set(db, env, body.model_dump())
    if not plain["clientSecret"]:
        raise HTTPException(400, "Enter the client secret.")
    salesforce_settings.save_set(db, env, body.model_dump(), ctx.admin)
    db.add(AuditLog(admin_id=ctx.admin.id, action="salesforce_credentials_saved", detail=f"{env}: {plain['loginUrl']}"))
    db.commit()
    return salesforce_settings.view(db)


@router.post("/salesforce/credentials/{env}/test")
def test_salesforce_credentials(env: salesforce_settings.Env, body: SalesforceCredentialsIn, ctx: Admin, db: Db):
    """Logs in with these details (blank secrets: the saved ones) without saving or using them."""
    org = _try_credentials(salesforce_settings.merged_set(db, env, body.model_dump()))
    if org.get("sandbox") != (env == "sandbox"):
        org["warning"] = f"These details reach a {'sandbox' if org.get('sandbox') else 'production org'}, not {'a sandbox' if env == 'sandbox' else 'production'}."
    return org


@router.put("/salesforce/use")
def use_salesforce_credentials(body: SalesforceActiveIn, ctx: Admin, db: Db):
    """Switches this server to a saved set (after checking it logs in), or back to .env."""
    if body.env:
        saved = salesforce_settings.view(db)["sets"][body.env]
        if not saved["saved"]:
            raise HTTPException(400, "Save these credentials first.")
        _try_credentials(salesforce_settings.merged_set(db, body.env, {**saved, "clientSecret": "", "webhookSecret": ""}))
    salesforce_settings.set_active(db, body.env, ctx.admin)
    db.add(AuditLog(admin_id=ctx.admin.id, action="salesforce_credentials_used", detail=body.env or ".env"))
    db.commit()
    salesforce_settings.reset_cache()
    return salesforce_settings.view(db)
