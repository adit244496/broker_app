"""Every lead waits for an admin or a project's sales manager; duplicates are flagged with their history."""

import re
from datetime import timedelta

from app.config import get_settings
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
    """Adds these sales managers if needed, and makes them the project's."""
    known = {m["email"]: m["id"] for m in client.get("/admin/settings/sales-managers", headers=admin).json()["records"]}
    for m in managers:
        if m["email"] not in known:
            known[m["email"]] = client.post("/admin/settings/sales-managers", json=m, headers=admin).json()["id"]
    res = client.put(f"/admin/projects/{project}/sales-managers", json={"managerIds": [known[m["email"]] for m in managers]}, headers=admin)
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
    assert "9876501234" not in text  # reviewers see the customer's number masked
    for part in ("Asha", "Roy", "98XXXXXX34", "asha.roy@example.com", "Ambuja Neotia Riverside", "20 Dec 2026", "12 Lake Road, Kolkata",
                 "Channel Partner: ABC Broker", "Channel Partner mobile: 9830012345", f"Channel Partner email: {ABC_EMAIL}", "Submitted on: ",
                 f"Request no.: {req_id}"):
        assert part in text, part
    assert "DUPLICATE" not in text
    # Fields left empty are listed too.
    submit(client, broker, mobile="9876501299")
    assert "Not provided" in admin_emails(mail)[1]["text"]


def test_removed_admins_links_stop_working(client, mail):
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
    saved = set_managers(client, admin)
    assert [m["email"] for m in saved] == ["neha.ghosh@ambujaneotia.com", "ravi.jain@ambujaneotia.com"]
    projects = {p["Id"]: p for p in client.get("/admin/projects", headers=admin).json()["records"]}
    assert [m["name"] for m in projects[PROJECT]["salesManagers"]] == ["Neha Ghosh", "Ravi Jain"]
    assert projects["a0P001"]["salesManagers"] == []
    bad = client.put(f"/admin/projects/{PROJECT}/sales-managers", json={"managerIds": ["x"]}, headers=admin)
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
    # The broker's dashboard counts it apart from the leads in Salesforce.
    summary = client.get("/dashboard/summary", headers=broker).json()
    assert summary["rejectedLeads"] == 1 and summary["totalEnquiries"] == len(sf.list_enquiries(partner_id="001A1"))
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
    assert client.put(f"/admin/projects/{PROJECT}/sales-managers", json={"managerIds": []}, headers=broker).status_code == 401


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
    assert "Channel Partner: ABC Broker" in email["text"] and "Status: New" in email["text"]
    assert "2 leads for this customer." in email["text"] and "[THIS LEAD]" in email["text"]
    assert re.search(r"  - .* New · by Channel Partner App", email["text"])  # the existing lead's history

    [row] = client.get("/admin/lead-requests", headers=admin).json()["records"]
    assert row["Is_Duplicate"] is True and {d["label"] for d in row["Details"]} >= {"Channel Partner", "Submitted on"}
    [earlier] = [d for d in row["Linked_Leads"] if not d["current"]]
    assert earlier["id"] == original and earlier["broker"] == "ABC Broker" and earlier["steps"][0]["label"] == "New"

    # Approving without accepting the duplicate does nothing, in the portal and from the email.
    before = len(sf.list_enquiries())
    assert client.post(f"/admin/lead-requests/{req_id}/approve", headers=admin).status_code == 409
    token = token_of(email)
    page = client.get(f"/lead-review?token={token}&action=approve").text
    assert "DUPLICATE LEAD" in page and "ABC Broker" in page and "Approve this lead too" in page
    plain = client.post("/lead-review", data={"token": token, "decision": "approve"})
    assert plain.status_code == 409 and "already registered" in plain.text and "Approve this lead too" in plain.text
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
    for req_id in (first, second):  # both see each other
        assert rows[req_id]["Is_Duplicate"] is True and {d["id"] for d in rows[req_id]["Linked_Leads"]} == {first, second}

    client.post(f"/admin/lead-requests/{first}/reject", json={"reason": "Wrong project"}, headers=admin)
    [row] = client.get("/admin/lead-requests", headers=admin).json()["records"]
    assert row["Is_Duplicate"] is False and row["Linked_Leads"][-1]["steps"][-1]["note"] == "Wrong project"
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
    assert first.status_code == 409 and "00QC6000000XyZwVAK" in first.text and "Approve this lead too" in first.text
    [row] = client.get("/admin/lead-requests", headers=admin).json()["records"]
    assert row["Is_Duplicate"] is True and "salesforce" in {d["kind"] for d in row["Linked_Leads"]}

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


