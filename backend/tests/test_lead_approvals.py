"""Every lead waits for an admin or a project's sales manager; duplicates are flagged with their history."""

import re
from datetime import timedelta

from app.db import SessionLocal, utcnow
from app.lead_approvals import IST
from app.models import AdminUser, LeadRecord, LeadRequest, LeadReviewLink
from conftest import ABC_EMAIL, ADMIN_EMAIL, admin_token, age, approved_lead, bearer, broker_token

SKYLINE_EMAIL = "contact@skylinerealty.in"  # Skyline Realty, 001A2, active
PROJECT = "a0P002"  # Ambuja Neotia Riverside
LEAD = {"first_name": "Asha", "last_name": "Roy", "mobile": "9876501234", "email": "asha.roy@example.com", "project": PROJECT,
        "site_visit_date": "2030-01-15"}
MANAGERS = [{"name": "Neha Ghosh", "email": "neha.ghosh@ambujaneotia.com"}, {"name": "Ravi Jain", "email": "ravi.jain@ambujaneotia.com"}]


def set_managers(client, admin, managers=MANAGERS, project=PROJECT):
    res = client.put(f"/admin/projects/{project}/sales-managers", json={"managers": managers}, headers=admin)
    assert res.status_code == 200, res.text
    return res.json()["salesManagers"]


def approval_emails(mail):
    """The sales managers' emails; admins get the same one (admin_emails)."""
    return [m for m in mail.sent if m["subject"].startswith("Lead approval needed") and m["to"] != ADMIN_EMAIL]


def admin_emails(mail):
    return [m for m in mail.sent if m["subject"].startswith("Lead approval needed") and m["to"] == ADMIN_EMAIL]


def token_of(message, action="approve"):
    return re.search(rf"token=([\w-]+)&action={action}", message["text"]).group(1)


def submit(client, broker, **changes):
    return client.post("/enquiries", headers=broker, json={"fields": {**LEAD, **changes}})


def test_without_sales_managers_the_admins_approve(client, mail, sf):
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    before = len(sf.list_enquiries())
    res = submit(client, broker)
    assert res.status_code == 201 and res.json()["pendingApproval"] is True
    assert len(sf.list_enquiries()) == before and approval_emails(mail) == []
    # The dashboard lists it under recent leads, but doesn't count it as a lead yet.
    summary = client.get("/dashboard/summary", headers=broker).json()
    assert summary["recentEnquiries"][0]["Id"] == res.json()["id"] and summary["totalEnquiries"] == len(sf.list_enquiries(partner_id="001A1"))

    [email] = admin_emails(mail)
    assert client.post("/lead-review", data={"token": token_of(email), "decision": "approve"}).status_code == 200
    assert len(sf.list_enquiries()) == before + 1
    with SessionLocal() as db:
        assert db.get(LeadRequest, res.json()["id"]).decided_by == "Portal Admin"


def test_email_has_every_detail(client, mail):
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    req_id = submit(client, broker, site_visit_date="2026-12-20", address="12 Lake Road, Kolkata").json()["id"]
    [email] = admin_emails(mail)
    assert email["subject"] == "Lead approval needed: Asha Roy (Ambuja Neotia Riverside)"
    text = email["text"]
    for part in ("Asha", "Roy", "9876501234", "asha.roy@example.com", "Ambuja Neotia Riverside", "20 Dec 2026", "12 Lake Road, Kolkata",
                 "Channel Partner: ABC Broker", "Channel Partner mobile: 9830012345", f"Channel Partner email: {ABC_EMAIL}", "Submitted on: ",
                 f"Request no.: {req_id}"):
        assert part in text, part
    assert "DUPLICATE" not in text
    # Fields left empty are listed too.
    submit(client, broker, mobile="9876501299")
    assert "Not provided" in admin_emails(mail)[1]["text"]


def test_one_email_per_person_and_removed_admins_links_stop_working(client, mail):
    admin = bearer(admin_token(client))
    set_managers(client, admin, [{"name": "Also Admin", "email": ADMIN_EMAIL}])
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    submit(client, broker)
    [email] = admin_emails(mail)
    with SessionLocal() as db:
        db.query(AdminUser).filter(AdminUser.email == ADMIN_EMAIL).one().is_active = False
        db.commit()
    assert client.get(f"/lead-review?token={token_of(email)}").status_code == 404
    assert client.post("/lead-review", data={"token": token_of(email), "decision": "approve"}).status_code == 404


