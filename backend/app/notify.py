"""Outbound messages: emails (SMTP), with attachments, and Expo pushes."""

import logging
import smtplib
import ssl
from collections.abc import Sequence
from email.message import EmailMessage
from dataclasses import dataclass
from email.utils import formataddr, make_msgid
from functools import lru_cache
from html import escape
from typing import Protocol

import httpx

from app.config import get_settings

log = logging.getLogger("broker_app.notify")

PARTNER_ADDED = "partner_added"
LEAD_STATUS = "lead_status"
WITHDRAWAL_UPDATE = "withdrawal_update"


class EmailError(Exception):
    """The mail server refused or couldn't be reached."""


@dataclass(frozen=True)
class Attachment:
    filename: str
    content_type: str  # "application/pdf"
    data: bytes


# Per email. Base64 adds a third, and common mail servers refuse messages over 25 MB.
MAX_ATTACHMENTS_BYTES = 15 * 1024 * 1024


def fitting(attachments: list[Attachment]) -> list[Attachment]:
    """Those that fit in one email together, in order. The rest can be opened from the portal."""
    result, size = [], 0
    for a in attachments:
        if size + len(a.data) <= MAX_ATTACHMENTS_BYTES:
            result.append(a)
            size += len(a.data)
    return result


class EmailSender(Protocol):
    def send(self, to: str, subject: str, text: str, html: str, attachments: Sequence[Attachment] = ()) -> None: ...


class ConsoleEmail:
    """Development only: writes the email to the server log instead of sending it."""

    def send(self, to: str, subject: str, text: str, html: str, attachments: Sequence[Attachment] = ()) -> None:
        files = f" | attached: {', '.join(a.filename for a in attachments)}" if attachments else ""
        log.warning("Email to %s | %s | %s%s", to, subject, text, files)


class UnconfiguredEmail:
    """Production with no SMTP account set: refuse rather than log login codes."""

    def send(self, to: str, subject: str, text: str, html: str, attachments: Sequence[Attachment] = ()) -> None:
        raise EmailError("Email isn't set up. An admin must add the SMTP account in Settings.")


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    security: str  # "starttls" | "ssl" | "none"
    username: str
    password: str
    from_email: str
    from_name: str


class SmtpEmail:
    def __init__(self, config: SmtpConfig):
        self.config = config

    def send(self, to: str, subject: str, text: str, html: str, attachments: Sequence[Attachment] = ()) -> None:
        c = self.config
        timeout = get_settings().smtp_timeout_seconds
        msg = EmailMessage()
        msg["From"] = formataddr((c.from_name, c.from_email))
        msg["To"] = to
        prefix = get_settings().email_subject_prefix.strip()
        msg["Subject"] = f"{prefix} {subject}" if prefix else subject
        msg["Message-ID"] = make_msgid(domain=c.from_email.split("@")[-1])
        msg.set_content(text)
        msg.add_alternative(html, subtype="html")
        for a in attachments:
            maintype, _, subtype = a.content_type.partition("/")
            msg.add_attachment(a.data, maintype=maintype, subtype=subtype, filename=a.filename)
        try:
            if c.security == "ssl":
                server = smtplib.SMTP_SSL(c.host, c.port, timeout=timeout, context=ssl.create_default_context())
            else:
                server = smtplib.SMTP(c.host, c.port, timeout=timeout)
            with server:
                if c.security == "starttls":
                    server.starttls(context=ssl.create_default_context())
                server.ehlo_or_helo_if_needed()
                # Gmail and Microsoft 365 require a login; an internal relay may not offer one.
                if c.username and server.has_extn("auth"):
                    server.login(c.username, c.password)
                server.send_message(msg)
        except (smtplib.SMTPException, OSError) as e:
            if attachments and isinstance(e, smtplib.SMTPResponseException) and e.smtp_code in _ATTACHMENTS_REFUSED:
                # The email itself matters more: its links and the portal still open the files.
                log.warning("%s refused an email's attachments (%s); sending it without them", c.host, e.smtp_code)
                return self.send(to, subject, text, html)
            log.error("SMTP send to %s via %s failed: %s", to, c.host, e)
            raise EmailError(_smtp_error_text(e)) from e


# Message too large, or its content refused.
_ATTACHMENTS_REFUSED = (523, 534, 552, 554)