def test_with_a_lock_nobody_can_submit_the_customer_again_for_that_long(client, mail, sf, monkeypatch):
    monkeypatch.setattr(get_settings(), "lead_lock_days", 30)  # off by default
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
    assert alert["to"] == MANAGERS[0]["email"] and alert["subject"] == "Duplicate lead blocked: Asha Roy (98XXXXXX34)" and "9876501234" not in alert["text"]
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
        hods[name] = client.post("/admin/settings/sales-managers", json=body, headers=admin).json()["id"]
    portal = {n: bearer(client.post("/admin/auth/login", json={"email": f"{n}@ambujaneotia.com", "password": "a-long-password"}).json()["token"])
              for n in hods}
    res = client.put(f"/admin/projects/{PROJECT}/sales-managers", json={"managerIds": [hods["rina"], hods["arun"]]}, headers=admin)  # several per project
    assert [h["name"] for h in res.json()["salesManagers"]] == ["Arun", "Rina"]
    client.put("/admin/projects/a0P001/sales-managers", json={"managerIds": [hods["maya"]]}, headers=admin)
    assert client.put(f"/admin/projects/{PROJECT}/sales-managers", json={"managerIds": [9999]}, headers=admin).status_code == 400
    assert client.put(f"/admin/projects/{PROJECT}/sales-managers", json={"managerIds": []}, headers=portal["rina"]).status_code == 401

    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    req_id = submit(client, broker).json()["id"]
    assert sorted(m["to"] for m in approval_emails(mail)) == ["arun@ambujaneotia.com", "rina@ambujaneotia.com"]
    assert len(admin_emails(mail)) == 1
    assert [r["Id"] for r in client.get("/admin/lead-requests", headers=portal["rina"]).json()["records"]] == [req_id]
    assert client.get("/admin/lead-requests", headers=portal["maya"]).json()["records"] == []
    for action in ("approve", "reject"):
        assert client.post(f"/admin/lead-requests/{req_id}/{action}", json={"reason": "Not mine"}, headers=portal["maya"]).status_code == 404
    assert client.post(f"/admin/lead-requests/{req_id}/approve", headers=portal["arun"]).status_code == 200

    # Removed as a sales manager: off the project, also when added again later.
    client.delete(f"/admin/settings/sales-managers/{hods['rina']}", headers=admin)
    client.post("/admin/settings/sales-managers", json={"name": "Rina", "email": "rina@ambujaneotia.com"}, headers=admin)
    project = next(p for p in client.get("/admin/projects", headers=admin).json()["records"] if p["Id"] == PROJECT)
    assert [h["name"] for h in project["salesManagers"]] == ["Arun"]


def _visit(sf, lead_id, stage, date):
    """What Salesforce reported for a lead: its Opportunity stage and site visit date."""
    for e in sf._enquiries:
        if e["Id"] == lead_id:
            e.update(Status="Qualified", Opportunity_Stage=stage, Site_Visit_Date__c=date)


def _three_brokers(client, mail, sf):
    """ABC's and Prime Nest's leads are in Salesforce; Skyline's and Urban Key's submissions are waiting."""
    brokers = {n: bearer(broker_token(client, mail, f"contact@{n}.in")) for n in ("abcbroker", "primenestrealtors", "skylinerealty", "urbankeypartners")}
    abc = approved_lead(client, brokers["abcbroker"], LEAD)
    prime = approved_lead(client, brokers["primenestrealtors"], LEAD)
    _visit(sf, abc, "Visit Done", "2026-09-20")
    _visit(sf, prime, "Visit Done", "2026-09-12")
    mail.sent.clear()
    sky = submit(client, brokers["skylinerealty"], site_visit_date="2026-09-01").json()["id"]  # asked for, not a visit
    urban = submit(client, brokers["urbankeypartners"], project="a0P001").json()["id"]
    return brokers, abc, prime, sky, urban


