"""Emails to admins, HODs and sales managers: registrations, bookings and brokerage claims, and who can decide from them."""

import re
from datetime import timedelta

import pytest

from app.db import SessionLocal, utcnow
from app.models import Booking, WithdrawalReviewLink
from app.notify import MAX_ATTACHMENTS_BYTES, Attachment, EmailError, SmtpConfig, SmtpEmail, fitting
from app.staff_emails import rupees
from conftest import ABC_EMAIL, ADMIN_EMAIL, admin_token, approved_lead, bearer, broker_token
from test_brokerage import LEAD, OPPORTUNITY, OTHER, PDF, PROJECT, booked_lead, booking_row, terms, webhook, withdraw
from test_sales_managers import add_manager

RINA, MAYA, ARUN = "rina@ambujaneotia.com", "maya@ambujaneotia.com", "arun@ambujaneotia.com"


def staff(client):
    """Rina: the project's HOD. Maya: its sales manager. Arun: another project's HOD."""
    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    rina_id, rina = add_manager(client, admin, "Rina", (PROJECT,), role="head")
    add_manager(client, admin, "Maya", (PROJECT,))
    add_manager(client, admin, "Arun", (OTHER,), role="head")
    return admin, rina_id, rina


def about(mail, subject):
    return {m["to"]: m for m in mail.sent if m["subject"].startswith(subject)}


def token(message, action="approve"):
    return re.search(rf"withdrawal-review\?token=([\w-]+)&action={action}", message["text"]).group(1)


def decide(client, t, decision, reason=""):
    return client.post("/withdrawal-review", data={"token": t, "decision": decision, "reason": reason})


# ---------- Registrations ----------


def test_registration_goes_to_everyone_with_its_documents_but_sales_managers_cannot_decide(client, mail):
    admin, *_ = staff(client)
    broker = {"Name": "Test Realty", "CP_Mobile__c": "9811122233", "CP_Email__c": "hello@testrealty.in",
              "RERA_NO__c": "WBRERA/A/KOL/2026/000999", "PAN__c": "ABCDE1234F"}
    up = client.post("/auth/register/documents", data={"field": "pan"}, files={"file": ("pan card.pdf", PDF, "application/pdf")})
    assert up.status_code in (200, 201), up.text
    res = client.post("/auth/register", json={**broker, "documents": {"pan": up.json()["token"]}})
    assert res.status_code == 201, res.text
    sent = about(mail, "New broker registration")
    assert set(sent) == {ADMIN_EMAIL, RINA, ARUN, MAYA}  # registrations have no project
    for m in sent.values():
        [(name, data)] = m["files"]
        assert name.endswith("pan card.pdf") and data == PDF
    assert "action=approve" in sent[RINA]["text"] and ">Approve</a>" in sent[RINA]["html"]
    assert "token=" not in sent[MAYA]["text"] + sent[MAYA]["html"] and "for your information" in sent[MAYA]["text"]


# ---------- Booked ----------


def test_a_booking_is_emailed_once_to_the_projects_staff(client, mail):
    staff(client)
    _, lead_id = booked_lead(client, mail)
    sent = about(mail, "Booked: Asha Roy")
    assert set(sent) == {ADMIN_EMAIL, RINA, MAYA}  # not the other project's HOD
    assert "Booking amount: ₹1,00,00,000" in sent[MAYA]["text"] and "Channel Partner: ABC Broker" in sent[MAYA]["text"]
    # Sales managers don't see the brokerage.
    assert "Brokerage: ₹2,00,000 (2%)" in sent[RINA]["text"] and "Brokerage" not in sent[MAYA]["text"]
    count = len(mail.sent)
    webhook(client, leadId=lead_id, opportunityStage="Booked", unitPriceInclParking=10_000_000)  # a retry
    webhook(client, leadId=lead_id, opportunityStage="Closed Won")
    assert len(mail.sent) == count


def test_a_booking_found_by_the_refresh_is_emailed_too(client, mail, sf, monkeypatch):
    from app import lead_refresh

    staff(client)
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    lead_id = approved_lead(client, broker, LEAD)
    reply = {"leadId": lead_id, "status": "Qualified", "opportunityId": OPPORTUNITY, "opportunityStage": "Booked", "unitPriceInclParking": 7_500_000}
    monkeypatch.setattr(sf, "broker_lead_statuses", lambda partner_id: [dict(reply)], raising=False)
    monkeypatch.setattr(lead_refresh, "_refreshed", {})
    client.get("/enquiries", headers=broker)
    assert set(about(mail, "Booked: ")) == {ADMIN_EMAIL, RINA, MAYA}
    count = len(mail.sent)
    monkeypatch.setattr(lead_refresh, "_refreshed", {})
    client.get("/dashboard", headers=broker)
    assert len(mail.sent) == count