def _smtp_error_text(e: Exception) -> str:
    """A short, readable reason, e.g. Gmail's "Username and Password not accepted"."""
    if isinstance(e, smtplib.SMTPAuthenticationError):
        detail = e.smtp_error.decode(errors="replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
        return f"The mail server rejected the email or app password ({e.smtp_code}): {detail.splitlines()[0][:160]}"
    if isinstance(e, (TimeoutError, ConnectionError, OSError)) and not isinstance(e, smtplib.SMTPException):
        return f"Couldn't reach the mail server: {str(e)[:160]}"
    return str(e)[:200]


def send_login_code(email: EmailSender, to: str, name: str, code: str, minutes: int) -> None:
    subject = f"{code} is your Ambuja Neotia login code"
    text = (
        f"Hello {name},\n\n"
        f"Your Ambuja Neotia Channel Partner login code is {code}.\n"
        f"It expires in {minutes} minutes.\n\n"
        "If you didn't try to log in, you can ignore this email.\n"
    )
    html = f"""\
<div style="font-family:Arial,Helvetica,sans-serif;max-width:480px;margin:0 auto;color:#14293B">
  <div style="background:#1C4F78;border-bottom:3px solid #F7941D;padding:18px 24px;color:#fff;font-size:18px;font-weight:bold">
    AmbujaNeotia Partner360
  </div>
  <div style="padding:24px">
    <p>Hello {escape(name)},</p>
    <p>Your Channel Partner login code is:</p>
    <p style="font-size:30px;font-weight:bold;letter-spacing:6px;color:#1C4F78;margin:16px 0">{code}</p>
    <p>It expires in {minutes} minutes.</p>
    <p style="color:#5B6B7C;font-size:13px">If you didn't try to log in, you can ignore this email.</p>
  </div>
</div>"""
    email.send(to, subject, text, html)


class PushSender(Protocol):
    def send(self, token: str, title: str, body: str, data: dict) -> bool: ...


class ExpoPush:
    def send(self, token: str, title: str, body: str, data: dict) -> bool:
        settings = get_settings()
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if settings.expo_access_token:
            headers["Authorization"] = f"Bearer {settings.expo_access_token}"
        message = {"to": token, "sound": "default", "title": title, "body": body, "data": data}
        try:
            res = httpx.post(settings.expo_push_url, json=message, headers=headers, timeout=15)
            res.raise_for_status()
            ticket = res.json().get("data") or {}
        except (httpx.HTTPError, ValueError) as e:
            log.error("Expo push failed: %s", e)
            return False
        if ticket.get("status") != "ok":
            # e.g. DeviceNotRegistered: the app was uninstalled; nothing to retry.
            log.error("Expo push rejected: %s", ticket)
            return False
        return True


@lru_cache
def get_push() -> PushSender:
    return ExpoPush()


def send_lead_status(
    push: PushSender, token: str, lead_id: str, customer: str, project: str | None, status: str, site_visit: str | None = None,
    stage: str | None = None,
) -> bool:
    """Tells the broker their lead moved on (Salesforce reported a status or site visit change)."""
    where = f" ({project})" if project else ""
    visit = f" · site visit {site_visit}" if site_visit else ""
    # Once converted, the Opportunity stage is what moves; the lead status stays Qualified.
    shown = stage or status
    return push.send(token, "Lead update", f"{customer}{where}: {shown}{visit}",
                     {"type": LEAD_STATUS, "leadId": lead_id, "status": status, "opportunityStage": stage, "siteVisitDate": site_visit})


def send_withdrawal_update(push: PushSender, token: str, withdrawal_id: int, lead_id: str, customer: str | None, rupees: float,
                           status: str, reference: str | None = None, reason: str | None = None, opened: float = 0) -> bool:
    """Tells the broker their withdrawal request on a booking was approved, rejected (`reason`) or paid. `opened`: the
    rest of the booking's brokerage, if this payment made it withdrawable."""
    on = f" on {customer}'s booking" if customer else ""
    if status == "paid":
        title, body = "Brokerage paid", f"₹{rupees:,.2f}{on} has been transferred to you" + (f" (reference {reference})." if reference else ".")
        if opened:
            body += f" You can now request the remaining ₹{opened:,.2f}."
    elif status == "rejected":
        title, body = "Withdrawal request rejected", f"Your request for ₹{rupees:,.2f}{on} was rejected: {reason}"
    else:
        title, body = "Withdrawal request approved", f"Your request for ₹{rupees:,.2f}{on} is approved. You'll be told once it's paid."
    return push.send(token, title, body, {"type": WITHDRAWAL_UPDATE, "withdrawalId": withdrawal_id, "leadId": lead_id, "status": status})


def send_account_ready(push: PushSender, token: str, email: str, mobile: str) -> bool:
    return push.send(
        token,
        "Your account is ready",
        "Ambuja Neotia has set up your Channel Partner account. Tap to log in.",
        {"type": PARTNER_ADDED, "email": email, "mobile": mobile},
    )
