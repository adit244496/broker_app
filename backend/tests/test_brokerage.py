"""Brokerage on bookings: the project's terms, amounts locked at booking, the hold and its release, cancellation."""

import pytest

from app import brokerage
from conftest import ABC_EMAIL, admin_token, approved_lead, bearer, broker_token, signed
from test_sales_managers import add_manager

PROJECT, OTHER = "a0P002", "a0P001"
LEAD = {
    "first_name": "Asha",
    "last_name": "Roy",
    "mobile": "9876501234",
    "email": "asha.roy@example.com",
    "project": PROJECT,
    "site_visit_date": "2026-12-01",
    "address": "12 Lake Road, Kolkata",
}
OPPORTUNITY = "006C100000KJwcfAAD"


def webhook(client, **body):
    b, h = signed({"status": "Converted", "changedAt": "2026-12-11 09:20:14", **body})
    res = client.post("/webhooks/salesforce/lead-updated", content=b, headers=h)
    assert res.status_code == 200, res.text
    return res.json()


def booked_lead(client, mail, mobile="9876501234", amount=10_000_000):
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    lead_id = approved_lead(client, broker, {**LEAD, "mobile": mobile})
    webhook(client, leadId=lead_id, opportunityId=OPPORTUNITY[:-4] + mobile[-4:], opportunityStage="Booked", bookingAmount=amount,
            siteVisitDate="2026-12-10 06:30:00")
    return broker, lead_id


def terms(client, headers, project=PROJECT, **body):
    return client.put(f"/admin/projects/{project}/brokerage", json=body, headers=headers)


def mine(client, broker):
    res = client.get("/brokerage", headers=broker)
    assert res.status_code == 200, res.text
    return res.json()


def test_salesforces_booking_message_is_accepted_as_they_send_it(client, mail):
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    lead_id = approved_lead(client, broker, LEAD)
    # Blocked comes first, with a null amount; times are GMT without a zone.
    res = webhook(client, leadId=lead_id, opportunityId=OPPORTUNITY, opportunityStage="Blocked", bookingAmount=None,
                  siteVisitDate="2026-12-10 06:30:00")
    assert res["known"] and res["booking"] is None and res["siteVisitDate"] == "2026-12-10T06:30:00+00:00"
    res = webhook(client, leadId=lead_id, opportunityId=OPPORTUNITY, opportunityStage="Booked", bookingAmount=10000000,
                  siteVisitDate="2026-12-10 06:30:00", changedAt="2026-12-11 09:25:00")
    assert res["booking"] == brokerage.AWAITING_RATE  # the project has no brokerage % yet
    # A retry of the same message changes nothing.
    assert webhook(client, leadId=lead_id, opportunityId=OPPORTUNITY, opportunityStage="Booked", bookingAmount=10000000,
                   changedAt="2026-12-11 09:25:00")["booking"] == brokerage.AWAITING_RATE
    assert mine(client, broker)["summary"]["bookings"] == 1


def test_brokerage_is_the_projects_percentage_and_split_locked_at_booking(client, mail):
    admin = bearer(admin_token(client))
    assert terms(client, admin, brokeragePercent=2).json()["withdrawablePercent"] == 90  # default split 90/10
    broker, lead_id = booked_lead(client, mail)

    data = mine(client, broker)
    row = data["records"][0]
    assert (row["bookingAmount"], row["brokeragePercent"], row["status"]) == (10_000_000, 2, brokerage.ON_HOLD)
    assert (row["brokerage"], row["withdrawable"], row["onHold"]) == (200_000, 180_000, 20_000)
    assert data["summary"] == {"bookings": 1, "totalBrokerage": 200_000, "withdrawable": 180_000, "onHold": 20_000,
                               "pending": 0, "cancelled": 0}
    assert "partnerName" not in row

    # New terms apply to new bookings only.
    terms(client, admin, brokeragePercent=3, withdrawablePercent=80)
    assert mine(client, broker)["records"][0]["brokerage"] == 200_000
    booked_lead(client, mail, mobile="9876505678", amount=5_000_000)
    newest = mine(client, broker)["records"]
    assert {(r["brokeragePercent"], r["withdrawable"], r["onHold"]) for r in newest} == {(2, 180_000, 20_000), (3, 120_000, 30_000)}

    # The lead's own page shows it too, and the portal lists it with the broker.
    assert client.get(f"/enquiries/{lead_id}", headers=broker).json()["Brokerage"]["brokerage"] == 200_000
    listed = client.get("/admin/brokerage", headers=admin).json()
    assert listed["summary"]["totalBrokerage"] == 350_000 and listed["records"][0]["partnerName"]
    projects = {p["Id"]: p["brokerage"] for p in client.get("/admin/projects", headers=admin).json()["records"]}
    assert projects[PROJECT]["brokeragePercent"] == 3 and projects[PROJECT]["holdPercent"] == 20
    assert projects[OTHER]["brokeragePercent"] is None


