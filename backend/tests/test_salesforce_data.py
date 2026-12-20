"""Settings -> Salesforce: the org connected, and removing data recorded against another org (e.g. the test sandbox)."""

from datetime import datetime, timezone

from app.db import SessionLocal
from app.models import (
    HEAD,
    AuditLog,
    Booking,
    BrokerCredential,
    LeadRecord,
    PartnerRecord,
    ProjectBrokerage,
    ProjectMedia,
    Withdrawal,
)
from app.project_media import media_dir
from conftest import ABC_EMAIL, admin_token, bearer, broker_token
from test_sales_managers import add_manager

OLD_BROKER = "001OLDSANDBOX00AAA"
OLD_PROJECT = "a0OLDSANDBOX000AAA"
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def lead(id_: str, partner: str, project: str) -> LeadRecord:
    return LeadRecord(id=id_, partner_id=partner, project_id=project, last_name="Sen", mobile="9830099999", fields="{}")


def seed(sf, abc_id: str) -> str:
    """Old-org data next to data the mock org has. Returns a project the org lists."""
    real_project = sf.list_projects()[0]["Id"]
    (media_dir() / "old-cover.jpg").write_bytes(b"jpg")
    with SessionLocal() as db:
        db.add(PartnerRecord(sf_account_id=OLD_BROKER, mobile="9000000001", name="Sandbox Broker", status="Active"))
        db.add(BrokerCredential(sf_account_id=OLD_BROKER, password_hash="x"))
        db.add_all([
            lead("00QOLDBROKER0000AA", OLD_BROKER, real_project),
            lead("00QOLDPROJECT000AA", abc_id, OLD_PROJECT),
            lead("00QKEEP000000000AA", abc_id, real_project),
        ])
        db.flush()
        db.add(Booking(lead_id="00QOLDBROKER0000AA", partner_id=OLD_BROKER, project_id=real_project, booked_at=NOW))
        db.flush()
        db.add(Withdrawal(lead_id="00QOLDBROKER0000AA", partner_id=OLD_BROKER, amount=100))
        db.add(ProjectBrokerage(sf_project_id=OLD_PROJECT, brokerage_bp=200))
        db.add(ProjectBrokerage(sf_project_id=real_project, brokerage_bp=300))
        db.add(ProjectMedia(sf_project_id=OLD_PROJECT, cover_file="old-cover.jpg"))
        db.commit()
    return real_project


def test_shows_the_org_and_removes_what_it_doesnt_have(client, mail, sf):
    admin = bearer(admin_token(client))
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    abc_id = client.get("/me", headers=broker).json()["Id"]
    real_project = seed(sf, abc_id)

    status = client.get("/admin/settings/salesforce", headers=admin).json()
    assert status["connected"] and status["org"]["orgId"] == "00DMOCK0000000000A" and status["recordedOrg"] is None
    old = status["notInOrg"]
    assert old["brokers"]["count"] == 1 and old["brokers"]["items"][0]["name"] == "Sandbox Broker"
    assert old["brokers"]["activity"] == {"leads": 1, "leadRequests": 0, "bookings": 1, "withdrawals": 1}
    assert old["projects"]["count"] == 1 and old["projects"]["items"][0]["hasSetup"]
    assert status["totals"]["leads"] == 3

    # Must be confirmed and chosen.
    assert client.post("/admin/settings/salesforce/clean", json={"brokers": True, "confirm": "no"}, headers=admin).status_code == 400
    assert client.post("/admin/settings/salesforce/clean", json={"confirm": "DELETE"}, headers=admin).status_code == 400

    # Brokers first: the sandbox broker goes, with their lead, booking and withdrawal. Projects stay.
    res = client.post("/admin/settings/salesforce/clean", json={"brokers": True, "confirm": "DELETE"}, headers=admin)
    assert res.status_code == 200, res.text
    assert res.json()["removed"] == {"brokers": 1, "projects": 0, "leads": 1, "leadRequests": 0, "bookings": 1, "withdrawals": 1}
    with SessionLocal() as db:
        assert db.get(PartnerRecord, OLD_BROKER) is None and db.get(BrokerCredential, OLD_BROKER) is None
        assert db.query(Withdrawal).count() == 0 and db.query(Booking).count() == 0
        assert db.get(ProjectBrokerage, OLD_PROJECT) is not None
    after = res.json()["status"]
    assert after["notInOrg"]["brokers"]["count"] == 0
    assert after["recordedOrg"]["orgId"] == "00DMOCK0000000000A" and after["recordedOrg"]["by"] == "Portal Admin"

    # Then the old project's setup and its lead; the org's own project keeps its brokerage.
    res = client.post("/admin/settings/salesforce/clean", json={"projects": True, "confirm": "delete"}, headers=admin)
    assert res.json()["removed"]["projects"] == 1 and res.json()["removed"]["leads"] == 1
    with SessionLocal() as db:
        assert db.get(ProjectBrokerage, OLD_PROJECT) is None and db.get(ProjectMedia, OLD_PROJECT) is None
        assert db.get(ProjectBrokerage, real_project).brokerage_bp == 300
        assert [r.id for r in db.query(LeadRecord)] == ["00QKEEP000000000AA"]
        assert db.query(AuditLog).filter_by(action="salesforce_data_cleaned").count() == 2
    assert not (media_dir() / "old-cover.jpg").exists()

    # The broker of this org still uses the app.
    assert client.get("/enquiries", headers=broker).status_code == 200

    # Starting the activity from scratch.
    res = client.post("/admin/settings/salesforce/clean", json={"allActivity": True, "confirm": "DELETE"}, headers=admin)
    assert res.json()["removed"]["leads"] == 1 and res.json()["status"]["totals"]["leads"] == 0


