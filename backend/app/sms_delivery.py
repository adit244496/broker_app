"""
What happened to each login SMS. Gupshup accepting a message only means it was queued: operators can still drop it, most
often because the text doesn't match the DLT template. Gupshup reports the outcome to our address (Enterprise API
document, section 7.5), which an admin pastes into the Gupshup account (Settings -> SMS shows it and the latest results).

Never stores the text (it has the login code) or the full number. Kept for 30 days.
"""

import hashlib
import hmac
import json
import logging
from datetime import timedelta
from urllib.parse import unquote_plus

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal, as_utc, utcnow
from app.models import SmsMessage

log = logging.getLogger("broker_app.sms")

KEEP_DAYS = 30
ACCEPTED, REFUSED, DELIVERED, FAILED, UNKNOWN = "accepted", "refused", "delivered", "failed", "unknown"

# "Cause Explanation" in Gupshup's document, with what to do about it.
CAUSES = {
    "ABSENT_SUBSCRIBER": "The phone was switched off or out of coverage.",
    "CALL_BARRED": "The number blocks messages from unknown senders.",
    "UNKNOWN_SUBSCRIBER": "The number doesn't exist.",
    "SERVICE_DOWN": "The mobile operator's service was down for a moment.",
    "SYSTEM_FAILURE": "The mobile operator had a problem.",
    "DND_FAIL": "The number is on Do Not Disturb. Ask Gupshup to send login codes as transactional (OTP) messages.",
    "DND_TIMEOUT": "The number's Do Not Disturb status couldn't be checked in time.",
    "BLOCKED": "The number is blocked.",
    "BLOCKED_FOR_USER": "The number is blocked for this Gupshup account.",
    "OUTSIDE_WORKING_HOURS": "Outside the sending hours set for the Gupshup account. Ask Gupshup to allow login codes at any time.",
    "BLOCKED_MASK": "The sender ID is blocked. Ask Gupshup to enable it.",
    "INBOXFULL": "The phone's inbox is full.",
    "CONGESTION": "The mobile network was busy.",
    "DEFERRED": "The mobile operator put it off and didn't deliver it.",
    "SMSCTIMEDOUT": "The mobile operator didn't answer in time.",
    "NO_ACK_FROM_OPERATOR": "The mobile operator didn't confirm it.",
    "MSG_DOES_NOT_MATCH_TEMPLATE": "The text doesn't match the approved DLT template. Compare the template text and template ID with the DLT portal, character by character.",
}


def callback_token() -> str:
    """The secret part of the callback address: Gupshup can't sign its calls."""
    return hmac.new(get_settings().secret_key.encode(), b"gupshup-sms-delivery", hashlib.sha256).hexdigest()[:40]


def callback_url() -> str:
    return f"{get_settings().public_base_url}/webhooks/gupshup/sms/{callback_token()}"


def record_sent(purpose: str, mobile: str, message_id: str | None, error: str | None) -> None:
    """After each attempt to send. In its own transaction, and never in the way of the login."""
    try:
        with SessionLocal() as db:
            db.execute(delete(SmsMessage).where(SmsMessage.created_at < utcnow() - timedelta(days=KEEP_DAYS)))
            db.add(SmsMessage(external_id=message_id, purpose=purpose, mobile_end=mobile[-4:], status=REFUSED if error else ACCEPTED,
                              cause=error[:300] if error else None))
            db.commit()
    except Exception:
        log.exception("Couldn't record an SMS")


def parse_post(body: bytes) -> list[dict]:
    """The events in a POST: a JSON array, bare or as `response=[...]` (form encoded or not). Raises ValueError."""
    text = body.decode("utf-8", "replace").strip()
    if text.startswith("response="):
        text = text.removeprefix("response=").strip()
        if not text.startswith("["):
            text = unquote_plus(text)
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("response", [data])
        if isinstance(data, str):
            data = json.loads(data)
    return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []


def apply_report(db: Session, event: dict) -> bool:
    """One delivery report, from the GET's or the POST's fields. False if it isn't about one of our messages. Caller commits."""
    external_id = str(event.get("externalId") or "").strip()
    message = db.scalar(select(SmsMessage).where(SmsMessage.external_id == external_id)) if external_id else None
    if not message:
        return False
    said = str(event.get("status") or event.get("eventType") or "").strip().upper()
    cause = str(event.get("cause") or "").strip().upper()[:60]
    if said in ("SUCCESS", "DELIVERED", "DELIVRD"):
        status = DELIVERED
    elif said in ("FAILURE", "FAILED", "FAIL", "UNDELIV"):
        status = FAILED
    else:
        status = UNKNOWN
    if message.status == DELIVERED:
        return True  # final: a late or repeated report doesn't undo it
    message.status, message.cause, message.reported_at = status, None if status == DELIVERED else cause or None, utcnow()
    if status != DELIVERED:
        log.warning("SMS to ******%s not delivered: %s %s", message.mobile_end, said, cause)
    return True


def latest(db: Session, limit: int = 10) -> list[dict]:
    """For the portal, newest first."""
    rows = db.scalars(select(SmsMessage).order_by(SmsMessage.id.desc()).limit(limit))
    return [
        {
            "id": m.id, "to": f"******{m.mobile_end}", "purpose": m.purpose, "status": m.status,
            # Refusals already have a readable reason; reports have Gupshup's cause name.
            "detail": CAUSES.get(m.cause or "", m.cause), "sentAt": as_utc(m.created_at).isoformat(),
            "reportedAt": as_utc(m.reported_at).isoformat() if m.reported_at else None,
        }
        for m in rows
    ]