def test_a_booking_before_the_project_had_a_rate_takes_the_first_one(client, mail):
    admin = bearer(admin_token(client))
    broker, _ = booked_lead(client, mail)
    assert mine(client, broker)["summary"]["pending"] == 1
    terms(client, admin, brokeragePercent=1.5)
    row = mine(client, broker)["records"][0]
    assert (row["brokeragePercent"], row["brokerage"], row["withdrawable"]) == (1.5, 150_000, 135_000)


def test_amount_missing_from_salesforce_is_filled_in_once_and_never_changed(client, mail):
    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    broker, lead_id = booked_lead(client, mail, amount=None)
    assert mine(client, broker)["records"][0]["status"] == brokerage.AWAITING_AMOUNT
    webhook(client, leadId=lead_id, opportunityStage="Booked", bookingAmount=8_000_000)
    webhook(client, leadId=lead_id, opportunityStage="Booked", bookingAmount=9_000_000)
    assert mine(client, broker)["records"][0]["bookingAmount"] == 8_000_000


def test_booking_and_amount_from_the_opportunities_get(client, mail, sf, monkeypatch):
    from app import lead_refresh

    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    broker = bearer(broker_token(client, mail, ABC_EMAIL))
    lead_id = approved_lead(client, broker, LEAD)
    reply = [{"leadId": lead_id, "status": "Qualified", "opportunityId": OPPORTUNITY, "opportunityStage": "Booked",
              "bookingAmount": 7_500_000}]
    monkeypatch.setattr(sf, "broker_lead_statuses", lambda partner_id: [dict(r) for r in reply], raising=False)
    monkeypatch.setattr(lead_refresh, "_refreshed", {})
    row = mine(client, broker)["records"][0]
    assert (row["bookingAmount"], row["brokerage"]) == (7_500_000, 150_000)


def test_hold_is_released_by_an_admin_or_the_projects_sales_manager(client, mail, push):
    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    client.post("/auth/check-email", json={"email": ABC_EMAIL, "pushToken": "ExponentPushToken[abc]"})
    broker, lead_id = booked_lead(client, mail)
    _, rina = add_manager(client, admin, "Rina", (PROJECT,))
    _, arun = add_manager(client, admin, "Arun", (OTHER,))

    assert client.post(f"/admin/brokerage/{lead_id}/release", headers=arun).status_code == 404
    assert client.get("/admin/brokerage", headers=arun).json()["records"] == []
    res = client.post(f"/admin/brokerage/{lead_id}/release", headers=rina)
    assert res.status_code == 200, res.text
    assert (res.json()["status"], res.json()["withdrawable"], res.json()["onHold"], res.json()["holdReleasedBy"]) == (
        brokerage.RELEASED, 200_000, 0, "Rina")
    assert push.sent[-1]["title"] == "Brokerage released" and push.sent[-1]["data"]["leadId"] == lead_id
    assert client.post(f"/admin/brokerage/{lead_id}/release", headers=admin).status_code == 409
    assert mine(client, broker)["summary"]["withdrawable"] == 200_000
    assert client.get("/admin/brokerage", params={"status": "released"}, headers=rina).json()["records"][0]["leadId"] == lead_id


def test_sales_managers_set_the_split_but_only_admins_set_the_percentage(client):
    admin = bearer(admin_token(client))
    _, rina = add_manager(client, admin, "Rina", (PROJECT,))
    assert terms(client, rina, withdrawablePercent=85).json()["holdPercent"] == 15
    assert terms(client, rina, brokeragePercent=5).status_code == 403
    assert terms(client, rina, project=OTHER, withdrawablePercent=85).status_code == 404
    assert terms(client, admin, brokeragePercent=101).status_code == 422
    assert terms(client, admin, brokeragePercent=1.234).status_code == 422
    assert terms(client, admin).status_code == 422