def test_refuses_when_salesforce_says_it_has_nothing(client, mail, sf, monkeypatch):
    admin = bearer(admin_token(client))
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    seed(sf, client.get("/me", headers=broker).json()["Id"])
    monkeypatch.setattr(sf, "partner_ids_in_salesforce", lambda fresh=False: set())
    res = client.post("/admin/settings/salesforce/clean", json={"brokers": True, "confirm": "DELETE"}, headers=admin)
    assert res.status_code == 409 and "no broker accounts" in res.json()["message"]

    def down():
        raise RuntimeError("Salesforce login failed (400): invalid_client")

    monkeypatch.setattr(sf, "connection_info", down)
    res = client.post("/admin/settings/salesforce/clean", json={"projects": True, "confirm": "DELETE"}, headers=admin)
    assert res.status_code == 409 and "invalid_client" in res.json()["message"]
    status = client.get("/admin/settings/salesforce", headers=admin).json()
    assert not status["connected"] and "invalid_client" in status["error"]
    with SessionLocal() as db:
        assert db.get(PartnerRecord, OLD_BROKER) is not None and db.query(LeadRecord).count() == 3


def test_confirming_the_org_and_org_changes(client, sf, monkeypatch):
    admin = bearer(admin_token(client))
    assert client.post("/admin/settings/salesforce/confirm-org", headers=admin).json()["recordedOrg"]["orgId"] == "00DMOCK0000000000A"
    monkeypatch.setattr(sf, "connection_info", lambda: {"orgId": "00DPROD", "instanceUrl": "https://x.my.salesforce.com", "loginUrl": "", "sandbox": False})
    assert client.get("/admin/settings/salesforce", headers=admin).json()["orgChanged"] is True


def test_admins_only(client):
    admin = bearer(admin_token(client))
    _, hod = add_manager(client, admin, "Hari", role=HEAD)
    assert client.get("/admin/settings/salesforce").status_code == 401
    assert client.get("/admin/settings/salesforce", headers=hod).status_code == 401
    assert client.post("/admin/settings/salesforce/clean", json={"allActivity": True, "confirm": "DELETE"}, headers=hod).status_code == 401


# ---------- Test accounts ----------

