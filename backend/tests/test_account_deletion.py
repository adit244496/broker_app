"""Google Play: brokers delete their account in the app; public Privacy policy and Delete account pages."""

from app.config import get_settings
from app.db import SessionLocal
from app.models import HEAD, AuditLog, BrokerCredential, PartnerRecord
from test_sales_managers import add_manager
from conftest import ABC_EMAIL, ABC_MOBILE, ADMIN_EMAIL, admin_token, bearer, broker_token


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


def test_an_admin_restores_a_deleted_account(client, mail, sf):
    admin = bearer(admin_token(client))
    token = bearer(broker_token(client, mail, ABC_EMAIL))
    with SessionLocal() as db:
        account_id = db.query(PartnerRecord).filter(PartnerRecord.email == ABC_EMAIL).one().sf_account_id
    assert client.post(f"/admin/brokers/{account_id}/restore", headers=admin).status_code == 409  # not deleted
    client.post("/auth/account/delete", headers=token)

    # Registering again is refused, with the way back.
    partner = sf.get_partner(account_id)
    fields = {"account_name": "ABC Again", "mobile": "9811155599", "email": ABC_EMAIL, "rera_no": "WBRERA/A/KOL/2026/000778",
              "pan": "abcde1235f", "cp_address": "1 Park Street, Kolkata"}
    for body in (fields, {**fields, "email": "new@abc.in", "mobile": partner["CP_Mobile__c"]}):
        res = client.post("/auth/register", json={"fields": body})
        assert res.status_code == 409 and "deleted at your request" in res.json()["message"] and "restore" in res.json()["message"]

    # The portal shows it, and the Deleted filter finds it.
    listed = client.get("/admin/brokers", headers=admin).json()["records"]
    assert next(b for b in listed if b["Id"] == account_id)["deletedAt"]
    assert sum(1 for b in listed if b["deletedAt"]) == 1
    assert [b["Id"] for b in client.get("/admin/brokers?deleted=true", headers=admin).json()["records"]] == [account_id]
    assert client.get(f"/admin/brokers/{account_id}", headers=admin).json()["deletedAt"]

    mail.sent.clear()
    res = client.post(f"/admin/brokers/{account_id}/restore", headers=admin)
    assert res.status_code == 200 and res.json()["deletedAt"] is None
    [email] = [m for m in mail.sent if m["to"] == ABC_EMAIL]
    assert "restored" in email["subject"]
    assert client.get(f"/admin/brokers/{account_id}", headers=admin).json()["deletedAt"] is None
    assert client.get("/admin/brokers?deleted=true", headers=admin).json()["records"] == []
    with SessionLocal() as db:
        assert db.query(AuditLog).filter_by(action="broker_account_restored", sf_account_id=account_id).count() == 1

    # They log in to the same account again, with a code.
    assert client.get("/enquiries", headers=bearer(broker_token(client, mail, ABC_EMAIL))).status_code == 200


def test_only_admins_restore(client, mail):
    admin = bearer(admin_token(client))
    client.post("/auth/account/delete", headers=bearer(broker_token(client, mail, ABC_EMAIL)))
    with SessionLocal() as db:
        account_id = db.query(PartnerRecord).filter(PartnerRecord.email == ABC_EMAIL).one().sf_account_id
    assert client.post(f"/admin/brokers/{account_id}/restore").status_code == 401
    _, rina = add_manager(client, admin, role=HEAD)
    assert client.post(f"/admin/brokers/{account_id}/restore", headers=rina).status_code == 401  # admin-only, like the other admin endpoints
