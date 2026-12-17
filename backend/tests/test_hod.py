"""HODs and admins are both emailed new registrations; either one approves or denies them. Sales managers only get a copy."""

import re
from datetime import timedelta

from app.db import SessionLocal, utcnow
from app.models import AuditLog, ReviewLink
from conftest import ADMIN_EMAIL, admin_token, bearer

BROKER = {
    "Name": "Test Realty",
    "CP_Mobile__c": "9811122233",
    "CP_Email__c": "hello@testrealty.in",
    "RERA_NO__c": "WBRERA/A/KOL/2026/000999",
    "PAN__c": "ABCDE1234F",
}


def add_hod(client, admin, name="Rina Sen", email="rina.sen@ambujaneotia.com", role="head", projects=("a0P002",)):
    body = {"name": name, "email": email, "role": role, "projectIds": list(projects)}
    res = client.post("/admin/settings/sales-managers", json=body, headers=admin)
    assert res.status_code == 201, res.text
    return res.json()


def review_emails(mail):
    """The HODs' emails; admins get the same one (admin_emails)."""
    return [m for m in mail.sent if m["subject"].startswith("New broker registration") and m["to"] != ADMIN_EMAIL]


def admin_emails(mail):
    return [m for m in mail.sent if m["subject"].startswith("New broker registration") and m["to"] == ADMIN_EMAIL]


def token_of(message, action="approve"):
    return re.search(rf"token=([\w-]+)&action={action}", message["text"]).group(1)


def register(client, mail):
    res = client.post("/auth/register", json=BROKER)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def status_in_app(client):
    return client.post("/auth/check-email", json={"email": BROKER["CP_Email__c"]}).json()["account"]


def test_admins_are_emailed_with_or_without_hods(client, mail):
    register(client, mail)
    assert review_emails(mail) == [] and len(admin_emails(mail)) == 1


def test_every_hod_is_emailed_with_approve_and_deny_links(client, mail):
    admin = bearer(admin_token(client))
    add_hod(client, admin)
    add_hod(client, admin, "Arun Das", "arun.das@ambujaneotia.com")
    register(client, mail)
    sent = review_emails(mail)
    assert sorted(m["to"] for m in sent) == ["arun.das@ambujaneotia.com", "rina.sen@ambujaneotia.com"]
    assert sent[0]["subject"] == "New broker registration: Test Realty"
    assert "http://localhost:8000/broker-review/review?token=" in sent[0]["text"] and "&action=deny" in sent[0]["text"]
    with SessionLocal() as db:  # only hashes are stored
        assert token_of(sent[0]) not in {link.token_hash for link in db.query(ReviewLink)}


def test_sales_managers_cannot_decide_registrations(client, mail):
    admin = bearer(admin_token(client))
    hod = add_hod(client, admin)
    register(client, mail)
    token = token_of(review_emails(mail)[0])
    # An HOD made sales manager: the links already emailed to them stop working.
    res = client.put(f"/admin/settings/sales-managers/{hod['id']}/role", json={"role": "sales_manager"}, headers=admin)
    assert res.json()["role"] == "sales_manager"
    assert client.post("/hod/review", data={"token": token, "decision": "approve"}).status_code == 404
    mail.sent.clear()
    other = {**BROKER, "CP_Mobile__c": "9811122244", "CP_Email__c": "other@testrealty.in"}
    assert client.post("/auth/register", json=other).status_code == 201
    [copy] = review_emails(mail)
    assert copy["to"] == hod["email"] and "token=" not in copy["text"] and len(admin_emails(mail)) == 1


def test_opening_the_link_does_not_decide(client, mail):
    admin = bearer(admin_token(client))
    add_hod(client, admin)
    register(client, mail)
    page = client.get(f"/hod/review?token={token_of(review_emails(mail)[0])}&action=approve")
    assert page.status_code == 200 and "Test Realty" in page.text and "Approve registration" in page.text
    assert status_in_app(client)["Partner_Status__c"] == "Pending Approval"


def test_an_hods_approval_creates_the_account(client, mail, sf):
    admin = bearer(admin_token(client))
    add_hod(client, admin)
    add_hod(client, admin, "Arun Das", "arun.das@ambujaneotia.com")
    account_id = register(client, mail)
    rina, arun = sorted(review_emails(mail), key=lambda m: m["to"], reverse=True)
    res = client.post("/hod/review", data={"token": token_of(rina), "decision": "approve", "projects": ["a0P002"]})
    assert res.status_code == 200 and "created in Salesforce" in res.text
    created = sf.find_partner_by_email(BROKER["CP_Email__c"])
    assert created["Approval_Status__c"] == "Approved" and created["Type"] == "Channel Partner" and created["Is_Broker__c"] == "Yes"
    assert status_in_app(client)["Partner_Status__c"] == "Active"
    # Everyone else's link, the admin's too, now just says who decided.
    for m in (arun, admin_emails(mail)[0]):
        assert "approved by Rina Sen" in client.get(f"/hod/review?token={token_of(m, 'deny')}&action=deny").text
    with SessionLocal() as db:
        assert [e.detail for e in db.query(AuditLog).filter_by(action="approve", sf_account_id=account_id)] == ["via HOD email"]