def test_admin_sets_sales_managers_per_project(client):
    admin = bearer(admin_token(client))
    saved = set_managers(client, admin, MANAGERS + [{"name": "Neha again", "email": "NEHA.GHOSH@ambujaneotia.com"}])
    assert [m["email"] for m in saved] == ["neha.ghosh@ambujaneotia.com", "ravi.jain@ambujaneotia.com"]  # one per email
    projects = {p["Id"]: p for p in client.get("/admin/projects", headers=admin).json()["records"]}
    assert [m["name"] for m in projects[PROJECT]["salesManagers"]] == ["Neha Ghosh", "Ravi Jain"]
    assert projects["a0P001"]["salesManagers"] == []
    bad = client.put(f"/admin/projects/{PROJECT}/sales-managers", json={"managers": [{"name": "X", "email": "not-an-email"}]}, headers=admin)
    assert bad.status_code == 422
    assert set_managers(client, admin, []) == []


def test_lead_waits_for_a_sales_manager_who_approves_it_from_the_email(client, mail, sf, push):
    admin = bearer(admin_token(client))
    set_managers(client, admin)
    client.post("/auth/check-email", json={"email": ABC_EMAIL, "pushToken": "ExponentPushToken[abc]"})
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    created_before = len(sf.list_enquiries(partner_id="001A1"))

    res = submit(client, broker)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["pendingApproval"] is True and body["id"].startswith("LRQ")
    assert body["record"]["Visible_Status"] == "Awaiting approval"
    assert len(sf.list_enquiries(partner_id="001A1")) == created_before  # nothing in Salesforce yet

    sent = approval_emails(mail)
    assert sorted(m["to"] for m in sent) == ["neha.ghosh@ambujaneotia.com", "ravi.jain@ambujaneotia.com"]
    assert "Asha Roy" in sent[0]["subject"] and "Ambuja Neotia Riverside" in sent[0]["text"]
    assert "Channel Partner: ABC Broker" in sent[0]["text"] and "/lead-review?token=" in sent[0]["text"]

    # The broker sees it as waiting.
    mine = client.get("/enquiries", headers=broker).json()["records"]
    assert mine[0]["Id"] == body["id"] and mine[0]["Approval_Status"] == "Pending"
    assert client.get(f"/enquiries/{body['id']}", headers=broker).json()["FirstName"] == "Asha"
    assert client.get(f"/enquiries/{body['id']}/status-history", headers=broker).json()["records"][0]["NewValue"] == "Awaiting approval"
    # Another broker can't open it.
    other = bearer(broker_token(client, mail, SKYLINE_EMAIL))
    assert client.get(f"/enquiries/{body['id']}", headers=other).status_code == 404

    token = token_of(sent[0])
    page = client.get(f"/lead-review?token={token}&action=approve")
    assert page.status_code == 200 and "Approve lead" in page.text and "Asha" in page.text
    assert len(sf.list_enquiries(partner_id="001A1")) == created_before  # opening the link decides nothing

    done = client.post("/lead-review", data={"token": token, "decision": "approve"})
    assert done.status_code == 200 and "Approved" in done.text
    assert len(sf.list_enquiries(partner_id="001A1")) == created_before + 1
    with SessionLocal() as db:
        req = db.get(LeadRequest, body["id"])
        assert req.status == "Approved" and req.decided_by == "Neha Ghosh" and req.lead_id.startswith("00Q")
        assert db.get(LeadRecord, req.lead_id).partner_id == "001A1"
        assert all(link.used_at for link in db.query(LeadReviewLink))  # Ravi's link is retired too
    assert push.sent[-1]["title"] == "Lead approved"

    # The waiting entry is replaced by the real lead.
    ids = [e["Id"] for e in client.get("/enquiries", headers=broker).json()["records"]]
    assert body["id"] not in ids and req.lead_id in ids
    again = client.post("/lead-review", data={"token": token_of(sent[1]), "decision": "reject", "reason": "Too late"})
    assert "Already approved" in again.text and "Neha Ghosh" in again.text


