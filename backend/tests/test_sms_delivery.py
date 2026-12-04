"""Gupshup's delivery reports: what became of each login SMS."""

import json
from datetime import timedelta
from functools import partial
from urllib.parse import quote_plus

import httpx
import pytest

from app.db import SessionLocal, utcnow
from app.models import SmsMessage
from app.sms import GupshupSms, SmsError
from app.sms_delivery import callback_url, record_sent
from conftest import admin_token, bearer
from test_mobile_login import CONFIG

ID = "3562707498794989059-328736121207676738"


def send(reply=f"success | 919830012345 | {ID}", purpose="login"):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=reply)))
    GupshupSms(CONFIG, client=client, on_result=partial(record_sent, purpose)).send("9830012345", "482913 is your OTP")


def path():
    return callback_url().removeprefix("http://localhost:8000")


def latest(client):
    return client.get("/admin/settings/sms/messages", headers=bearer(admin_token(client))).json()["records"]


def test_accepted_then_delivered_by_get(client):
    send()
    [m] = latest(client)
    assert m["status"] == "accepted" and m["to"] == "******2345" and m["purpose"] == "login"
    q = {"externalId": ID, "deliveredTS": "1526347800000", "status": "SUCCESS", "cause": "SUCCESS", "phoneNo": "919830012345", "errCode": "000"}
    assert client.get(path(), params=q).status_code == 200
    [m] = latest(client)
    assert m["status"] == "delivered" and m["detail"] is None and m["reportedAt"]
    # A late failure report doesn't undo it.
    client.get(path(), params={**q, "status": "FAILURE", "cause": "DND_FAIL"})
    assert latest(client)[0]["status"] == "delivered"
    with SessionLocal() as db:  # the code and the number aren't kept
        row = db.query(SmsMessage).one()
        assert "482913" not in str(vars(row)) and "9830012345" not in str(vars(row))


@pytest.mark.parametrize("wrap", [lambda j: j, lambda j: "response=" + j, lambda j: "response=" + quote_plus(j), lambda j: json.dumps({"response": j})])
def test_failure_by_post_in_each_form(client, wrap):
    send()
    events = [{"externalId": ID, "eventType": "FAILED", "eventTs": 1526347800000, "destAddr": 919830012345, "srcAddr": "AMBNEO",
               "cause": " MSG_DOES_NOT_MATCH_TEMPLATE", "errCode": "038", "channel": "SMS", "noOfFrags": 1},
              {"externalId": "someone-else", "eventType": "DELIVERED"}]
    assert client.post(path(), content=wrap(json.dumps(events))).status_code == 200
    [m] = latest(client)
    assert m["status"] == "failed" and "approved DLT template" in m["detail"]


def test_refused_messages_are_listed_with_the_reason(client):
    with pytest.raises(SmsError):
        send("error | 102 | Authentication failed due to invalid userId or password.", "test")
    [m] = latest(client)
    assert m["status"] == "refused" and m["purpose"] == "test" and "user ID or password is wrong" in m["detail"]


def test_only_the_secret_address_works(client):
    send()
    q = {"externalId": ID, "status": "SUCCESS"}
    assert client.get("/webhooks/gupshup/sms/guess", params=q).status_code == 404
    assert client.post("/webhooks/gupshup/sms/guess", content="[]").status_code == 404
    assert latest(client)[0]["status"] == "accepted"
    assert client.post(path(), content="not json").status_code == 400
    assert client.get(path()).status_code == 200  # Gupshup checking the address
    assert client.get("/admin/settings/sms/messages").status_code == 401


def test_old_messages_are_deleted(client):
    send()
    with SessionLocal() as db:
        db.query(SmsMessage).one().created_at = utcnow() - timedelta(days=31)
        db.commit()
    send()
    assert len(latest(client)) == 1
