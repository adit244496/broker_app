"""
Login codes by SMS through Gupshup's Enterprise SMS API (DLT-registered sender and template), as in their "Enterprise
API Document" of 30 September 2020: section 5 (sending, errors), 7.5 (delivery reports: app/sms_delivery.py). Their 2FA API
(7.4) isn't used: we make and check the codes ourselves, the same for SMS, WhatsApp and email.
Which account is used (portal settings, else .env) is decided in app/sms_settings.py.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import get_settings

log = logging.getLogger("broker_app.sms")


# The characters an ordinary SMS can have (GSM 7-bit). Anything else, e.g. Hindi, \u20b9 or curly quotes, needs a Unicode SMS.
GSM = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿"
    "abcdefghijklmnopqrstuvwxyzäöñüà^{}\\[~]|€"
)

# Gupshup's error codes (section 5.5) an admin can do something about.
ERRORS = {
    "102": "The Gupshup user ID or password is wrong. Use the Enterprise SMS account's, not the WhatsApp account's. Don't keep trying: the account can get locked.",
    "103": "This Gupshup user ID doesn't exist.",
    "104": "This Gupshup account is disabled. Contact Gupshup support.",
    "105": "Gupshup says the mobile number isn't valid.",
    # Also its answer to a request with no account at all, so it's about the user ID, not the method.
    "106": "Gupshup doesn't recognise this user ID as an SMS API account. Ask Gupshup for the Enterprise SMS API user ID (usually 10 digits starting with 2000) and its password. The login for their website is a different one.",
    "110": "This sender ID isn't set up in the Gupshup account. Ask Gupshup to add it, or leave it empty to use the account's default.",
    "124": "The SMS pack of the Gupshup account has expired. It needs a recharge.",
    "171": "The Gupshup account isn't allowed to send this. Ask Gupshup to enable the API for it.",
    "175": "The Gupshup account can't send to international numbers.",
    "183": "The Gupshup account only sends within set hours. Ask Gupshup to allow login codes at any time.",
    "223": "Gupshup refused it because it's the same as the previous message. Try again.",
    "253": "The text doesn't match any template in the Gupshup account. Compare it with the approved DLT template, character by character.",
    "326": "The Gupshup account is set to encrypted requests only. Ask Gupshup to switch that off: the connection is already encrypted.",
}


def message_type(text: str) -> str:
    return "TEXT" if set(text) <= GSM else "Unicode_Text"


class SmsError(Exception):
    """Gupshup refused the message or couldn't be reached."""


class SmsSender(Protocol):
    def send(self, mobile: str, text: str) -> None:
        """`mobile` is a 10-digit Indian number."""
        ...


class ConsoleSms:
    """Development only: writes the SMS to the server log instead of sending it."""

    def send(self, mobile: str, text: str) -> None:
        log.warning("SMS to %s | %s", mobile, text)


class UnconfiguredSms:
    """Production without Gupshup credentials: refuse rather than log login codes."""

    def send(self, mobile: str, text: str) -> None:
        raise SmsError("SMS isn't set up: enter the Gupshup details in the admin portal (Settings -> SMS), or set them in .env.")


@dataclass(frozen=True)
class GupshupConfig:
    url: str
    userid: str
    password: str
    # Optional: Gupshup can also keep the sender ID and the DLT IDs with the account ("DLT Implementation details").
    sender_id: str
    entity_id: str
    template_id: str
    timeout: float


class GupshupSms:
    """
    https://docs.gupshup.io/docs/send-message-to-single-number. Sent as a form POST so the password
    stays out of URLs (and therefore out of proxy and httpx request logs).
    """

    def __init__(
        self, config: GupshupConfig, client: httpx.Client | None = None, on_result: Callable[[str, str | None, str | None], None] | None = None,
    ):
        """`on_result(mobile, message id, error)` is called after each attempt."""
        self.config = config
        self._client = client
        self._on_result = on_result

    def send(self, mobile: str, text: str) -> None:
        """Returns once Gupshup has accepted the message. Whether it's delivered comes later (app/sms_delivery.py)."""
        try:
            message_id = self._send(mobile, text)
        except SmsError as e:
            if self._on_result:
                self._on_result(mobile, None, str(e))
            raise
        if self._on_result:
            self._on_result(mobile, message_id, None)

    def _send(self, mobile: str, text: str) -> str | None:
        c = self.config
        data = {
            "method": "SendMessage",
            "send_to": f"91{mobile}",
            "msg": text,
            "msg_type": message_type(text),
            "userid": c.userid,
            "password": c.password,
            "auth_scheme": "plain",
            "v": "1.1",
            "format": "text",
            "mask": c.sender_id,
            "principalEntityId": c.entity_id,
            "dltTemplateId": c.template_id,
        }
        data = {k: v for k, v in data.items() if v}  # the optional ones left empty aren't sent
        try:
            if self._client:
                res = self._client.post(c.url, data=data, timeout=c.timeout)
            else:
                res = httpx.post(c.url, data=data, timeout=c.timeout)
            res.raise_for_status()
        except httpx.HTTPError as e:
            log.error("Gupshup SMS to %s failed: %s", _mask(mobile), type(e).__name__)
            raise SmsError("Couldn't reach the SMS service.") from e
        # "success | 919830012345 | 728014710863298817-1234567890" or "error | 102 | Authentication failed due to ..."
        reply = res.text.strip()
        parts = [x.strip() for x in reply.split("|")]
        if parts[0].lower() != "success":
            log.error("Gupshup refused SMS to %s: %s", _mask(mobile), reply[:200])
            code = parts[1] if len(parts) > 1 else ""
            known = ERRORS.get(code)
            raise SmsError(f"{known} (Gupshup error {code})" if known else f"The SMS service refused the message: {reply[:160]}")
        message_id = parts[2][:80] if len(parts) > 2 else None
        # What Gupshup support asks for when a message doesn't arrive.
        log.info("Gupshup accepted SMS to %s, message id %s", _mask(mobile), message_id)
        return message_id


def _mask(mobile: str) -> str:
    return f"******{mobile[-4:]}"


def gupshup_config() -> GupshupConfig | None:
    s = get_settings()
    values = (s.gupshup_userid, s.gupshup_password, s.gupshup_sender_id, s.gupshup_entity_id, s.gupshup_template_id)
    if s.sms_provider != "gupshup" or not s.gupshup_userid or not s.gupshup_password:
        return None
    return GupshupConfig(s.gupshup_url, *values, timeout=s.gupshup_timeout_seconds)
