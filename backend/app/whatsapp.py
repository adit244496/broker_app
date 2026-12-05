"""
Login codes on WhatsApp through Gupshup, using a Meta-approved Authentication template. Gupshup has two kinds of accounts:
- with an API key (api.gupshup.io): the template goes by its ID.
  https://docs.gupshup.io/reference/sending-authentication-template
- with a user ID and password (Enterprise gateway): the whole approved text is sent, and Gupshup matches it to the template.
  "Gupshup Messaging API" document for WhatsApp and their Postman collection.
"""

import json
import logging
from dataclasses import dataclass

from collections.abc import Callable

import httpx

from app.sms import message_type

log = logging.getLogger("broker_app.whatsapp")

TEMPLATE_URL = "https://api.gupshup.io/wa/api/v1/template/msg"


# on_result(mobile, Gupshup's message id, error): after each attempt, for the delivery log.
OnResult = Callable[[str, str | None, str | None], None]


class WhatsAppError(Exception):
    """Gupshup refused the message or couldn't be reached."""


@dataclass(frozen=True)
class GupshupWhatsAppConfig:
    api_key: str
    # The business number messages come from, with country code, e.g. 916292224947.
    source: str
    # The Gupshup app the number belongs to (src.name).
    app_name: str
    # Gupshup's ID of the approved Authentication template.
    template_id: str
    # Authentication templates with a "Copy code" button take the code twice: body, then button.
    code_in_button: bool = True
    url: str = TEMPLATE_URL
    timeout: float = 15


class GupshupWhatsApp:
    """Sends the login code with the Authentication template. The API key goes in a header, never the URL."""

    def __init__(self, config: GupshupWhatsAppConfig, client: httpx.Client | None = None, on_result: OnResult | None = None):
        self.config = config
        self._client = client
        self._on_result = on_result

    def send_code(self, mobile: str, code: str) -> None:
        """`mobile` is a 10-digit Indian number."""
        _reporting(self._on_result, mobile, lambda: self._send(mobile, code))

    def _send(self, mobile: str, code: str) -> str | None:
        c = self.config
        params = [code, code] if c.code_in_button else [code]
        data = {
            "channel": "whatsapp",
            "source": c.source,
            "destination": f"91{mobile}",
            "src.name": c.app_name,
            "template": json.dumps({"id": c.template_id, "params": params}),
        }
        headers = {"apikey": c.api_key}
        try:
            if self._client:
                res = self._client.post(c.url, data=data, headers=headers, timeout=c.timeout)
            else:
                res = httpx.post(c.url, data=data, headers=headers, timeout=c.timeout)
        except httpx.HTTPError as e:
            log.error("Gupshup WhatsApp to %s failed: %s", _mask(mobile), type(e).__name__)
            raise WhatsAppError("Couldn't reach the WhatsApp service.") from e
        try:
            body = res.json()
        except ValueError:
            body = {}
        status = str(body.get("status", "")).lower()
        # Accepted for delivery: 2xx with {"status": "success" | "submitted", "messageId": ...}.
        if res.is_success and status in ("success", "submitted"):
            return str(body.get("messageId") or "") or None
        message = str(body.get("message") or res.text or res.status_code)[:160]
        log.error("Gupshup refused WhatsApp to %s: %s %s", _mask(mobile), res.status_code, message)
        raise WhatsAppError(f"The WhatsApp service refused the message: {message}")


@dataclass(frozen=True)
class GatewayConfig:
    """An Enterprise WhatsApp account. It isn't the SMS account: Gupshup gives each channel its own user ID."""

    userid: str
    password: str
    # The approved text with {code} where the code goes, and the template's footer line, if it has one.
    body: str
    footer: str
    # The template has a "Copy code" button.
    code_in_button: bool
    # Mark a number as opted in when Gupshup refuses it for not being.
    auto_opt_in: bool
    url: str
    timeout: float = 15


# Gupshup's error codes for WhatsApp an admin can do something about.
GATEWAY_ERRORS = {
    "102": "The user ID or password is wrong. Use the WhatsApp account's, not the SMS account's. Don't keep trying: the account can get locked.",
    "103": "This user ID doesn't exist.",
    "104": "This Gupshup account is disabled. Contact Gupshup support.",
    "105": "Gupshup says the mobile number isn't valid.",
    "106": "Gupshup doesn't recognise this user ID as a WhatsApp API account. Ask Gupshup for the WhatsApp API user ID (usually 10 digits starting with 2000) and its password. The login for their website is a different one.",
    "315": "This number hasn't opted in to WhatsApp messages from the company. Switch on opting in below, or ask Gupshup how to opt in your brokers.",
    "318": "The text doesn't match any approved WhatsApp template. Compare it with the template in the Gupshup console, including any * signs.",
    "322": "This person has opted out of WhatsApp messages from the company.",
    "332": "The template's button isn't accepted this way. Check whether the template has a Copy code button.",
    "333": "The button doesn't match the approved template. Check whether the template has a Copy code button.",
}
NOT_OPTED_IN = "315"
ALREADY_OPTED_IN = "312"


