"""Google Play: brokers delete their account in the app; public Privacy policy and Delete account pages."""

from app.config import get_settings
from app.db import SessionLocal
from app.models import AuditLog, BrokerCredential, PartnerRecord
from conftest import ABC_EMAIL, ABC_MOBILE, ADMIN_EMAIL, bearer, broker_token


def test_broker_deletes_their_account(client, mail, sms):
    token = bearer(broker_token(client, mail, ABC_EMAIL))
    assert client.post("/auth/password", json={"newPassword": "Kolkata#2026"}, headers=token).status_code == 204
    other = bearer(broker_token(client, mail, ABC_EMAIL))  # a second phone
    mail.sent.clear()

    assert client.post("/auth/account/delete", headers=token).status_code == 204
    # Logged out everywhere, password gone.
    assert client.get("/enquiries", headers=token).status_code == 401
    assert client.get("/enquiries", headers=other).status_code == 401
    with SessionLocal() as db:
        [record] = db.query(PartnerRecord).filter(PartnerRecord.email == ABC_EMAIL).all()
        assert record.deletion_requested_at and record.push_token is None
        assert db.get(BrokerCredential, record.sf_account_id) is None
        assert db.query(AuditLog).filter_by(action="broker_account_deleted").count() == 1

    # The admins are told to finish it in Salesforce.
    [email] = [m for m in mail.sent if m["to"] == ADMIN_EMAIL]
    assert email["subject"].startswith("Account deletion request:") and "deactivate the Channel Partner account in Salesforce" in email["text"]

    # No more logins to it: no code is sent, and the password is gone.
    sms.sent.clear()
    for body in ({"mobile": ABC_MOBILE}, {"email": ABC_EMAIL}):
        res = client.post("/auth/otp/request", json=body)
        assert res.status_code == 403 and "deleted at your request" in res.json()["message"]
    assert sms.sent == []
    assert client.post("/auth/password-login", json={"email": ABC_EMAIL, "password": "Kolkata#2026"}).status_code in (400, 401, 403)


def test_needs_a_login(client):
    assert client.post("/auth/account/delete").status_code == 401


def test_public_pages(client, monkeypatch):
    page = client.get("/privacy")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "Privacy policy" in page.text and "AmbujaNeotia Partner360" in page.text and "Ambuja Neotia" in page.text
    assert "do not sell" in page.text and 'href="delete-account"' in page.text
    assert "sales manager" in page.text  # no contact set yet

    monkeypatch.setattr(get_settings(), "privacy_email", "privacy@example.com")
    monkeypatch.setattr(get_settings(), "app_name", "Neo <CP>")
    page = client.get("/delete-account")
    assert page.status_code == 200 and "Profile" in page.text and "Delete account" in page.text
    assert 'href="mailto:privacy@example.com"' in page.text
    assert "Neo &lt;CP&gt;" in page.text and "Neo <CP>" not in page.text