def test_all_linked_leads_are_shown_with_the_first_site_visit_on_top(client, mail, sf):
    admin = bearer(admin_token(client))
    _, abc, prime, sky, urban = _three_brokers(client, mail, sf)
    rows = {r["Id"]: r for r in client.get("/admin/lead-requests", headers=admin).json()["records"]}
    for req_id in (sky, urban):
        linked = rows[req_id]["Linked_Leads"]
        assert {d["id"] for d in linked} == {abc, prime, sky, urban}
        assert linked[0]["id"] == prime and linked[0]["first"] == "done" and linked[0]["visit"] == {"state": "done", "date": "2026-09-12"}
        assert [d["id"] for d in linked if d["first"]] == [prime] and [d["id"] for d in linked if d["current"]] == [req_id]
    text = admin_emails(mail)[-1]["text"]
    assert "4 leads for this customer. Prime Nest Realtors had the first site visit (Done on 12 Sep 2026)." in text
    assert text.index("[FIRST SITE VISIT]") < text.index("[THIS LEAD]")


def test_pick_one_waiting_lead_and_the_others_are_rejected(client, mail, sf):
    admin = bearer(admin_token(client))
    brokers, _, _, sky, urban = _three_brokers(client, mail, sf)
    before = len(sf.list_enquiries())
    res = client.post(f"/admin/lead-requests/{sky}/approve", json={"acceptDuplicate": True, "rejectOthers": True}, headers=admin).json()
    assert res["othersRejected"] == 1 and len(sf.list_enquiries()) == before + 1
    lost = client.get(f"/enquiries/{urban}", headers=brokers["urbankeypartners"]).json()
    assert lost["Approval_Status"] == "Rejected" and "Skyline" not in str(lost)
    assert client.get("/admin/lead-requests", headers=admin).json()["records"] == []


def test_keep_an_existing_lead_and_reject_the_waiting_ones(client, mail, sf):
    admin = bearer(admin_token(client))
    _, _, prime, sky, _ = _three_brokers(client, mail, sf)
    before = len(sf.list_enquiries())
    res = client.post(f"/admin/lead-requests/{sky}/reject", headers=admin,
                      json={"reason": "Already registered", "rejectOthers": True, "keptLeadId": prime}).json()
    assert res["othersRejected"] == 1 and len(sf.list_enquiries()) == before
    assert client.get("/admin/lead-requests", headers=admin).json()["records"] == []


def test_pick_or_keep_from_the_email(client, mail, sf):
    _, _, prime, sky, urban = _three_brokers(client, mail, sf)
    token = token_of(admin_emails(mail)[-1])  # Urban Key's submission
    page = client.get(f"/lead-review?token={token}").text
    assert "FIRST SITE VISIT" in page and "Pick this lead and reject the other 1 waiting" in page and "Keep this lead and reject the 2 waiting" in page
    assert client.post("/lead-review", data={"token": token, "decision": "pick", "pick": prime}).status_code == 404  # not a waiting one
    done = client.post("/lead-review", data={"token": token, "decision": "pick", "pick": sky, "visit_date": "2030-03-01"})
    assert done.status_code == 200 and "Skyline Realty" in done.text
    with SessionLocal() as db:
        assert (db.get(LeadRequest, sky).status, db.get(LeadRequest, urban).status) == ("Approved", "Rejected")
        assert db.get(LeadRequest, sky).suggested_visit_date == "2030-03-01"


def test_a_picked_lead_salesforce_refuses_rejects_nobody(client, mail, sf, monkeypatch):
    from app.salesforce.base import SalesforceError

    admin = bearer(admin_token(client))
    _, _, _, sky, urban = _three_brokers(client, mail, sf)

    def down(*a, **k):
        raise SalesforceError("Salesforce is down")

    monkeypatch.setattr(sf, "create_enquiry", down)
    assert client.post(f"/admin/lead-requests/{sky}/approve", json={"acceptDuplicate": True, "rejectOthers": True}, headers=admin).status_code == 502
    assert {r["Id"] for r in client.get("/admin/lead-requests", headers=admin).json()["records"]} == {sky, urban}