def test_an_admin_can_approve_without_waiting_for_the_hod(client, mail, sf):
    admin = bearer(admin_token(client))
    add_hod(client, admin)
    register(client, mail)
    res = client.post("/hod/review", data={"token": token_of(admin_emails(mail)[0]), "decision": "approve", "all_projects": "true"})
    assert "created in Salesforce" in res.text and sf.find_partner_by_email(BROKER["CP_Email__c"])
    assert "Already approved" in client.get(f"/hod/review?token={token_of(review_emails(mail)[0])}").text


def test_registrations_an_hod_already_approved_before_can_be_finished_by_either(client, mail):
    """Waiting for "the admin's final approval" when the two steps became one."""
    from app.models import Registration

    admin = bearer(admin_token(client))
    account_id = register(client, mail)
    with SessionLocal() as db:
        db.get(Registration, account_id).stage = "admin"
        db.commit()
    assert client.post(f"/admin/brokers/{account_id}/approve", json={"all": True}, headers=admin).json()["status"] == "Active"


def test_admin_can_reject_while_waiting_for_the_hod(client, mail, sf):
    admin = bearer(admin_token(client))
    add_hod(client, admin)
    account_id = register(client, mail)
    res = client.post(f"/admin/brokers/{account_id}/reject", json={"reason": "Not a real broker"}, headers=admin)
    assert res.status_code == 200 and status_in_app(client)["Partner_Status__c"] == "Rejected"
    assert sf.find_partner_by_email(BROKER["CP_Email__c"]) is None


def test_hod_denies_with_a_reason(client, mail):
    admin = bearer(admin_token(client))
    add_hod(client, admin)
    register(client, mail)
    token = token_of(review_emails(mail)[0], "deny")
    no_reason = client.post("/hod/review", data={"token": token, "decision": "deny", "reason": " "})
    assert no_reason.status_code == 422 and status_in_app(client)["Partner_Status__c"] == "Pending Approval"
    res = client.post("/hod/review", data={"token": token, "decision": "deny", "reason": "RERA number not found"})
    assert "Denied" in res.text
    account = status_in_app(client)
    assert account["Partner_Status__c"] == "Rejected" and account["Rejection_Reason__c"] == "RERA number not found"


def test_bad_expired_and_retired_links(client, mail):
    admin = bearer(admin_token(client))
    hod = add_hod(client, admin)
    register(client, mail)
    token = token_of(review_emails(mail)[0])
    assert client.get("/hod/review?token=not-a-real-token").status_code == 404

    with SessionLocal() as db:
        db.query(ReviewLink).update({"expires_at": utcnow() - timedelta(minutes=1)})
        db.commit()
    assert client.get(f"/hod/review?token={token}").status_code == 410
    assert client.post("/hod/review", data={"token": token, "decision": "approve"}).status_code == 410

    with SessionLocal() as db:
        db.query(ReviewLink).update({"expires_at": utcnow() + timedelta(days=1)})
        db.commit()
    assert client.delete(f"/admin/settings/sales-managers/{hod['id']}", headers=admin).status_code == 204
    assert client.post("/hod/review", data={"token": token, "decision": "approve"}).status_code == 404
    assert status_in_app(client)["Partner_Status__c"] == "Pending Approval"


def test_admin_decision_retires_the_hod_links(client, mail):
    admin = bearer(admin_token(client))
    add_hod(client, admin)
    account_id = register(client, mail)
    assert client.post(f"/admin/brokers/{account_id}/reject", json={"reason": "Duplicate firm"}, headers=admin).status_code == 200
    page = client.get(f"/hod/review?token={token_of(review_emails(mail)[0])}")
    assert "rejected by Portal Admin" in page.text


HOD_PASSWORD = "rina-first-password"


def hod_login(client, password=HOD_PASSWORD):
    return client.post("/admin/auth/login", json={"email": "rina.sen@ambujaneotia.com", "password": password})


def test_hod_without_a_password_cannot_sign_in(client):
    admin = bearer(admin_token(client))
    hod = add_hod(client, admin)
    assert hod["hasPassword"] is False
    for password in ("", "x", "not-a-real-password"):
        assert hod_login(client, password).status_code == 401