def test_sales_manager_rejects_with_a_reason_the_broker_sees(client, mail, sf, push):
    admin = bearer(admin_token(client))
    set_managers(client, admin)
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    before = len(sf.list_enquiries())
    req_id = submit(client, broker).json()["id"]
    token = token_of(approval_emails(mail)[0], "reject")

    assert client.post("/lead-review", data={"token": token, "decision": "reject", "reason": ""}).status_code == 422
    res = client.post("/lead-review", data={"token": token, "decision": "reject", "reason": "Customer not interested in Riverside"})
    assert res.status_code == 200 and "Rejected" in res.text
    assert len(sf.list_enquiries()) == before  # never reached Salesforce

    lead = client.get(f"/enquiries/{req_id}", headers=broker).json()
    assert lead["Visible_Status"] == "Not approved" and lead["Rejection_Reason"] == "Customer not interested in Riverside"
    steps = client.get(f"/enquiries/{req_id}/status-history", headers=broker).json()["records"]
    assert steps[-1]["NewValue"] == "Not approved" and steps[-1]["Note"] == "Customer not interested in Riverside"
    # A rejected lead doesn't block submitting the customer again.
    assert submit(client, broker).status_code == 201


def test_admin_approves_or_rejects_from_the_portal(client, mail, sf):
    admin = bearer(admin_token(client))
    set_managers(client, admin)
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    first = submit(client, broker).json()["id"]
    second = submit(client, broker, mobile="9876501235", first_name="Bina").json()["id"]

    waiting = client.get("/admin/lead-requests", headers=admin).json()["records"]
    assert {r["Id"] for r in waiting} == {first, second} and waiting[0]["Channel_Partner__r"]["Name"] == "ABC Broker"

    res = client.post(f"/admin/lead-requests/{first}/approve", headers=admin)
    assert res.status_code == 200 and res.json()["record"]["Approval_Status"] == "Approved"
    assert res.json()["record"]["Lead_Id"].startswith("00Q")
    assert client.post(f"/admin/lead-requests/{first}/approve", headers=admin).status_code == 409
    assert client.post(f"/admin/lead-requests/{second}/reject", json={"reason": "no"}, headers=admin).status_code == 422
    assert client.post(f"/admin/lead-requests/{second}/reject", json={"reason": "Wrong project"}, headers=admin).status_code == 200
    assert client.get("/admin/lead-requests", headers=admin).json()["records"] == []
    assert len(client.get("/admin/lead-requests?status=", headers=admin).json()["records"]) == 2
    # The emailed links stop working once decided in the portal.
    token = token_of(approval_emails(mail)[0])
    assert "Already" in client.get(f"/lead-review?token={token}").text


def test_broker_cannot_use_lead_approval_admin_api(client, mail):
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    assert client.get("/admin/lead-requests", headers=broker).status_code == 401
    assert client.put(f"/admin/projects/{PROJECT}/sales-managers", json={"managers": []}, headers=broker).status_code == 401


def test_bad_and_expired_links(client, mail):
    admin = bearer(admin_token(client))
    set_managers(client, admin)
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    submit(client, broker)
    assert client.get("/lead-review?token=nope").status_code == 404
    with SessionLocal() as db:
        for link in db.query(LeadReviewLink):
            link.expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    token = token_of(approval_emails(mail)[0])
    assert client.get(f"/lead-review?token={token}").status_code == 410
    assert client.post("/lead-review", data={"token": token, "decision": "approve"}).status_code == 410


def test_duplicate_is_flagged_with_its_history_and_can_be_accepted(client, mail, sf, push):
    admin = bearer(admin_token(client))
    set_managers(client, admin, MANAGERS[:1])
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    original = approved_lead(client, abc, LEAD)
    age(sf, original, 31)
    mail.sent.clear()

    skyline = bearer(broker_token(client, mail, SKYLINE_EMAIL))
    res = submit(client, skyline, first_name="A.", project="a0P002")
    assert res.status_code == 201
    req_id = res.json()["id"]
    [email] = approval_emails(mail)
    assert email["subject"].startswith("Lead approval needed [DUPLICATE]: A. Roy")
    assert "DUPLICATE LEAD" in email["text"] and f"Lead: {original}" in email["text"]
    assert "Channel Partner: ABC Broker" in email["text"] and "Current status: New" in email["text"]
    assert re.search(r"  - .* New · by Channel Partner App", email["text"])  # the existing lead's history

    [row] = client.get("/admin/lead-requests", headers=admin).json()["records"]
    assert row["Is_Duplicate"] is True and {d["label"] for d in row["Details"]} >= {"Channel Partner", "Submitted on"}
    [earlier] = row["Earlier_Submissions"]
    assert earlier["id"] == original and earlier["broker"] == "ABC Broker" and earlier["steps"][0]["label"] == "New"

    # Approving without accepting the duplicate does nothing, in the portal and from the email.
    before = len(sf.list_enquiries())
    assert client.post(f"/admin/lead-requests/{req_id}/approve", headers=admin).status_code == 409
    token = token_of(email)
    page = client.get(f"/lead-review?token={token}&action=approve").text
    assert "DUPLICATE LEAD" in page and "ABC Broker" in page and "Approve duplicate anyway" in page
    plain = client.post("/lead-review", data={"token": token, "decision": "approve"})
    assert plain.status_code == 409 and "already registered" in plain.text and "Approve duplicate anyway" in plain.text
    assert len(sf.list_enquiries()) == before

    done = client.post("/lead-review", data={"token": token, "decision": "approve", "accept_duplicate": "true"})
    assert done.status_code == 200 and "Approved" in done.text
    assert len(sf.list_enquiries()) == before + 1
    with SessionLocal() as db:
        req = db.get(LeadRequest, req_id)
        assert req.status == "Approved" and req.duplicate_accepted and req.lead_id != original
        assert db.get(LeadRecord, req.lead_id).partner_id == "001A2" and db.get(LeadRecord, original).partner_id == "001A1"


