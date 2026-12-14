"""SMS login codes through SMSCannon (API key), chosen in the portal instead of Gupshup."""

import json

import httpx
import pytest

from app.db import SessionLocal
from app.models import AppSetting, AuditLog
from app.sms import SmsCannonConfig, SmsCannonSms, SmsError
from app.sms_settings import get_sms, login_code_text
from conftest import admin_token, bearer

TEMPLATE = "{#var#} is your OTP to log in to the Ambuja Neotia Partners app. It is valid for 5 minutes. - Ambuja Neotia"
CANNON = {"provider": "smscannon", "apiKey": "ck_live_1234567890", "senderId": "ambneo", "templateId": "1207169900000000001",
          "template": TEMPLATE}
CONFIG = SmsCannonConfig("https://smscannon.com/api/api.php", "ck_live_1234567890", "AMBNEO", "1207169900000000001", timeout=5)


def cannon(reply: str, status: int = 200, seen: list | None = None) -> SmsCannonSms:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, text=reply)

    return SmsCannonSms(CONFIG, client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_request_matches_their_documentation():
    seen = []
    cannon('{"status":"success","msgid":"MSG123"}', seen=seen).send("9830012345", "482913 is your OTP")
    [req] = seen
    assert req.method == "POST" and str(req.url) == "https://smscannon.com/api/api.php"
    assert req.headers["Authorization"] == "Key ck_live_1234567890" and req.headers["Content-Type"] == "application/json"
    assert json.loads(req.content) == {"api_key": "ck_live_1234567890", "msg": "482913 is your OTP", "senderid": "AMBNEO",
                                       "templateID": "1207169900000000001", "coding": "1", "to": "9830012345", "callbackData": "cb"}


def test_unicode_text_is_sent_as_coding_2():
    seen = []
    cannon("ok", seen=seen).send("9830012345", "482913 আপনার OTP")
    assert json.loads(seen[0].content)["coding"] == "2"


@pytest.mark.parametrize("reply, message_id", [
    ('{"status":"success","msgid":"MSG123"}', "MSG123"),
    ('{"status":true,"data":{"message_id":"abc-1"}}', "abc-1"),
    ('[{"status":"OK","id":77}]', "77"),
    ("Message Submitted Successfully, ID: 99812", "Message Submitted Successfully, ID: 99812"),
])
def test_accepted_replies(reply, message_id):
    results = []
    sms = cannon(reply)
    sms._on_result = lambda *a: results.append(a)
    sms.send("9830012345", "482913 is your OTP")
    assert results == [("9830012345", message_id, None)] and sms.last_reply == reply


@pytest.mark.parametrize("reply, status, why", [
    ('{"status":"error","message":"Invalid template ID"}', 200, "Invalid template ID"),
    ('{"success":false,"msg":"Insufficient balance"}', 200, "Insufficient balance"),
    ('{"error":"Sender ID not approved"}', 200, "Sender ID not approved"),
    ("Invalid API Key", 200, "Invalid API Key"),
    ("Bad request", 500, "Bad request"),
    ("", 401, "API key"),
])
def test_refused_replies(reply, status, why):
    with pytest.raises(SmsError) as e:
        cannon(reply, status).send("9830012345", "482913 is your OTP")
    assert why in str(e.value)


def test_the_api_key_never_shows_in_the_reply():
    sms = cannon('{"status":"success","echo":"ck_live_1234567890"}')
    sms.send("9830012345", "482913 is your OTP")
    assert "ck_live_1234567890" not in sms.last_reply


def test_unreachable():
    def down(request):
        raise httpx.ConnectError("no route")

    sms = SmsCannonSms(CONFIG, client=httpx.Client(transport=httpx.MockTransport(down)))
    with pytest.raises(SmsError, match="Couldn't reach SMSCannon"):
        sms.send("9830012345", "482913 is your OTP")


def test_admin_saves_smscannon_and_codes_go_through_it(client, monkeypatch):
    admin = bearer(admin_token(client))
    res = client.put("/admin/settings/sms", json={**CANNON, "apiKey": ""}, headers=admin)
    assert res.status_code == 422 and "SMSCannon API key" in res.json()["message"]
    res = client.put("/admin/settings/sms", json={**CANNON, "templateId": ""}, headers=admin)
    assert res.status_code == 422 and "template ID" in res.json()["message"]

    view = client.put("/admin/settings/sms", json=CANNON, headers=admin).json()
    assert view["provider"] == "smscannon" and view["ready"] is True and view["hasApiKey"] is True and view["senderId"] == "AMBNEO"
    assert "ck_live" not in json.dumps(view)
    with SessionLocal() as db:
        assert "ck_live" not in db.get(AppSetting, "gupshup").value  # stored encrypted
        sms = get_sms(db)
        assert isinstance(sms, SmsCannonSms) and sms.config.api_key == "ck_live_1234567890"
        assert login_code_text(db, "482913").startswith("482913 is your OTP")

    # Saving again without the key keeps it.
    again = client.put("/admin/settings/sms", json={**CANNON, "apiKey": None, "senderId": "AMBNEP"}, headers=admin).json()
    assert again["ready"] is True and again["senderId"] == "AMBNEP"


def test_switching_providers_keeps_the_other_secret(client):
    admin = bearer(admin_token(client))
    gupshup = {"provider": "gupshup", "userid": "2000123456", "password": "s3cret-Pass", "senderId": "ambneo", "entityId": "",
               "templateId": "", "template": TEMPLATE}
    client.put("/admin/settings/sms", json=gupshup, headers=admin)
    client.put("/admin/settings/sms", json=CANNON, headers=admin)
    back = client.put("/admin/settings/sms", json={**gupshup, "password": None}, headers=admin).json()
    assert back["provider"] == "gupshup" and back["ready"] is True and back["userid"] == "2000123456"
    with SessionLocal() as db:
        assert get_sms(db).config.password == "s3cret-Pass"


def test_test_sms_shows_smscannons_reply(client, monkeypatch):
    admin = bearer(admin_token(client))
    client.put("/admin/settings/sms", json=CANNON, headers=admin)
    sent = []

    def fake_send(self, mobile, text):
        sent.append((mobile, text))
        self.last_reply = '{"status":"success","msgid":"MSG123"}'

    monkeypatch.setattr(SmsCannonSms, "send", fake_send)
    res = client.post("/admin/settings/sms/test", json={"mobile": "98300 12345"}, headers=admin).json()
    assert res["provider"] == "smscannon" and res["reply"] == '{"status":"success","msgid":"MSG123"}'
    assert sent[0][0] == "9830012345" and sent[0][1].startswith(res["code"])

    def refuse(self, mobile, text):
        raise SmsError("SMSCannon refused the message: Invalid template ID")

    monkeypatch.setattr(SmsCannonSms, "send", refuse)
    res = client.post("/admin/settings/sms/test", json={"mobile": "9830012345"}, headers=admin)
    assert res.status_code == 400 and "Invalid template ID" in res.json()["message"]
    with SessionLocal() as db:
        assert db.query(AuditLog).filter_by(action="sms_test_failed").count() == 1