def test_production_refuses_test_accounts(client, mail, sf, monkeypatch):
    from app.config import get_settings

    from conftest import ABC_MOBILE

    broker = bearer(broker_token(client, mail, ABC_EMAIL))  # logged in while the account was in the org
    assert client.post("/auth/password", json={"newPassword": "Kolkata#2026"}, headers=broker).status_code == 204

    # Now the connected org doesn't have it: a sandbox account.
    monkeypatch.setattr(sf, "partner_ids_in_salesforce", lambda fresh=False: {"001SOMEONEELSE0AAA"})
    mail.sent.clear()
    res = client.post("/auth/otp/request", json={"email": ABC_EMAIL})
    assert res.status_code == 403 and "test account" in res.json()["message"] and mail.sent == []
    res = client.post("/auth/password-login", json={"mobile": ABC_MOBILE, "password": "Kolkata#2026"})
    assert res.status_code == 403 and "test account" in res.json()["message"]
    # Already logged in: still works.
    assert client.get("/me", headers=broker).status_code == 200

    # Salesforce can't say: nobody is locked out.
    monkeypatch.setattr(sf, "partner_ids_in_salesforce", lambda fresh=False: None)
    assert client.post("/auth/otp/request", json={"email": ABC_EMAIL}).status_code == 200

    # The test server lets them in.
    monkeypatch.setattr(sf, "partner_ids_in_salesforce", lambda fresh=False: set())
    monkeypatch.setattr(get_settings(), "environment_label", "TEST")
    assert broker_token(client, mail, ABC_EMAIL)


# ---------- Credentials in the portal ----------

def test_admins_save_test_and_use_salesforce_credentials(client, monkeypatch):
    from app.config import get_settings
    from app.salesforce import live
    from app.salesforce_settings import effective_settings
    from conftest import signed

    admin = bearer(admin_token(client))
    logins = []

    def fake_info(self):
        logins.append((self._s.salesforce_token_url, self._s.salesforce_client_id, self._s.salesforce_client_secret))
        sandbox = "test.salesforce.com" in self._s.salesforce_token_url
        return {"orgId": "00DSANDBOX" if sandbox else "00DPROD", "instanceUrl": "https://x", "loginUrl": "", "sandbox": sandbox}

    monkeypatch.setattr(live.LiveSalesforce, "connection_info", fake_info)
    url = "/admin/settings/salesforce/credentials"

    view = client.get(url, headers=admin).json()
    assert view["active"] is None and view["sets"]["sandbox"] == {"saved": False, "loginUrl": "https://test.salesforce.com"}

    # Only Salesforce's own login hosts get the secret.
    bad = client.put(f"{url}/production", json={"loginUrl": "https://evil.example.com", "clientId": "id", "clientSecret": "s"}, headers=admin)
    assert bad.status_code == 422
    assert client.put(f"{url}/production", json={"clientId": "id"}, headers=admin).status_code == 400  # no secret yet
    assert client.put("/admin/settings/salesforce/use", json={"env": "sandbox"}, headers=admin).status_code == 400  # not saved

    body = {"loginUrl": "https://test.salesforce.com/", "clientId": "sandbox-id", "clientSecret": "sandbox-secret", "webhookSecret": "portal-hook"}
    res = client.put(f"{url}/sandbox", json=body, headers=admin)
    assert res.status_code == 200, res.text
    saved = res.json()["sets"]["sandbox"]
    assert saved["clientId"] == "sandbox-id" and saved["hasClientSecret"] and saved["hasWebhookSecret"]
    assert "sandbox-secret" not in res.text and "portal-hook" not in res.text

    # A blank secret keeps the saved one; the check says when the details reach the other kind of org.
    res = client.post(f"{url}/production/test", json={"loginUrl": "https://test.salesforce.com", "clientId": "x", "clientSecret": "y"}, headers=admin)
    assert res.json()["orgId"] == "00DSANDBOX" and "sandbox" in res.json()["warning"]
    res = client.post(f"{url}/sandbox/test", json={"clientId": "sandbox-id", "loginUrl": "https://test.salesforce.com"}, headers=admin)
    assert res.status_code == 200 and "warning" not in res.json()
    assert logins[-1] == ("https://test.salesforce.com/services/oauth2/token", "sandbox-id", "sandbox-secret")

    # In use from the next request: login, webhook secret.
    assert effective_settings().salesforce_client_id == get_settings().salesforce_client_id
    res = client.put("/admin/settings/salesforce/use", json={"env": "sandbox"}, headers=admin)
    assert res.status_code == 200 and res.json()["active"] == "sandbox"
    used = effective_settings()
    assert used.salesforce_mode == "live" and used.salesforce_client_secret == "sandbox-secret"
    body_bytes, headers = signed({"leadId": "00Q000000000001AAA", "status": "Working"})
    assert client.post("/webhooks/salesforce/lead-updated", content=body_bytes, headers=headers).status_code == 401  # .env's secret
    from app.security import webhook_signature
    headers["X-Signature"] = webhook_signature(body_bytes, "portal-hook")
    assert client.post("/webhooks/salesforce/lead-updated", content=body_bytes, headers=headers).status_code != 401

    # A set that can't log in isn't switched to.
    monkeypatch.setattr(live.LiveSalesforce, "connection_info", lambda self: (_ for _ in ()).throw(RuntimeError("invalid_client")))
    client.put(f"{url}/production", json={"clientId": "p", "clientSecret": "q"}, headers=admin)
    res = client.put("/admin/settings/salesforce/use", json={"env": "production"}, headers=admin)
    assert res.status_code == 400 and "invalid_client" in res.json()["message"]
    assert client.get(url, headers=admin).json()["active"] == "sandbox"

    # Back to .env.
    assert client.put("/admin/settings/salesforce/use", json={"env": None}, headers=admin).json()["active"] is None
    assert effective_settings() is get_settings()