def test_an_earlier_waiting_submission_is_a_duplicate_a_rejected_one_only_history(client, mail, sf):
    admin = bearer(admin_token(client))
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    skyline = bearer(broker_token(client, mail, SKYLINE_EMAIL))
    first = submit(client, abc).json()["id"]
    age(sf, first, 31)
    second = submit(client, skyline).json()["id"]
    rows = {r["Id"]: r for r in client.get("/admin/lead-requests", headers=admin).json()["records"]}
    assert rows[first]["Is_Duplicate"] is False  # it was there first
    assert rows[second]["Is_Duplicate"] is True and rows[second]["Earlier_Submissions"][0]["id"] == first

    client.post(f"/admin/lead-requests/{first}/reject", json={"reason": "Wrong project"}, headers=admin)
    [row] = client.get("/admin/lead-requests", headers=admin).json()["records"]
    assert row["Is_Duplicate"] is False and row["Earlier_Submissions"][0]["steps"][-1]["note"] == "Wrong project"
    assert client.post(f"/admin/lead-requests/{second}/approve", headers=admin).status_code == 200


def test_duplicate_only_salesforce_knows_is_flagged_on_approval(client, mail, sf, monkeypatch):
    from app.salesforce.base import DuplicateLead

    real, supported = sf.create_enquiry, []

    def create(fields, customer_name=None, endpoint_keys=None, allow_duplicate=False):
        if not (allow_duplicate and supported):
            raise DuplicateLead("Lead already exists", "00QC6000000XyZwVAK")
        return real(fields, customer_name, endpoint_keys, allow_duplicate)

    monkeypatch.setattr(sf, "create_enquiry", create)
    admin = bearer(admin_token(client))
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    req_id = submit(client, broker, mobile="9876508888").json()["id"]
    token = token_of(admin_emails(mail)[0])

    first = client.post("/lead-review", data={"token": token, "decision": "approve"})
    assert first.status_code == 409 and "00QC6000000XyZwVAK" in first.text and "Approve duplicate anyway" in first.text
    [row] = client.get("/admin/lead-requests", headers=admin).json()["records"]
    assert row["Is_Duplicate"] is True and row["Earlier_Submissions"][0]["kind"] == "salesforce"

    # Accepted, but Salesforce's API doesn't support that yet: still waiting, with the reason.
    blocked = client.post(f"/admin/lead-requests/{req_id}/approve", headers=admin, json={"acceptDuplicate": True})
    assert blocked.status_code == 502 and "allowDuplicate" in blocked.json()["message"]
    assert client.get(f"/enquiries/{req_id}", headers=broker).json()["Approval_Status"] == "Pending"

    supported.append(True)
    assert client.post("/lead-review", data={"token": token, "decision": "approve", "accept_duplicate": "true"}).status_code == 200