def test_reviewers_of_one_project_do_not_reject_another_projects_lead(client, mail, sf):
    admin = bearer(admin_token(client))
    hod = client.post("/admin/settings/sales-managers", json={"name": "Rina", "email": "rina@ambujaneotia.com", "password": "a-long-password"}, headers=admin).json()["id"]
    client.put(f"/admin/projects/{PROJECT}/sales-managers", json={"managerIds": [hod]}, headers=admin)  # a0P002 only
    hod_h = bearer(client.post("/admin/auth/login", json={"email": "rina@ambujaneotia.com", "password": "a-long-password"}).json()["token"])
    _, _, _, sky, urban = _three_brokers(client, mail, sf)
    [row] = client.get("/admin/lead-requests", headers=hod_h).json()["records"]
    assert {d["id"]: d["canDecide"] for d in row["Linked_Leads"] if d["kind"] == "request"} == {sky: True, urban: False}

    manager = next(m for m in mail.sent if m["to"] == "rina@ambujaneotia.com")
    token = token_of(manager)
    assert "Waiting for the approvers of its project" in client.get(f"/lead-review?token={token}").text
    assert client.post("/lead-review", data={"token": token, "decision": "pick", "pick": urban}).status_code == 404
    res = client.post(f"/admin/lead-requests/{sky}/approve", json={"acceptDuplicate": True, "rejectOthers": True}, headers=hod_h)
    assert res.json()["othersRejected"] == 0
    with SessionLocal() as db:
        assert db.get(LeadRequest, urban).status == "Pending"


def test_what_the_block_counts_from_at_the_site_visit_stage():
    from app.lead_approvals import _blocks_from

    def at(stage, asked=None, scheduled=None, reached="2026-12-17T10:23:00+00:00"):
        e = {"Opportunity_Stage": stage, "Site_Visit_Date__c": scheduled}
        history = [{"OpportunityStage": stage, "CreatedDate": reached}] if reached else []
        return _blocks_from(e, history, {"state": "requested" if asked else None, "date": asked})

    assert at("Site Visit", asked="2026-12-19") == "2026-12-19"  # Salesforce sent no date: the one the broker asked for
    assert at("Site Visit", asked="2026-11-01") == "2026-12-17T10:23:00+00:00"  # unless the stage came later
    assert at("Site Visit", asked="2026-12-19", scheduled="2026-12-15") == "2026-12-15"
    assert at("site visit") == "2026-12-17T10:23:00+00:00"
    assert at("Qualification", asked="2026-12-19") is None


def test_first_visit_rules():
    from app.lead_approvals import _in_visit_order, _lead_visit

    def lead(**e):
        return {"Status": "New", **e}

    def step(day, stage, visit):
        return {"NewValue": "Qualified", "CreatedDate": f"2026-11-{day}T10:00:00+00:00", "OpportunityStage": stage, "SiteVisitDate": visit}

    field = "Preferred_Site_Visit_Date__c"
    # A revisit, or losing the customer later, doesn't change when the first visit was done.
    history = [step("05", "Site Visit", "2026-11-08"), step("09", "Visit Done", "2026-11-08"), step("15", "Closed Lost", "2026-11-25")]
    assert _lead_visit(lead(Opportunity_Stage="Closed Lost", Site_Visit_Date__c="2026-11-25"), history, field) == {"state": "done", "date": "2026-11-08"}
    # A date that only passed isn't a visit.
    assert _lead_visit(lead(Status="Visit confirmed", Site_Visit_Date__c="2026-11-01"), [], field)["state"] == "passed"
    assert _lead_visit(lead(Status="Visit confirmed", Site_Visit_Date__c="2030-11-01"), [], field)["state"] == "planned"
    assert _lead_visit(lead(**{field: "2030-01-01"}), [], field) == {"state": "requested", "date": "2030-01-01"}

    def item(name, state, day, active=True):
        return {"id": name, "active": active, "current": False, "submitted": "2026-10-01T00:00:00+00:00", "visit": {"state": state, "date": day}}

    order = _in_visit_order([item("asked", "requested", "2026-11-01"), item("done", "done", "2026-11-20"), item("passed", "passed", "2026-11-05")])
    assert order[0]["id"] == "done" and [d["first"] for d in order] == ["done", None, None]
    none_done = _in_visit_order([item("b", "planned", "2030-01-09"), item("a", "requested", "2030-01-02"), item("r", "requested", "2020-01-01", active=False)])
    assert none_done[0]["id"] == "a" and none_done[0]["first"] == "date" and none_done[-1]["id"] == "r"