def test_a_cancelled_booking_has_nothing_to_withdraw(client, mail):
    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    broker, lead_id = booked_lead(client, mail)
    res = webhook(client, leadId=lead_id, opportunityStage="Booking Cancelled", bookingAmount=None, changedAt="2026-12-12 10:00:00")
    assert res["booking"] == brokerage.CANCELLED
    data = mine(client, broker)
    assert data["records"][0]["withdrawable"] == 0 and data["records"][0]["brokerage"] == 200_000
    assert data["summary"]["cancelled"] == 1 and data["summary"]["withdrawable"] == 0
    assert client.post(f"/admin/brokerage/{lead_id}/release", headers=admin).status_code == 409


@pytest.mark.parametrize("value,bp", [(2, 200), ("2.5", 250), (0.75, 75), (100, 10000), (0, 0)])
def test_percentages(value, bp):
    assert brokerage.to_bp(value) == bp


@pytest.mark.parametrize("value", [-1, 100.01, "abc", 1.001])
def test_bad_percentages(value):
    with pytest.raises(ValueError):
        brokerage.to_bp(value)


def test_amounts_round_to_the_paisa():
    from app.models import Booking

    b = Booking(booking_amount=1_234_567, brokerage_bp=175, release_bp=9000)
    a = brokerage.amounts(b)
    assert a["brokerage"] == 2_160_492  # ₹21,604.92 (1.75% of ₹12,34,567)
    assert a["withdrawable"] + a["hold"] == a["brokerage"] and a["withdrawable"] == 1_944_443


# ---------- Withdrawals (one booking at a time) ----------

PDF = b"%PDF-1.4 bill"


def withdraw(client, broker, lead_id, amount, *, bill: bytes | None = PDF, note="Invoice 12"):
    files = {"file": ("bill.pdf", bill, "application/pdf")} if bill is not None else None
    return client.post(f"/brokerage/{lead_id}/withdrawals", data={"amount": str(amount), "note": note}, files=files, headers=broker)


def booking_row(client, broker, lead_id):
    return next(r for r in mine(client, broker)["records"] if r["leadId"] == lead_id)


def test_each_booking_is_withdrawn_on_its_own(client, mail):
    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    broker, first = booked_lead(client, mail)  # ₹2,00,000 brokerage: ₹1,80,000 withdrawable, ₹20,000 on hold
    _, second = booked_lead(client, mail, mobile="9876505678", amount=5_000_000)  # ₹1,00,000: ₹90,000 withdrawable
    assert booking_row(client, broker, first)["balance"] == {"withdrawable": 180_000, "requested": 0, "paid": 0, "available": 180_000}
    assert mine(client, broker)["balance"]["available"] == 270_000  # dashboard total

    # Never more than that booking has, even if the broker has more in all.
    assert withdraw(client, broker, second, 90_000.01).status_code == 422
    assert withdraw(client, broker, first, 0).status_code == 422
    assert withdraw(client, broker, first, "12.345").status_code == 422
    assert withdraw(client, broker, first, 1000, bill=b"not a pdf").status_code == 422
    res = withdraw(client, broker, first, 100_000)
    assert res.status_code == 201, res.text
    w = res.json()
    assert (w["status"], w["billName"], w["leadId"], w["customer"]) == ("requested", "bill.pdf", first, "Asha Roy")
    assert w["balance"]["available"] == 80_000
    assert withdraw(client, broker, first, 80_000.5).status_code == 422  # the waiting request counts
    assert withdraw(client, broker, first, 80_000, bill=None).status_code == 201  # the bill is optional
    assert booking_row(client, broker, first)["balance"]["available"] == 0
    assert booking_row(client, broker, second)["balance"]["available"] == 90_000  # untouched
    data = mine(client, broker)
    assert data["balance"] == {"withdrawable": 270_000, "requested": 180_000, "paid": 0, "available": 90_000}
    assert {x["leadId"] for x in data["withdrawals"]} == {first}

    # The lead's page shows its own requests.
    detail = client.get(f"/enquiries/{first}", headers=broker).json()["Brokerage"]
    assert detail["balance"]["available"] == 0 and len(detail["withdrawals"]) == 2
    assert client.get(f"/enquiries/{second}", headers=broker).json()["Brokerage"]["withdrawals"] == []

    # Releasing the hold makes more withdrawable on that booking.
    client.post(f"/admin/brokerage/{first}/release", headers=admin)
    assert booking_row(client, broker, first)["balance"]["available"] == 20_000