def test_lead_created_although_the_answer_was_lost_is_not_created_twice(client, mail, sf, monkeypatch):
    from app.salesforce.base import SalesforceError

    admin = bearer(admin_token(client))
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    req_id = submit(client, broker).json()["id"]
    calls = []

    def times_out(fields, customer_name=None, endpoint_keys=None, allow_duplicate=False):
        calls.append(1)
        raise SalesforceError("Salesforce request failed: timed out")

    monkeypatch.setattr(sf, "create_enquiry", times_out)
    assert client.post(f"/admin/lead-requests/{req_id}/approve", headers=admin).status_code == 502
    later = (utcnow() + timedelta(seconds=5)).isoformat()
    monkeypatch.setattr(sf, "broker_lead_statuses", lambda partner_id: [
        {"leadId": "00QC100000OLD00MAB", "mobile": "9876501234", "status": "New", "createdDate": "2026-01-01T00:00:00.000Z"},
        {"leadId": "00QC100000NEW00MAB", "mobile": "9876501234", "status": "New", "createdDate": later},
    ], raising=False)
    res = client.post(f"/admin/lead-requests/{req_id}/approve", headers=admin)
    assert res.status_code == 200 and res.json()["record"]["Lead_Id"] == "00QC100000NEW00MAB" and len(calls) == 1


def test_salesforce_failure_on_approval_keeps_the_lead_waiting(client, mail, sf, monkeypatch):
    from app.salesforce.base import SalesforceError

    admin = bearer(admin_token(client))
    set_managers(client, admin)
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    req_id = submit(client, broker).json()["id"]
    token = token_of(approval_emails(mail)[0])

    real = sf.create_enquiry

    def down(fields, customer_name=None, endpoint_keys=None, allow_duplicate=False):
        raise SalesforceError("Salesforce is down")

    monkeypatch.setattr(sf, "create_enquiry", down)
    res = client.post("/lead-review", data={"token": token, "decision": "approve"})
    assert res.status_code == 502 and "Salesforce is down" in res.text
    assert client.post(f"/admin/lead-requests/{req_id}/approve", headers=admin).status_code == 502
    with SessionLocal() as db:
        assert db.get(LeadRequest, req_id).status == "Pending"

    monkeypatch.setattr(sf, "create_enquiry", real)
    assert "didn't accept this lead last time" in client.get(f"/lead-review?token={token}").text
    assert client.post("/lead-review", data={"token": token, "decision": "approve"}).status_code == 200
    with SessionLocal() as db:
        req = db.get(LeadRequest, req_id)
        assert req.status == "Approved" and req.sync_error is None


def test_nobody_can_submit_the_customer_again_for_30_days(client, mail, sf):
    admin = bearer(admin_token(client))
    set_managers(client, admin, MANAGERS[:1])
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    skyline = bearer(broker_token(client, mail, SKYLINE_EMAIL))
    req_id = submit(client, abc).json()["id"]  # still waiting: locks too
    assert submit(client, skyline).status_code == 409
    client.post(f"/admin/lead-requests/{req_id}/approve", headers=admin)
    with SessionLocal() as db:
        lead_id = db.get(LeadRequest, req_id).lead_id
    age(sf, lead_id, 29)
    mail.sent.clear()

    again = (utcnow() + timedelta(days=1)).astimezone(IST).strftime("%d %b %Y")
    other = submit(client, skyline, project="a0P002")
    assert other.status_code == 409 and "already registered" in other.json()["message"] and again in other.json()["message"]
    assert "ABC" not in other.text and lead_id not in other.text
    own = submit(client, abc)
    assert own.status_code == 409 and "You have already submitted this customer" in own.json()["message"]
    # The project's sales managers hear of it; nothing is waiting for approval.
    alert = mail.sent[0]
    assert alert["to"] == MANAGERS[0]["email"] and alert["subject"] == "Duplicate lead blocked: Asha Roy (9876501234)"
    assert "Skyline Realty tried to submit" in alert["text"] and "Channel Partner: ABC Broker" in alert["text"]
    assert client.get("/admin/lead-requests", headers=admin).json()["records"] == []

    age(sf, lead_id, 31)
    res = submit(client, skyline)
    assert res.status_code == 201
    assert client.get("/admin/lead-requests", headers=admin).json()["records"][0]["Is_Duplicate"] is True


def test_a_rejected_lead_does_not_lock_the_customer(client, mail):
    admin = bearer(admin_token(client))
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    req_id = submit(client, abc).json()["id"]
    client.post(f"/admin/lead-requests/{req_id}/reject", json={"reason": "Wrong project"}, headers=admin)
    assert submit(client, bearer(broker_token(client, mail, SKYLINE_EMAIL))).status_code == 201