class GatewayWhatsApp:
    """Sends the login code with a user ID and password, as a form POST so the password stays out of URLs and logs."""

    def __init__(self, config: GatewayConfig, client: httpx.Client | None = None, on_result: OnResult | None = None):
        self.config = config
        self._client = client
        self._on_result = on_result

    def send_code(self, mobile: str, code: str) -> None:
        """`mobile` is a 10-digit Indian number."""
        _reporting(self._on_result, mobile, lambda: self._send(mobile, code))

    def _send(self, mobile: str, code: str) -> str | None:
        c = self.config
        text = c.body.replace("{code}", code)
        data = {"method": "SendMessage", "send_to": f"91{mobile}", "msg": text, "msg_type": "HSM"}
        if c.code_in_button:
            # WhatsApp turns the Copy code button into a link with the code as its variable part.
            data["buttonUrlParam"] = code
        if c.footer:
            data["footer"] = c.footer
        if c.code_in_button or c.footer:
            data["isTemplate"] = "true"
        if message_type(text) != "TEXT":
            data["data_encoding"] = "Unicode_text"

        error, details = self._call(mobile, data)
        if error == NOT_OPTED_IN and c.auto_opt_in:
            opt_error, opt_details = self._call(mobile, {"method": "OPT_IN", "phone_number": f"91{mobile}", "channel": "WHATSAPP"})
            if opt_error and opt_error != ALREADY_OPTED_IN:
                self._refuse(mobile, opt_error, opt_details)
            error, details = self._call(mobile, data)
        if error:
            self._refuse(mobile, error, details)
        return details or None

    def _call(self, mobile: str, data: dict[str, str]) -> tuple[str | None, str]:
        """(error code, details), or (None, the message id) when Gupshup accepted it."""
        c = self.config
        data = {**data, "userid": c.userid, "password": c.password, "auth_scheme": "plain", "v": "1.1", "format": "json"}
        try:
            if self._client:
                res = self._client.post(c.url, data=data, timeout=c.timeout)
            else:
                res = httpx.post(c.url, data=data, timeout=c.timeout)
        except httpx.HTTPError as e:
            log.error("Gupshup WhatsApp to %s failed: %s", _mask(mobile), type(e).__name__)
            raise WhatsAppError("Couldn't reach the WhatsApp service.") from e
        # {"response": {"id": "3795...", "phone": "9198...", "details": "", "status": "success"}}, or the error code as id
        try:
            reply = res.json().get("response")
        except (ValueError, AttributeError):
            reply = None
        if not isinstance(reply, dict):
            return str(res.status_code), res.text[:160]
        if res.is_success and str(reply.get("status", "")).lower() == "success":
            return None, str(reply.get("id") or "")
        return str(reply.get("id") or res.status_code), str(reply.get("details") or "")[:160]

    def _refuse(self, mobile: str, error: str, details: str) -> None:
        log.error("Gupshup refused WhatsApp to %s: %s %s", _mask(mobile), error, details)
        known = GATEWAY_ERRORS.get(error)
        raise WhatsAppError(f"{known} (Gupshup error {error})" if known else f"The WhatsApp service refused the message: {error} {details}")


WhatsAppClient = GupshupWhatsApp | GatewayWhatsApp


def client_for(config: GupshupWhatsAppConfig | GatewayConfig, on_result: OnResult | None = None) -> WhatsAppClient:
    if isinstance(config, GatewayConfig):
        return GatewayWhatsApp(config, on_result=on_result)
    return GupshupWhatsApp(config, on_result=on_result)


def _reporting(on_result: OnResult | None, mobile: str, send: Callable[[], str | None]) -> None:
    """Sends, and tells `on_result(mobile, message id, error)` how it went."""
    try:
        message_id = send()
    except WhatsAppError as e:
        if on_result:
            on_result(mobile, None, str(e))
        raise
    if on_result:
        on_result(mobile, message_id, None)


def _mask(mobile: str) -> str:
    return f"******{mobile[-4:]}"