def test_only_admins_see_credentials(client):
    admin = bearer(admin_token(client))
    _, hod = add_manager(client, admin, "Hari", role=HEAD)
    assert client.get("/admin/settings/salesforce/credentials", headers=hod).status_code == 401
    assert client.put("/admin/settings/salesforce/use", json={"env": None}, headers=hod).status_code == 401


# ---------- Each org's data, by the org the server uses ----------

def test_lists_show_the_connected_orgs_brokers_only(client, mail, sf, monkeypatch):
    admin = bearer(admin_token(client))
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    abc_id = client.get("/me", headers=broker).json()["Id"]
    seed(sf, abc_id)  # the sandbox broker has a booking and a waiting withdrawal
    with SessionLocal() as db:
        from app.models import LeadRequest
        db.add(LeadRequest(id="LRQOLD000000000001", partner_id=OLD_BROKER, project_id=OLD_PROJECT, last_name="Sen", mobile="9830088888", fields="{}"))
        db.commit()

    def seen():
        withdrawals = client.get("/admin/withdrawals?status=all", headers=admin).json()
        bookings = client.get("/admin/brokerage", headers=admin).json()
        requests = client.get("/admin/lead-requests", headers=admin).json()
        return (
            {w["partnerId"] for w in withdrawals["records"]} | {b["partnerId"] for b in bookings["records"]}
            | {r["Channel_Partner__c"] for r in requests["records"]},
            withdrawals["waiting"],
        )

    # Production: the mock org doesn't have the sandbox broker.
    assert seen() == (set(), 0)
    # Sandbox: it does.
    real = sf.partner_ids_in_salesforce()
    monkeypatch.setattr(sf, "partner_ids_in_salesforce", lambda fresh=False: real | {OLD_BROKER})
    assert seen() == ({OLD_BROKER}, 1)
    # Salesforce can't say: everything shows.
    monkeypatch.setattr(sf, "partner_ids_in_salesforce", lambda fresh=False: None)
    assert seen()[0] == {OLD_BROKER}


def test_salesforce_errors_say_what_happened(client, sf, monkeypatch):
    from app.salesforce.base import SalesforceError, SalesforceUnreachable

    def refused(*a, **k):
        raise SalesforceError("Account record type 'Channel Partner' not found")

    def down(*a, **k):
        raise SalesforceUnreachable("Salesforce request failed: timed out")

    monkeypatch.setattr(sf, "find_partner_by_mobile", refused)
    res = client.post("/auth/otp/request", json={"mobile": "8796545044"})
    assert res.status_code == 502 and "contact your Ambuja Neotia sales manager" in res.json()["message"]
    assert "not responding" not in res.json()["message"]

    monkeypatch.setattr(sf, "find_partner_by_mobile", down)
    assert "Salesforce is not responding" in client.post("/auth/otp/request", json={"mobile": "8796545044"}).json()["message"]

    # Staff see Salesforce's reason.
    monkeypatch.setattr(sf, "list_partners", refused)
    res = client.get("/admin/brokers", headers=bearer(admin_token(client)))
    assert res.status_code == 502 and "record type 'Channel Partner' not found" in res.json()["message"]
