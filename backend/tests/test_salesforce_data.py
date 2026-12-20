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
    monkeypatch.setattr(sf, "partner_ids_in_salesforce", lambda: set())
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