def test_admin_sets_a_password_and_the_hod_signs_in_to_approvals_only(client, mail, sf):
    admin = bearer(admin_token(client))
    hod = add_hod(client, admin, projects=())
    short = client.put(f"/admin/settings/sales-managers/{hod['id']}/password", json={"password": "short"}, headers=admin)
    assert short.status_code == 422
    assert client.put(f"/admin/settings/sales-managers/{hod['id']}/password", json={"password": HOD_PASSWORD}, headers=admin).status_code == 204
    assert client.get("/admin/settings/sales-managers", headers=admin).json()["records"][0]["hasPassword"] is True

    res = hod_login(client)
    assert res.status_code == 200 and res.json()["user"]["Role"] == "head"
    hod_h = bearer(res.json()["token"])
    # Admin-only areas are refused.
    for path in ("/admin/settings/sales-managers", "/admin/settings/email", "/admin/settings/lead-form"):
        assert client.get(path, headers=hod_h).status_code == 401, path

    # They see only registrations waiting for a decision, and their approval creates the account.
    account_id = register(client, mail)
    pending = client.get("/admin/brokers", params={"status": "Pending Approval"}, headers=hod_h).json()["records"]
    assert [r["Id"] for r in pending] == [account_id]
    assert client.get("/admin/brokers", params={"status": "Active"}, headers=hod_h).json()["records"] == []
    assert client.get("/admin/brokers/001A1", headers=hod_h).status_code == 404
    # Without projects there's nothing to give the broker, in the portal or from the email.
    res = client.post(f"/admin/brokers/{account_id}/approve", json={"projectIds": ["a0P002"]}, headers=hod_h)
    assert res.status_code == 400 and "no projects to give" in res.json()["message"]
    assert "Approve registration</button>" not in client.get(f"/hod/review?token={token_of(review_emails(mail)[0])}").text
    client.put(f"/admin/settings/sales-managers/{hod['id']}/projects", json={"projectIds": ["a0P002"]}, headers=admin)
    res = client.post(f"/admin/brokers/{account_id}/approve", json={"projectIds": ["a0P002"]}, headers=hod_h)
    assert res.status_code == 200 and res.json()["status"] == "Active"
    assert sf.find_partner_by_email(BROKER["CP_Email__c"])
    # Decided: they still see the broker, to change the projects, but not the decision. Accounts in Salesforce are never theirs to decide.
    assert res.json()["salesforceId"] in {b["Id"] for b in client.get("/admin/brokers", headers=hod_h).json()["records"]}
    assert client.post(f"/admin/brokers/{account_id}/reject", json={"reason": "Changed my mind"}, headers=hod_h).status_code == 409
    assert client.post("/admin/brokers/001A3/approve", json={"projectIds": ["a0P002"]}, headers=hod_h).status_code == 403


def test_hod_changes_their_own_password(client):
    admin = bearer(admin_token(client))
    hod = add_hod(client, admin)
    client.put(f"/admin/settings/sales-managers/{hod['id']}/password", json={"password": HOD_PASSWORD}, headers=admin)
    first = bearer(hod_login(client).json()["token"])
    second = bearer(hod_login(client).json()["token"])
    wrong = client.post("/admin/auth/password", json={"currentPassword": "nope", "newPassword": "rina-new-password-1"}, headers=first)
    assert wrong.status_code == 400 and "current password" in wrong.json()["message"]
    ok = client.post("/admin/auth/password", json={"currentPassword": HOD_PASSWORD, "newPassword": "rina-new-password-1"}, headers=first)
    assert ok.status_code == 204
    assert client.get("/admin/auth/me", headers=first).json()["Role"] == "head"  # this session stays
    assert client.get("/admin/auth/me", headers=second).status_code == 401  # other sessions are signed out
    assert hod_login(client).status_code == 401 and hod_login(client, "rina-new-password-1").status_code == 200

    # An admin reset or removal signs them out too.
    session = bearer(hod_login(client, "rina-new-password-1").json()["token"])
    client.put(f"/admin/settings/sales-managers/{hod['id']}/password", json={"password": "reset-by-admin-123"}, headers=admin)
    assert client.get("/admin/auth/me", headers=session).status_code == 401
    session = bearer(hod_login(client, "reset-by-admin-123").json()["token"])
    client.delete(f"/admin/settings/sales-managers/{hod['id']}", headers=admin)
    assert client.get("/admin/auth/me", headers=session).status_code == 401


def test_hod_can_be_added_with_a_password(client):
    admin = bearer(admin_token(client))
    res = client.post("/admin/settings/sales-managers", json={"name": "Rina Sen", "email": "rina.sen@ambujaneotia.com", "password": HOD_PASSWORD, "role": "head"}, headers=admin)
    assert res.status_code == 201 and res.json()["hasPassword"] is True
    assert hod_login(client).status_code == 200


def test_hod_list_rules(client):
    admin = bearer(admin_token(client))
    hod = add_hod(client, admin)
    assert [h["email"] for h in client.get("/admin/settings/sales-managers", headers=admin).json()["records"]] == ["rina.sen@ambujaneotia.com"]
    assert client.post("/admin/settings/sales-managers", json={"name": "Rina", "email": "rina.sen@ambujaneotia.com"}, headers=admin).status_code == 409
    assert client.post("/admin/settings/sales-managers", json={"name": "Admin", "email": "admin@ambujaneotia.com"}, headers=admin).status_code == 409
    client.delete(f"/admin/settings/sales-managers/{hod['id']}", headers=admin)
    assert client.get("/admin/settings/sales-managers", headers=admin).json()["records"] == []
    assert add_hod(client, admin)["id"] == hod["id"]  # re-adding reactivates