def test_admin_acknowledges_then_closes_a_withdrawal_as_paid(client, mail, push):
    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    client.post("/auth/check-email", json={"email": ABC_EMAIL, "pushToken": "ExponentPushToken[abc]"})
    broker, lead_id = booked_lead(client, mail)
    wid = withdraw(client, broker, lead_id, 50_000).json()["id"]

    listed = client.get("/admin/withdrawals", headers=admin).json()
    assert listed["waiting"] == 1
    row = listed["records"][0]
    assert (row["id"], row["leadId"], row["customer"], row["amount"], row["status"]) == (wid, lead_id, "Asha Roy", 50_000, "requested")
    assert row["booking"] == {"withdrawable": 180_000, "requested": 50_000, "paid": 0, "available": 130_000} and row["partnerName"]
    bill = client.get(f"/admin/withdrawals/{wid}/bill", headers=admin)
    assert bill.status_code == 200 and bill.content == PDF and bill.headers["content-type"] == "application/pdf"
    assert client.get(f"/admin/withdrawals/{wid}/bill", headers=broker).status_code in (401, 403)

    assert client.post(f"/admin/withdrawals/{wid}/close", json={}, headers=admin).status_code == 409  # acknowledge first
    res = client.post(f"/admin/withdrawals/{wid}/acknowledge", headers=admin)
    assert res.status_code == 200 and res.json()["status"] == "acknowledged" and res.json()["acknowledgedBy"]
    assert push.sent[-1]["data"] == {"type": "withdrawal_update", "withdrawalId": wid, "leadId": lead_id, "status": "acknowledged"}
    assert client.post(f"/brokerage/withdrawals/{wid}/cancel", headers=broker).status_code == 409  # too late to cancel
    assert client.post(f"/admin/withdrawals/{wid}/acknowledge", headers=admin).status_code == 409

    res = client.post(f"/admin/withdrawals/{wid}/close", json={"reference": "UTR123456"}, headers=admin)
    assert res.status_code == 200 and res.json()["status"] == "paid" and res.json()["reference"] == "UTR123456"
    assert push.sent[-1]["title"] == "Brokerage paid"
    assert client.get("/admin/withdrawals", headers=admin).json()["records"] == []  # nothing open
    assert client.get("/admin/withdrawals", params={"status": "paid"}, headers=admin).json()["records"][0]["id"] == wid
    assert booking_row(client, broker, lead_id)["balance"] == {"withdrawable": 180_000, "requested": 0, "paid": 50_000, "available": 130_000}


def test_a_broker_cancels_a_waiting_request_and_sales_managers_cannot_handle_them(client, mail):
    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    broker, lead_id = booked_lead(client, mail)
    _, rina = add_manager(client, admin, "Rina", (PROJECT,))
    wid = withdraw(client, broker, lead_id, 180_000).json()["id"]
    assert client.get("/admin/withdrawals", headers=rina).status_code in (401, 403)
    assert client.post(f"/admin/withdrawals/{wid}/acknowledge", headers=rina).status_code in (401, 403)
    res = client.post(f"/brokerage/withdrawals/{wid}/cancel", headers=broker)
    assert res.status_code == 200 and res.json()["status"] == "cancelled" and res.json()["balance"]["available"] == 180_000
    assert client.post(f"/admin/withdrawals/{wid}/acknowledge", headers=admin).status_code == 409


def test_withdrawals_only_on_the_brokers_own_bookings(client, mail):
    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    broker, lead_id = booked_lead(client, mail)
    assert withdraw(client, broker, "00QNOTMINE0000000A", 1).status_code == 404
    assert withdraw(client, admin, lead_id, 1).status_code in (401, 403)


def test_a_cancelled_booking_leaves_nothing_more_to_withdraw(client, mail):
    admin = bearer(admin_token(client))
    terms(client, admin, brokeragePercent=2)
    broker, lead_id = booked_lead(client, mail)
    assert withdraw(client, broker, lead_id, 100_000).status_code == 201
    webhook(client, leadId=lead_id, opportunityStage="Booking Cancelled", changedAt="2026-12-12 10:00:00")
    assert booking_row(client, broker, lead_id)["balance"]["available"] == 0
    assert withdraw(client, broker, lead_id, 1).status_code == 422