def test_a_booked_customer_cant_be_submitted_again_for_any_project(client, mail, sf):
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    lead_id = approved_lead(client, abc, LEAD)
    _visit(sf, lead_id, "Booked", "2025-01-10")  # long ago: a booking blocks for good
    skyline = bearer(broker_token(client, mail, SKYLINE_EMAIL))
    for broker, project in ((skyline, PROJECT), (skyline, "a0P001"), (abc, "a0P001")):
        res = submit(client, broker, project=project)
        assert res.status_code == 409 and res.json()["message"] == "This customer is already registered with Ambuja Neotia."
        assert "ABC" not in res.text and lead_id not in res.text
    _visit(sf, lead_id, "Booking Cancelled", "2025-01-10")  # a cancelled booking doesn't count, nor a visit long ago
    assert submit(client, skyline).status_code == 201


def test_a_recent_site_visit_blocks_new_leads_for_the_days_admins_set(client, mail, sf):
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    skyline = bearer(broker_token(client, mail, SKYLINE_EMAIL))
    lead_id = approved_lead(client, abc, LEAD)
    visited = (utcnow() - timedelta(days=10)).astimezone(IST).date()
    _visit(sf, lead_id, "Visit Done", visited.isoformat())
    res = submit(client, skyline, project="a0P001")
    again = (visited + timedelta(days=30)).strftime("%d %b %Y")
    assert res.status_code == 409 and f"You can submit them again from {again}." in res.json()["message"]
    assert client.get("/admin/lead-requests", headers=bearer(admin_token(client))).json()["records"] == []

    # No need to wait for Visit Done: the Site Visit stage blocks too, until 30 days after the planned date.
    planned = (utcnow() + timedelta(days=2)).astimezone(IST).date()
    for stage in ("Site Visit", "Visit Confirmed"):
        _visit(sf, lead_id, stage, planned.isoformat())
        res = submit(client, skyline)
        assert res.status_code == 409 and (planned + timedelta(days=30)).strftime("%d %b %Y") in res.json()["message"], stage
    # Before that stage, or once the visit fell through, it doesn't.
    for stage in ("Qualification", "Closed Lost"):
        _visit(sf, lead_id, stage, planned.isoformat())
        assert submit(client, skyline).status_code == 201, stage

    # Admins set the number of days in the portal; 0 switches it off.
    admin = bearer(admin_token(client))
    _visit(sf, lead_id, "Visit Done", visited.isoformat())
    assert client.get("/admin/settings/lead-rules", headers=admin).json()["blockAfterVisitDays"] == 30  # from .env until saved
    saved = client.put("/admin/settings/lead-rules", json={"blockAfterVisitDays": 15}, headers=admin).json()
    assert saved["blockAfterVisitDays"] == 15 and saved["updatedBy"]
    res = submit(client, skyline, project="a0P001")
    assert res.status_code == 409 and (visited + timedelta(days=15)).strftime("%d %b %Y") in res.json()["message"]
    client.put("/admin/settings/lead-rules", json={"blockAfterVisitDays": 7}, headers=admin)
    assert submit(client, skyline, project="a0P001").status_code == 201  # visited 10 days ago
    client.put("/admin/settings/lead-rules", json={"blockAfterVisitDays": 0}, headers=admin)
    assert submit(client, bearer(broker_token(client, mail, "contact@primenestrealtors.in"))).status_code == 201

    for bad in (-1, 366, "soon"):
        assert client.put("/admin/settings/lead-rules", json={"blockAfterVisitDays": bad}, headers=admin).status_code == 422


def test_reviewers_only_see_masked_customer_mobiles(client, mail):
    admin = bearer(admin_token(client))
    abc = bearer(broker_token(client, mail, ABC_EMAIL))
    lead_id = approved_lead(client, abc, LEAD)
    submit(client, bearer(broker_token(client, mail, SKYLINE_EMAIL)))  # same customer, waiting

    leads = client.get("/admin/enquiries", params={"search": "9876501234"}, headers=admin)  # search by the full number
    [lead] = [e for e in leads.json()["records"] if e["Id"] == lead_id]
    assert lead["MobilePhone"] == "98XXXXXX34" and "9876501234" not in leads.text

    requests = client.get("/admin/lead-requests", headers=admin)
    [req] = requests.json()["records"]
    assert req["MobilePhone"] == "98XXXXXX34" and "9876501234" not in requests.text
    assert {"label": "Mobile", "value": "98XXXXXX34"} in req["Details"]
    assert req["Customer_Key"] == lead["Customer_Key"] and len(req["Customer_Key"]) == 16  # groups duplicates

    # The broker still sees their own customer's number in the app.
    mine = client.get("/enquiries", headers=abc).json()["records"]
    assert any(e["MobilePhone"] == "9876501234" for e in mine)
