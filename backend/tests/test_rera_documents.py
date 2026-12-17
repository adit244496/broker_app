"""Registration with a RERA application number (no leads until approved), and documents for cross-checking the numbers."""

import re
from datetime import timedelta

from app.db import SessionLocal, utcnow
from app.models import AuditLog, BrokerDocument
from conftest import ADMIN_EMAIL, admin_token, bearer, broker_token

EMAIL = "new@applied.in"
BROKER = {"account_name": "Applied Realty", "mobile": "9811155500", "email": EMAIL, "pan": "ABCDE1234F"}
PDF = b"%PDF-1.7 test document"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
LEAD = {"first_name": "Asha", "last_name": "Roy", "mobile": "9876501234", "email": "a@x.in", "project": "a0P002",
        "site_visit_date": "2030-01-15"}


def register(client, documents=None, push_token=None, **changes):
    fields = {k: v for k, v in {**BROKER, "rera_application_no": "APP/2026/77", **changes}.items() if v}
    return client.post("/auth/register", json={"fields": fields, "documents": documents or {}, "pushToken": push_token})


def upload(client, field, data=PDF, filename="doc.pdf"):
    return client.post("/auth/register/documents", data={"field": field, "filename": filename}, files={"file": (filename, data)})


def hod(client, admin):
    client.post("/admin/settings/sales-managers", json={"name": "Rina Sen", "email": "rina@ambujaneotia.com", "password": "rina-password", "role": "head", "projectIds": ["a0P002"]}, headers=admin)
    return bearer(client.post("/admin/auth/login", json={"email": "rina@ambujaneotia.com", "password": "rina-password"}).json()["token"])


def test_form_asks_for_rera_or_the_application_and_not_for_a_profession(client):
    fields = {f["key"]: f for f in client.get("/auth/account-form").json()["fields"]}
    assert "profession" not in fields and fields["rera_no"]["required"] is False
    assert {k for k, f in fields.items() if f["document"]} == {"rera_no", "rera_application_no", "pan", "gstin"}
    neither = register(client, rera_application_no="")
    assert neither.status_code == 422 and "RERA Application No" in neither.json()["message"]
    assert register(client).status_code == 201


def test_saved_forms_lose_profession_and_gain_the_application_number(client):
    admin = bearer(admin_token(client))
    fields = client.get("/admin/settings/account-form", headers=admin).json()["fields"]
    # A form as saved before this change.
    old = [f for f in fields if f["key"] != "rera_application_no"]
    assert client.put("/admin/settings/account-form", json={"fields": old}, headers=admin).status_code == 200
    with SessionLocal() as db:
        import json

        from app.models import AppSetting

        row = db.get(AppSetting, "account_form")
        profession = {"key": "profession", "label": "Profession", "sfField": "Profession__c", "type": "picklist", "options": ["Other"], "required": True}
        row.value = json.dumps([*json.loads(row.value), profession])
        db.commit()
    keys = [f["key"] for f in client.get("/auth/account-form").json()["fields"]]
    assert "profession" not in keys and keys[keys.index("rera_no") + 1] == "rera_application_no"
    # Switched off, the RERA number itself is required again.
    fields = client.get("/admin/settings/account-form", headers=admin).json()["fields"]
    for f in fields:
        if f["key"] == "rera_application_no":
            f["enabled"] = False
    assert client.put("/admin/settings/account-form", json={"fields": fields}, headers=admin).status_code == 200
    res = register(client)
    assert res.status_code == 422 and "RERA No is required" in res.json()["message"]


def test_no_leads_until_the_rera_number_is_recorded(client, mail, sf, push):
    admin = bearer(admin_token(client))
    hod_h = hod(client, admin)
    reg_id = register(client, push_token="ExponentPushToken[x]").json()["id"]
    assert any("can't submit leads until the RERA number is recorded" in m["text"] for m in mail.sent)
    assert client.get("/admin/rera-pending", headers=hod_h).json()["records"] == []  # not approved as a broker yet
    account_id = client.post(f"/admin/brokers/{reg_id}/approve", json={"all": True}, headers=admin).json()["salesforceId"]
    assert sf.get_partner(account_id)["Profession__c"] == "Channel Partner"

    # They can log in and look around, but not submit.
    broker = bearer(broker_token(client, mail, EMAIL))
    assert client.get("/projects", headers=broker).status_code == 200
    assert client.get("/dashboard/summary", headers=broker).json()["reraPending"] == "APP/2026/77"
    for res in (client.get("/lead-form", headers=broker), client.post("/enquiries", json={"fields": LEAD}, headers=broker)):
        assert res.status_code == 403 and "APP/2026/77" in res.json()["message"]

    [row] = client.get("/admin/rera-pending", headers=hod_h).json()["records"]
    assert row["Id"] == account_id and row["reraPending"] is True
    assert client.post(f"/admin/brokers/{account_id}/rera", json={"reraNo": "  "}, headers=hod_h).status_code == 422
    assert client.post(f"/admin/brokers/{account_id}/rera", json={"reraNo": "WBRERA/9"}, headers=broker).status_code == 401
    assert client.post(f"/admin/brokers/{account_id}/rera", json={"reraNo": "WBRERA/9"}, headers=hod_h).status_code == 200
    assert push.sent[-1]["title"] == "RERA approved"
    assert client.get("/dashboard/summary", headers=broker).json()["reraPending"] is None
    assert client.post("/enquiries", json={"fields": LEAD}, headers=broker).status_code == 201
    assert client.get("/admin/rera-pending", headers=admin).json()["records"] == []
    assert client.post(f"/admin/brokers/{account_id}/rera", json={"reraNo": "WBRERA/10"}, headers=admin).status_code == 409
    with SessionLocal() as db:
        assert "WBRERA/9" in db.query(AuditLog).filter_by(action="rera_approve").one().detail