def test_bookings_from_before_are_not_announced(client, mail):
    staff(client)
    broker, lead_id = booked_lead(client, mail)
    with SessionLocal() as db:  # booked before brokerage existed: only the lead's stage says so
        db.delete(db.get(Booking, lead_id))
        db.commit()
    count = len(mail.sent)
    assert booking_row(client, broker, lead_id)["bookingAmount"] is None
    assert len(mail.sent) == count


def test_a_mail_failure_does_not_fail_the_webhook_or_the_claim(client, mail):
    staff(client)
    broker, lead_id = booked_lead(client, mail)
    mail.fail = True
    assert withdraw(client, broker, lead_id, 1000).status_code == 201


# ---------- Claims ----------


def test_a_claim_is_emailed_with_the_bill_and_approved_from_the_email(client, mail, push):
    admin, *_ = staff(client)
    client.post("/auth/check-email", json={"email": ABC_EMAIL, "pushToken": "ExponentPushToken[abc]"})
    broker, lead_id = booked_lead(client, mail)
    wid = withdraw(client, broker, lead_id, 180_000).json()["id"]
    sent = about(mail, "Brokerage claim: ₹1,80,000 from ABC Broker")
    assert set(sent) == {ADMIN_EMAIL, RINA, MAYA}
    assert all(m["files"] == [("bill.pdf", PDF)] for m in sent.values())
    assert ">Approve</a>" in sent[RINA]["html"] and ">Reject</a>" in sent[RINA]["html"]
    assert "token=" not in sent[MAYA]["text"] + sent[MAYA]["html"]
    with SessionLocal() as db:
        assert token(sent[RINA]) not in {x.token_hash for x in db.query(WithdrawalReviewLink)}

    # Opening it decides nothing.
    t = token(sent[RINA])
    page = client.get(f"/withdrawal-review?token={t}&action=approve")
    assert page.status_code == 200 and "Approve ₹1,80,000" in page.text and "Invoice 12" in page.text
    assert client.get(f"/withdrawal-review/bill?token={t}").content == PDF
    assert client.get("/admin/withdrawals", headers=admin).json()["records"][0]["status"] == "requested"

    assert ">Approved</h1>" in decide(client, t, "approve").text
    row = client.get("/admin/withdrawals", headers=admin).json()["records"][0]
    assert (row["id"], row["status"], row["acknowledgedBy"]) == (wid, "acknowledged", "Rina")
    assert push.sent[-1]["title"] == "Withdrawal request approved"
    # The admin's link now only says so, whatever they click.
    late = token(sent[ADMIN_EMAIL])
    assert "Already approved" in client.get(f"/withdrawal-review?token={late}").text
    assert "Already approved" in decide(client, late, "reject", "Too late").text
    assert client.get(f"/withdrawal-review/bill?token={late}").status_code == 404
    assert client.get("/admin/withdrawals", headers=admin).json()["records"][0]["status"] == "acknowledged"


def test_every_bill_is_in_the_email_and_on_its_page(client, mail):
    staff(client)
    broker, lead_id = booked_lead(client, mail)

    def claim(*files):
        mail.sent.clear()
        res = client.post(f"/brokerage/{lead_id}/withdrawals", data={"amount": "1000"}, files=[("files", f) for f in files], headers=broker)
        assert res.status_code == 201, res.text
        return about(mail, "Brokerage claim")[RINA]

    sent = claim(("a.pdf", PDF), ("b.pdf", PDF + b"2"))
    assert sent["files"] == [("a.pdf", PDF), ("b.pdf", PDF + b"2")]
    t = token(sent)
    page = client.get(f"/withdrawal-review?token={t}").text
    assert "a.pdf" in page and "b.pdf" in page
    assert client.get(f"/withdrawal-review/bill?token={t}&n=1").content == PDF + b"2"
    assert client.get(f"/withdrawal-review/bill?token={t}&n=2").status_code == 404

    # Too much for one email: the first ones are attached, and it says where the rest are.
    sent = claim(*[(f"{i}.pdf", PDF + b"0" * 4_500_000) for i in range(5)])
    assert len(sent["files"]) == 3 and "3 of 5 bills" in sent["text"]


