"""Delivery reports from Gupshup (Enterprise API document, section 7.5). The address has a secret part, as they aren't signed."""

import hmac
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

from app import sms_delivery
from app.deps import Db

router = APIRouter(prefix="/webhooks/gupshup", tags=["Gupshup delivery reports"], include_in_schema=False)
log = logging.getLogger("broker_app.sms")

MAX_BYTES = 100_000  # at most 20 events come at once


def _check(token: str) -> None:
    if not hmac.compare_digest(token.encode(), sms_delivery.callback_token().encode()):
        raise HTTPException(404, "Not found")


@router.get("/sms/{token}")
def delivery_report(token: str, request: Request, db: Db):
    """?externalId=...&deliveredTS=...&status=SUCCESS|FAILURE|UNKNOWN&cause=...&phoneNo=...&errCode=..."""
    _check(token)
    if sms_delivery.apply_report(db, dict(request.query_params)):
        db.commit()
    return PlainTextResponse("OK")


@router.post("/sms/{token}")
async def delivery_reports(token: str, request: Request, db: Db):
    """Up to 20 events: [{"externalId", "eventType": "DELIVERED"|"FAILED", "cause", "errCode", ...}]."""
    _check(token)
    if int(request.headers.get("content-length") or 0) > MAX_BYTES:
        raise HTTPException(413, "Too large")
    body = await request.body()
    try:
        events = sms_delivery.parse_post(body[:MAX_BYTES])
    except ValueError:
        log.warning("Gupshup delivery report not understood: %s", body[:200])
        raise HTTPException(400, "Expected a JSON array of events") from None
    for event in events:
        sms_delivery.apply_report(db, event)
    db.commit()
    return PlainTextResponse("OK")