def test_reviewer_suggests_another_site_visit_date(client, mail, sf, push):
    admin = bearer(admin_token(client))
    client.post("/auth/check-email", json={"email": ABC_EMAIL, "pushToken": "ExponentPushToken[abc]"})
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    req_id = submit(client, broker).json()["id"]
    [row] = client.get("/admin/lead-requests", headers=admin).json()["records"]
    assert row["Requested_Visit_Date"] == "2030-01-15"

    url = f"/admin/lead-requests/{req_id}/approve"
    assert client.post(url, json={"visitDate": "2020-01-01"}, headers=admin).status_code == 422
    assert client.post(url, json={"visitDate": "soon"}, headers=admin).status_code == 422
    done = client.post(url, json={"visitDate": "2030-01-20"}, headers=admin).json()["record"]
    assert done["Suggested_Visit_Date"] == "2030-01-20"
    assert sf.get_enquiry(done["Lead_Id"])["Preferred_Site_Visit_Date__c"] == "2030-01-20"  # what Salesforce is given
    with SessionLocal() as db:
        fields = db.get(LeadRecord, done["Lead_Id"]).fields
    assert '"Preferred_Site_Visit_Date__c": "2030-01-15"' in fields and '"Suggested_Site_Visit_Date__c": "2030-01-20"' in fields
    assert push.sent[-1]["title"] == "Lead approved"


def test_reviewer_suggests_a_date_from_the_email(client, mail):
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    req_id = submit(client, broker).json()["id"]
    token = token_of(admin_emails(mail)[0])
    assert 'type="date"' in client.get(f"/lead-review?token={token}").text
    past = client.post("/lead-review", data={"token": token, "decision": "approve", "visit_date": "2020-01-01"})
    assert past.status_code == 422 and "can't be in the past" in past.text.replace("&#x27;", "'")
    assert client.post("/lead-review", data={"token": token, "decision": "approve", "visit_date": "2030-02-01"}).status_code == 200
    with SessionLocal() as db:
        assert db.get(LeadRequest, req_id).suggested_visit_date == "2030-02-01"


def test_hods_only_get_the_leads_of_their_projects(client, mail):
    admin = bearer(admin_token(client))
    hods = {}
    for name in ("rina", "arun", "maya"):
        body = {"name": name.title(), "email": f"{name}@ambujaneotia.com", "password": "a-long-password"}
        hods[name] = client.post("/admin/settings/hods", json=body, headers=admin).json()["id"]
    portal = {n: bearer(client.post("/admin/auth/login", json={"email": f"{n}@ambujaneotia.com", "password": "a-long-password"}).json()["token"])
              for n in hods}
    res = client.put(f"/admin/projects/{PROJECT}/hods", json={"hodIds": [hods["rina"], hods["arun"]]}, headers=admin)  # several per project
    assert [h["name"] for h in res.json()["hods"]] == ["Arun", "Rina"]
    client.put("/admin/projects/a0P001/hods", json={"hodIds": [hods["maya"]]}, headers=admin)
    assert client.put(f"/admin/projects/{PROJECT}/hods", json={"hodIds": [9999]}, headers=admin).status_code == 400
    assert client.put(f"/admin/projects/{PROJECT}/hods", json={"hodIds": []}, headers=portal["rina"]).status_code == 401

    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    req_id = submit(client, broker).json()["id"]
    assert sorted(m["to"] for m in approval_emails(mail)) == ["arun@ambujaneotia.com", "rina@ambujaneotia.com"]
    assert len(admin_emails(mail)) == 1
    assert [r["Id"] for r in client.get("/admin/lead-requests", headers=portal["rina"]).json()["records"]] == [req_id]
    assert client.get("/admin/lead-requests", headers=portal["maya"]).json()["records"] == []
    for action in ("approve", "reject"):
        assert client.post(f"/admin/lead-requests/{req_id}/{action}", json={"reason": "Not mine"}, headers=portal["maya"]).status_code == 404
    assert client.post(f"/admin/lead-requests/{req_id}/approve", headers=portal["arun"]).status_code == 200

    # Removed as an HOD: off the project, also when added again later.
    client.delete(f"/admin/settings/hods/{hods['rina']}", headers=admin)
    client.post("/admin/settings/hods", json={"name": "Rina", "email": "rina@ambujaneotia.com"}, headers=admin)
    project = next(p for p in client.get("/admin/projects", headers=admin).json()["records"] if p["Id"] == PROJECT)
    assert [h["name"] for h in project["hods"]] == ["Arun"]
