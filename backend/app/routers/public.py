"""
Public pages Google Play links to: the Privacy policy (/privacy) and how to delete an account (/delete-account).
Behind nginx they're https://<domain>/api/privacy and /api/delete-account. The company name, app name and contact
come from .env (COMPANY_NAME, APP_NAME, PRIVACY_EMAIL, PRIVACY_PHONE).
"""

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.config import get_settings

router = APIRouter(tags=["Public pages"], include_in_schema=False)

UPDATED = "14 December 2026"

STYLE = """
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:760px;margin:0 auto;padding:32px 20px 64px;
color:#14293B;line-height:1.6}h1{font-size:28px;margin:0 0 4px}h2{font-size:19px;margin:32px 0 8px}
.muted{color:#5b6b7a;font-size:14px}ul,ol{padding-left:22px}li{margin:4px 0}a{color:#1C4F78}
.box{background:#f3f6f9;border-radius:10px;padding:16px 20px;margin:20px 0}
"""


def _contact() -> str:
    s = get_settings()
    parts = []
    if s.privacy_email:
        e = escape(s.privacy_email)
        parts.append(f'email <a href="mailto:{e}">{e}</a>')
    if s.privacy_phone:
        parts.append(f"call {escape(s.privacy_phone)}")
    if not parts:
        return f"contact your {escape(s.company_name)} sales manager"
    return " or ".join(parts)


def _page(title: str, body: str) -> HTMLResponse:
    s = get_settings()
    html = (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)} | {escape(s.app_name)}</title><style>{STYLE}</style></head><body>{body}</body></html>"
    )
    return HTMLResponse(html, headers={"Cache-Control": "public, max-age=3600"})


@router.get("/privacy", response_class=HTMLResponse)
def privacy_policy():
    s = get_settings()
    company, app = escape(s.company_name), escape(s.app_name)
    return _page("Privacy policy", f"""
<h1>Privacy policy</h1>
<p class="muted">{app} app · Last updated {UPDATED}</p>

<p>{app} is the app {company} provides to its registered channel partners (real estate brokers) to register, submit
customer leads, follow their progress, see project information and track brokerage. This policy explains what personal data
the app collects, why, who it is shared with, and the choices you have. It applies to the {app} Android app and the services
behind it.</p>

<h2>Who is responsible</h2>
<p>{company} is responsible for the personal data processed through {app}. For any question about your data, {_contact()}.</p>

<h2>What we collect</h2>
<ul>
<li><strong>Your registration details:</strong> your name or firm name, mobile number, email address, phone, address,
website, RERA registration number, PAN and GSTIN, and any other details the registration form asks for.</li>
<li><strong>Your documents:</strong> copies of your RERA, PAN, GST or other documents that you choose to upload, and bills
you attach to a brokerage withdrawal request.</li>
<li><strong>Login data:</strong> one-time login codes (stored only in a scrambled form and valid for a few minutes), your
password if you set one (stored only as a secure hash), and the time and method of each login.</li>
<li><strong>Leads you submit:</strong> your customer's name, mobile number, email address and the details on the lead form,
such as the project, budget, configuration and preferred site visit date. Please submit a customer only with their
permission.</li>
<li><strong>Brokerage and withdrawals:</strong> the bookings, brokerage amounts and withdrawal requests linked to your
account.</li>
<li><strong>Notification token:</strong> if you allow notifications, a token that lets us send notifications to your phone.</li>
</ul>
<p>The app does not collect your location, contacts, call logs, browsing history or advertising ID, does not show ads, and
does not use analytics or tracking tools. Photos and files are read only when you choose one to upload.</p>

<h2>Why we use it</h2>
<ul>
<li>To review and approve your registration as a channel partner, and to verify your RERA, PAN and GST details.</li>
<li>To log you in securely, including sending login codes by SMS, WhatsApp or email.</li>
<li>To record, review and follow up the leads you submit, arrange site visits, and attribute bookings to you.</li>
<li>To calculate and pay brokerage, and process withdrawal requests.</li>
<li>To send you notifications about your account and your leads.</li>
<li>To prevent misuse, keep the service secure, and meet legal, tax and regulatory obligations.</li>
</ul>

<h2>Who we share it with</h2>
<p>We do not sell your personal data or share it for advertising. It is shared only with:</p>
<ul>
<li>{company}'s own staff who manage channel partners, sales and accounts, including the sales manager for each project.</li>
<li>Service providers who process it on our behalf and only for this purpose: Salesforce (customer relationship
management, where your account and leads are kept), Microsoft Azure (hosting of the app's server), our SMS and WhatsApp
providers (to deliver login codes), our email provider, and Expo and Google Firebase Cloud Messaging (to deliver
notifications).</li>
<li>Authorities, where the law requires it.</li>
</ul>
<p>Leads are not shown to other brokers. Customer mobile numbers are shown in part only to {company} staff who review leads.</p>

<h2>How we protect it</h2>
<p>All data travels over encrypted connections (HTTPS). Passwords and login codes are stored only as one-way hashes, and
access to the data is limited to the staff and providers who need it.</p>

<h2>How long we keep it</h2>
<p>We keep your data while your channel partner account is active. When you delete your account, we remove your app login
data straight away and erase your other personal data, except what we must keep for legal, tax or accounting purposes (for
example records of bookings and brokerage paid), which is kept only as long as the law requires.</p>

<h2>Your choices and rights</h2>
<ul>
<li>You can see and correct your details by contacting us, and change your password in the app.</li>
<li>You can turn notifications off in your phone's settings.</li>
<li>You can delete your account at any time: in the app, open <strong>Profile → Delete account</strong>, or see
<a href="delete-account">Delete your account</a>.</li>
<li>You can ask us to access, correct or erase your personal data, or raise a concern, under applicable law including
India's Digital Personal Data Protection Act, 2023: {_contact()}.</li>
</ul>

<h2>Children</h2>
<p>{app} is for registered real estate professionals and is not meant for anyone under 18.</p>

<h2>Changes</h2>
<p>If we change this policy, we will update the date above and, for important changes, tell you in the app.</p>
""")


@router.get("/delete-account", response_class=HTMLResponse)
def delete_account_page():
    s = get_settings()
    company, app = escape(s.company_name), escape(s.app_name)
    return _page("Delete your account", f"""
<h1>Delete your {app} account</h1>
<p class="muted">{app} app by {company}</p>

<h2>In the app</h2>
<ol>
<li>Open {app} and log in.</li>
<li>Go to <strong>Profile</strong>.</li>
<li>Tap <strong>Delete account</strong> and confirm.</li>
</ol>

<h2>Without the app</h2>
<p>If you can't open the app, {_contact()}, and include your registered mobile number or email address. We'll confirm the
request with you before deleting the account.</p>

<div class="box">
<h2 style="margin-top:0">What happens</h2>
<ul>
<li>Straight away: you are logged out on every device, your app password and notification token are removed, and the
account can no longer be used in the app.</li>
<li>Within 30 days: your channel partner account is deactivated and your personal data and documents are erased.</li>
<li>Kept: records we must keep by law, such as bookings, brokerage paid and invoices, for as long as tax and accounting
law requires. Leads you submitted stay with {company} as business records of its customers.</li>
</ul>
</div>

<p>See our <a href="privacy">Privacy policy</a> for more.</p>
""")