def test_rejecting_from_the_email_needs_a_reason_and_the_broker_can_ask_again(client, mail, push):
    staff(client)
    client.post("/auth/check-email", json={"email": ABC_EMAIL, "pushToken": "ExponentPushToken[abc]"})
    broker, lead_id = booked_lead(client, mail)
    withdraw(client, broker, lead_id, 180_000)
    t = token(about(mail, "Brokerage claim")[ADMIN_EMAIL], "reject")
    assert decide(client, t, "reject", " ").status_code == 422
    assert booking_row(client, broker, lead_id)["balance"]["available"] == 0
    assert ">Rejected</h1>" in decide(client, t, "reject", "The bill has no GST number").text
    assert push.sent[-1]["title"] == "Withdrawal request rejected"
    assert "The bill has no GST number" in client.get(f"/withdrawal-review?token={t}").text
    mine = client.get(f"/enquiries/{lead_id}", headers=broker).json()["Brokerage"]
    assert (mine["withdrawals"][0]["status"], mine["withdrawals"][0]["rejectReason"]) == ("rejected", "The bill has no GST number")
    assert mine["balance"]["available"] == 180_000
    assert withdraw(client, broker, lead_id, 180_000).status_code == 201


def test_claim_links_stop_working(client, mail):
    admin, rina_id, _ = staff(client)
    broker, lead_id = booked_lead(client, mail)
    wid = withdraw(client, broker, lead_id, 1000).json()["id"]
    sent = about(mail, "Brokerage claim")
    rina, boss = token(sent[RINA]), token(sent[ADMIN_EMAIL])
    assert client.get("/withdrawal-review?token=nope").status_code == 404
    # No longer on the project; then back on it, but as a sales manager.
    client.put(f"/admin/settings/sales-managers/{rina_id}/projects", json={"projectIds": [OTHER]}, headers=admin)
    assert decide(client, rina, "approve").status_code == 404
    client.put(f"/admin/settings/sales-managers/{rina_id}/projects", json={"projectIds": [PROJECT]}, headers=admin)
    assert client.get(f"/withdrawal-review?token={rina}").status_code == 200
    client.put(f"/admin/settings/sales-managers/{rina_id}/role", json={"role": "sales_manager"}, headers=admin)
    assert decide(client, rina, "approve").status_code == 404
    # Cancelled by the broker.
    client.post(f"/brokerage/withdrawals/{wid}/cancel", headers=broker)
    assert "Cancelled by the broker" in decide(client, boss, "approve").text
    with SessionLocal() as db:
        db.query(WithdrawalReviewLink).update({"expires_at": utcnow() - timedelta(minutes=1)})
        db.commit()
    assert decide(client, boss, "approve").status_code == 410


# ---------- Sending ----------


@pytest.mark.parametrize("paise,text", [(0, "₹0"), (99_900, "₹999"), (100_000, "₹1,000"), (15_000_050, "₹1,50,000.50"), (1_000_000_000, "₹1,00,00,000")])
def test_rupees(paise, text):
    assert rupees(paise) == text


def test_attachments_that_do_not_fit_together_are_left_out():
    big = Attachment("big.pdf", "application/pdf", b"x" * (MAX_ATTACHMENTS_BYTES - 10))
    small = Attachment("small.pdf", "application/pdf", b"x" * 5)
    assert fitting([big, big, small]) == [big, small]


def test_an_email_whose_attachments_are_refused_is_sent_without_them(monkeypatch):
    import smtplib

    sent, code = [], 552

    class Server:
        def __init__(self, *a, **k): ...
        def __enter__(self): return self
        def __exit__(self, *a): ...
        def ehlo_or_helo_if_needed(self): ...
        def has_extn(self, name): return False

        def send_message(self, msg):
            files = [p.get_filename() for p in msg.iter_attachments()]
            sent.append(files)
            if files and code:
                raise smtplib.SMTPDataError(code, b"too big")

    monkeypatch.setattr(smtplib, "SMTP", Server)
    mailer = SmtpEmail(SmtpConfig("smtp.test", 25, "none", "", "", "from@example.com", "Partner360"))
    bill = Attachment("Bill – मार्च.pdf", "application/pdf", PDF)
    mailer.send("to@example.com", "S", "t", "<p>t</p>", [bill])
    assert sent == [["Bill – मार्च.pdf"], []]
    code = 550  # no such recipient: sending again wouldn't help
    with pytest.raises(EmailError):
        mailer.send("to@example.com", "S", "t", "<p>t</p>", [bill])
    assert len(sent) == 3


def test_the_test_server_marks_its_email_subjects(monkeypatch):
    import smtplib

    from app.config import get_settings

    subjects = []

    class Server:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo_or_helo_if_needed(self): pass
        def has_extn(self, name): return False
        def send_message(self, msg): subjects.append(msg["Subject"])

    monkeypatch.setattr(smtplib, "SMTP", Server)
    mailer = SmtpEmail(SmtpConfig("smtp.test", 25, "none", "", "", "from@example.com", "Partner360"))
    mailer.send("to@example.com", "New lead", "t", "<p>t</p>")
    monkeypatch.setattr(get_settings(), "email_subject_prefix", "[TEST]")
    mailer.send("to@example.com", "New lead", "t", "<p>t</p>")
    assert subjects == ["New lead", "[TEST] New lead"]