def test_brokers_with_a_rera_number_are_not_held(client, mail):
    admin = bearer(admin_token(client))
    reg_id = register(client, rera_no="WBRERA/1").json()["id"]
    client.post(f"/admin/brokers/{reg_id}/approve", json={"all": True}, headers=admin)
    broker = bearer(broker_token(client, mail, EMAIL))
    assert client.get("/lead-form", headers=broker).status_code == 200


def test_reviewers_open_the_documents_from_the_portal_and_the_email(client, mail):
    admin = bearer(admin_token(client))
    hod_h = hod(client, admin)
    pan = upload(client, "pan", PNG, "pan card.png").json()["token"]
    rera = upload(client, "rera_application_no").json()["token"]
    reg_id = register(client, {"pan": pan, "rera_application_no": rera}, gstin="19ABCDE1234F1Z5").json()["id"]

    [row] = client.get("/admin/brokers", params={"status": "Pending Approval"}, headers=hod_h).json()["records"]
    docs = {d["key"]: d for d in row["documents"]}
    assert docs["pan"]["filename"] == "pan card.png" and docs["pan"]["number"] == "ABCDE1234F"
    assert docs["gstin"]["id"] is None  # a number without a document
    url = f"/admin/documents/{docs['pan']['id']}"
    opened = client.get(url, headers=hod_h)
    assert opened.content == PNG and opened.headers["content-type"] == "image/png" and opened.headers["x-content-type-options"] == "nosniff"
    assert client.get(url).status_code == 401

    email = next(m["text"] for m in mail.sent if m["to"] == ADMIN_EMAIL)
    link = re.search(r"PAN: http://localhost:8000(/broker-review/document\?token=\S+)", email).group(1)
    assert client.get(link).content == PNG
    token = re.search(r"token=([\w-]+)", link).group(1)
    page = client.get(f"/hod/review?token={token}").text
    assert "pan card.png" in page and "Not uploaded" in page
    # Another registration's documents don't open with this link, nor does anything once it's decided.
    other = upload(client, "pan").json()["token"]
    register(client, {"pan": other}, mobile="9811155501", email="b@b.in")
    with SessionLocal() as db:
        other_id = db.query(BrokerDocument).filter(BrokerDocument.registration_id != reg_id).one().id
    assert client.get(f"/hod/document?token={token}&id={other_id}").status_code == 404
    account_id = client.post(f"/admin/brokers/{reg_id}/approve", json={"projectIds": ["a0P002"]}, headers=hod_h).json()["salesforceId"]
    assert client.get(link).status_code == 404
    # Still there for admins on the broker's page.
    assert client.get(f"/admin/brokers/{account_id}", headers=admin).json()["documents"][0]["id"]


def test_upload_rules(client):
    assert upload(client, "account_name").status_code == 422
    assert "PDF, JPG or PNG" in upload(client, "pan", b"<html>hi</html>", "pan.pdf").json()["message"]
    assert "too large" in upload(client, "pan", PDF + b"0" * (5 * 1024 * 1024)).json()["message"]
    token = upload(client, "pan").json()["token"]
    wrong = register(client, {"gstin": token})
    assert wrong.status_code == 422 and "attach the document again" in wrong.json()["message"]
    assert register(client, {"pan": token}).status_code == 201  # the refused registration left nothing behind
    assert register(client, {"pan": token}, mobile="9811155502", email="c@c.in").status_code == 422  # used once


def test_files_never_submitted_are_deleted_after_a_day(client):
    upload(client, "pan")
    with SessionLocal() as db:
        db.query(BrokerDocument).update({"created_at": utcnow() - timedelta(hours=25)})
        db.commit()
    upload(client, "pan")
    with SessionLocal() as db:
        assert db.query(BrokerDocument).count() == 1


def test_hods_get_and_decide_new_leads(client, mail, sf):
    from conftest import ABC_EMAIL

    admin = bearer(admin_token(client))
    hod_h = hod(client, admin)
    [rina] = client.get("/admin/settings/sales-managers", headers=admin).json()["records"]
    assert client.put("/admin/projects/a0P002/sales-managers", json={"managerIds": [rina["id"]]}, headers=admin).status_code == 200
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    first = client.post("/enquiries", json={"fields": LEAD}, headers=broker).json()["id"]
    email = next(m for m in mail.sent if m["to"] == "rina@ambujaneotia.com" and m["subject"].startswith("Lead approval needed"))
    second = client.post("/enquiries", json={"fields": {**LEAD, "mobile": "9876501235"}}, headers=broker).json()["id"]

    assert {r["Id"] for r in client.get("/admin/lead-requests", headers=hod_h).json()["records"]} == {first, second}
    before = len(sf.list_enquiries())
    token = re.search(r"token=([\w-]+)&action=approve", email["text"]).group(1)
    assert client.post("/lead-review", data={"token": token, "decision": "approve"}).status_code == 200
    assert client.post(f"/admin/lead-requests/{second}/approve", headers=hod_h).status_code == 200
    assert len(sf.list_enquiries()) == before + 2
