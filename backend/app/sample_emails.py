"""
Samples of the emails staff get, for Settings -> Email -> "Send a test email": made-up details through the real
templates, with a sample PDF where the real one has files. Their buttons open the real pages with TEST_TOKEN, which
only confirm that the link works (so PUBLIC_BASE_URL is checked too); nothing is stored or decided.
"""

from typing import Literal

from app import lead_approvals, reviews, staff_emails
from app.config import get_settings
from app.models import AdminUser
from app.notify import Attachment
from app.security import TEST_TOKEN
from app.staff_emails import StaffEmail

Kind = Literal["simple", "registration", "lead", "booked", "claim"]

BROKER, CUSTOMER, PROJECT = "Sample Realty", "Asha Sample", "Sample Project"


def _pdf(text: str) -> bytes:
    """A one-page PDF that opens in any viewer."""
    stream = f"BT /F1 18 Tf 60 760 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    xref = b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + xref + b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % len(out)


class _Capture:
    """Takes the email a template would send, so a problem sending it can be shown to the admin."""

    def __init__(self):
        self.emails: list[StaffEmail] = []

    def send(self, to, subject, text, html, attachments=()):
        self.emails.append(StaffEmail(to, subject, text, html, attachments))


def build(kind: Kind, to: str, admin: AdminUser) -> StaffEmail:
    """As an admin would get it, addressed to `to`."""
    base = get_settings().public_base_url
    user = AdminUser(email=to, name=admin.name, role=admin.role)
    captured = _Capture()
    if kind == "registration":
        url = f"{base}/broker-review/review?token={TEST_TOKEN}"
        link = reviews.ReviewEmail(to, admin.name, f"{url}&action=approve", f"{url}&action=deny", [("PAN", url)])
        partner = {"Name": BROKER, "CP_Mobile__c": "9800000000", "CP_Email__c": "sample@example.com", "RERA_NO__c": "WBRERA/SAMPLE/0001", "PAN__c": "ABCDE1234F"}
        reviews.send_review_emails(captured, partner, [link], attachments=[Attachment("PAN - sample.pdf", "application/pdf", _pdf("Sample document"))])
    elif kind == "lead":
        url = f"{base}/lead-review?token={TEST_TOKEN}"
        link = lead_approvals.ReviewEmail(to, admin.name, f"{url}&action=approve", f"{url}&action=reject")
        rows = [("Customer", CUSTOMER), ("Project", PROJECT), ("Site visit date", "01 Jan 2027"), ("Channel Partner", BROKER)]
        lead_approvals.send_review_emails(captured, CUSTOMER, PROJECT, rows, [], [link])
    elif kind == "booked":
        rows = [("Customer", CUSTOMER), ("Project", PROJECT), ("Channel Partner", BROKER), ("Booked on", "01 Jan 2027"),
                ("Booking amount", "₹1,00,00,000"), ("Brokerage", "₹2,00,000 (2%)")]
        captured.emails.append(staff_emails.booked_email(user, CUSTOMER, PROJECT, BROKER, rows))
    elif kind == "claim":
        rows = [("Channel Partner", BROKER), ("Amount claimed", "₹1,80,000"), ("Customer", CUSTOMER), ("Project", PROJECT),
                ("Booking amount", "₹1,00,00,000"), ("Brokerage", "₹2,00,000 (2%)"), ("Bills", "sample-bill.pdf")]
        bill = Attachment("sample-bill.pdf", "application/pdf", _pdf("Sample bill"))
        captured.emails.append(staff_emails.claim_email(user, BROKER, 18_000_000, rows, [bill], TEST_TOKEN))
    else:
        return StaffEmail(
            to, "AmbujaNeotia Partner360: test email",
            "This is a test from the Partner Admin portal. Login codes and notifications are sent from this account.",
            "<p>This is a test from the Partner Admin portal.</p><p>Login codes and notifications are sent from this account.</p>",
        )
    [e] = captured.emails
    note = "TEST EMAIL with made-up details, sent from the Partner Admin portal. Nothing needs a decision."
    return StaffEmail(to, f"[TEST] {e.subject}", f"{note}\n\n{e.text}",
                      f'<p style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:10px 0;color:#A35500;font-weight:bold">{note}</p>{e.html}',
                      e.attachments)
