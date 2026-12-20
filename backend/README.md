# Ambuja Neotia Partner API (backend)

FastAPI + PostgreSQL service between the apps and Salesforce:

```
Mobile app ─┐                          ┌──▶ Salesforce APIs (partners, leads, projects)
            ├──▶  backend (this)  ─────┤
Admin portal┘          ▲               └──▶ Expo push service, SMTP mail server
                       └── Salesforce webhook (partner status / "added" changed)
```

It owns logins (broker email with an emailed code or an optional password, admin email + password), sessions, the "account ready" push and
the audit log. Broker, enquiry and project data stays in Salesforce. The apps call the same paths
and get the same JSON as before, so pointing them at this service is a config change:
`EXPO_PUBLIC_API_BASE_URL` (mobile) and `VITE_API_BASE_URL` (admin).

## Run locally

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env            # macOS/Linux: cp
```

Create the database once (in `psql` as the `postgres` user):

```sql
CREATE ROLE broker_app LOGIN PASSWORD 'broker_app';
CREATE DATABASE broker_app OWNER broker_app;
```

Then:

```bash
python -m app.cli create-admin --email admin@ambujaneotia.com --name "Portal Admin"   # prompts for a password (8+ chars)
uvicorn app.main:app --reload --reload-include .env --port 8000   # also restarts when .env changes
```

API docs: http://localhost:8000/docs. With `SALESFORCE_MODE=mock` it serves the same demo data as the
apps, login codes are printed in the server log (`SMS_PROVIDER=console`, `EMAIL_PROVIDER=console`), and
`POST /dev/partners/{id}/mark-added` stands in for an admin adding a broker in Salesforce.

Tests (SQLite, fake email and push; no PostgreSQL needed): `pytest`

## Endpoints the apps call

Errors are always `{ "message": "..." }`. Bearer tokens come from the login endpoints.

| Who | Method + path | Notes |
|-----|---------------|-------|
| public | `POST /auth/check-mobile` | `{ mobile, pushToken? }` → `{ exists, account?, project? }`; stores the push token |
| public | `POST /auth/check-email` | `{ email, pushToken? }` → same |
| public | `GET /auth/account-form` | The registration form's fields and section names (admin-managed, see "Account form") |
| public | `POST /auth/register` | `{ fields: { key: value }, pushToken? }` (or, from older apps, a flat object by Account API name), checked against the account form → `{ id: "REG…", status: "Pending Approval" }`. Kept in our database, **not** sent to Salesforce (see "Registration and approval"); 409 if the email or mobile is already a partner or has a registration in progress |
| public | `POST /auth/otp/request` | `{ mobile }` (a partner's `CP_Mobile__c`) → 6-digit code by SMS, `{ channel: "sms", maskedMobile }`; or `{ email }` (`CP_Email__c`) → by email, `{ channel: "email", maskedEmail }`. Only when `Active` and added (403 otherwise); 30 s between codes, 5 per hour per mobile/email |
| public | `POST /auth/otp/verify` | `{ mobile, otp }` or `{ email, otp }` → `{ token, user }`; codes last 5 min, 5 wrong tries kill the code; an SMS code only works with the mobile |
| public | `POST /auth/password-login` | `{ mobile, password }` or `{ email, password }` → `{ token, user }`; 5 failures lock for 15 min |
| broker | `POST /auth/password` | `{ newPassword, currentPassword? }`; set after a code login, or change it (current password needed from a password session); logs out other devices |
| broker | `POST /auth/logout` | |
| broker | `GET /me`, `GET /dashboard/summary` | |
| broker | `GET /enquiries`, `GET /enquiries/{id}`, `GET /enquiries/{id}/status-history`, `POST /enquiries` | Leads (the paths keep their old name). Always the caller's own; another broker's id → 404; `Channel_Partner__c` set from the session. `POST` → `pendingApproval: true`: the lead waits for approval (see below), duplicates included |
| broker | `GET /projects`, `GET /projects/{id}` | |
| broker | `GET /brokerage` | `{ summary, records, balance, withdrawals }`: brokerage on the caller's bookings, each with its own `balance` (see "Brokerage"); `balance` = totals for the dashboard. `GET /enquiries/{id}` carries the lead's as `Brokerage`, with its `balance` and `withdrawals` |
| broker | `POST /brokerage/{leadId}/withdrawals` | multipart `amount` (rupees, 2 decimals), `note?`, `files?` (up to 10 bills: PDF/JPG/PNG ≤ 5 MB each, 30 MB together), `filenames?` (their names, same order); older apps send one `file?` and `filename?`. One booking per request, up to its `balance.available` (422 otherwise) |
| broker | `POST /brokerage/withdrawals/{id}/cancel` | until it's approved (409 after) |
| public | `POST /admin/auth/login` | `{ email, password }` → `{ token, user }`; 5 failures lock for 15 min |
| admin | `POST /admin/auth/logout` | |
| admin | `GET /admin/overview?from=`, `GET /admin/brokers?status=&search=&from=`, `GET /admin/brokers/{id}` | metrics are computed here from Salesforce data |
| admin, HOD | `POST /admin/brokers/{id}/approve` `{ all, projectIds }`, `POST /admin/brokers/{id}/reject` `{ reason }` | The projects the broker will see, at least one ("Who sees which project"). Approve creates the account in Salesforce → `{ id, status, salesforceId }`, or `{ id, status: "Approved", syncError }` if Salesforce refused it. Reject never reaches Salesforce. Audited |
| admin, HOD | `PUT /admin/projects/{id}/salesforce-documents` `{ show }` | Whether brokers see the documents and files Salesforce holds for the project in Brochures. Off by default; uploads made in the portal always show. The projects list carries `media.showSalesforceDocs` and `media.salesforceDocuments` |
| admin, HOD | `PUT /admin/brokers/{id}/projects` `{ all, projectIds }` | Changes the projects an approved broker sees → `{ all, projectIds }`. An HOD changes only their own projects |
| admin | `POST /admin/brokers/{id}/restore` | A broker who deleted their account in the app can log in to it again (with a code); they're emailed. 409 if it isn't deleted. Brokers carry `deletedAt`; `GET /admin/brokers?deleted=true` lists only those. Registering again with a deleted account's email or mobile is refused (409) with a message to ask for a restore. Audited |
| admin | `GET /admin/settings/salesforce` | Settings -> Salesforce: the org the credentials reach (org ID, instance, sandbox or production), how many broker accounts and projects it has, and the brokers and projects our database holds that it doesn't (e.g. from the test sandbox), with their leads, bookings and withdrawals |
| admin | `POST /admin/settings/salesforce/clean` | `{brokers, projects, allActivity, confirm: "DELETE"}`: removes those brokers (logins, registrations, documents, project lists, leads, withdrawals), the setup of those projects (with their leads and uploaded files), or every lead, lead request, booking and withdrawal. Refused (409) if Salesforce can't be read or lists no brokers or projects. Records the org as the data's own; audited |
| admin | `GET /admin/settings/salesforce/credentials`, `PUT .../credentials/{production|sandbox}`, `POST .../credentials/{env}/test`, `PUT /admin/settings/salesforce/use` | Salesforce credentials entered in the portal, one set per org (secrets encrypted, never returned; blank keeps the saved one; the login URL must be https on salesforce.com). `use` `{env}` switches this server to a set after checking it logs in (`null` = .env); applies to the next request. Audited |
| admin | `POST /admin/settings/salesforce/confirm-org` | Records the connected org as the data's own without removing anything |
| admin | `POST /admin/brokers/{id}/sync` | Retries creating an approved registration in Salesforce; 502 with Salesforce's message if it fails again |
| admin | `GET /admin/enquiries?search=&status=&brokerId=&projectId=&from=&to=` | |
| admin | `GET /admin/projects` | projects Salesforce makes available, each with `access: { restricted, brokerIds }` |
| admin | `PUT /admin/projects/{id}/media/icon` or `/cover` (multipart `file`), `DELETE` the same | PNG/JPG/WebP checked by content; icon ≤ 1 MB, cover ≤ 5 MB. Served at `/media/<random>.png`. Audited |
| admin | `PUT /admin/projects/{id}/videos` | `{ videos: [{ title, url }] }`, https links, up to 10; YouTube links get a thumbnail |
| admin | `PUT /admin/projects/{id}/access` | `{ restricted, brokerIds }`. `restricted: false` = every broker (the default); `true` = only `brokerIds` (none = hidden from all). Audited |
| admin, HOD | `GET /admin/brokerage?status=all\|on_hold\|released\|pending\|cancelled&projectId=` | bookings with their brokerage; HODs get their projects only |
| admin, HOD | `PUT /admin/projects/{id}/brokerage` | `{ brokeragePercent?, withdrawablePercent? }` (0–100, 2 decimals). Audited |
| admin, HOD | `GET /admin/withdrawals?status=open\|requested\|acknowledged\|paid\|rejected\|cancelled\|all` | `{ waiting, records }`; `open` (default) = requested, or approved (`acknowledged`) but not paid, oldest first; each with the booking's `booking` balance |
| admin, HOD | `POST /admin/withdrawals/{id}/acknowledge`, `.../reject` `{ reason }`, `.../close` `{ reference? }` | approve, or reject until it's paid; close as paid once transferred (409 out of order). Closing returns `opened`: the rest of the booking's brokerage, if this payment made it withdrawable. Each pushes to the broker. Audited |
| admin, HOD | `GET /admin/withdrawals/{id}/bill?n=` | one of the attached `bills`, from 0 |
| Salesforce | `POST /webhooks/salesforce/partner-updated` | see below |
| Salesforce | `POST /webhooks/salesforce/lead-updated` | a lead's status changed; see below |

## SMS login codes (Gupshup)

Brokers log in with their mobile number by default; the code goes out through Gupshup's Enterprise SMS API
(`app/sms.py`). An admin can enter the account in the portal (**Settings → SMS (Gupshup)**: user ID, password,
sender ID, DLT entity and template IDs and the approved template text, with a test button); the password is stored
encrypted with a key derived from `SECRET_KEY`, and saved portal details take priority. Otherwise set in `.env`,
all from the client's Gupshup account and DLT registration:

| Setting | What it is |
|---------|------------|
| `SMS_PROVIDER=gupshup` | `console` (default) prints codes in the log in development; in production without Gupshup, SMS login answers 502 |
| `GUPSHUP_USERID`, `GUPSHUP_PASSWORD` | Enterprise SMS API user ID and password |
| `GUPSHUP_SENDER_ID` | The 6-letter DLT header, e.g. `AMBNEO` |
| `GUPSHUP_ENTITY_ID` | DLT Principal Entity (PE) ID |
| `GUPSHUP_TEMPLATE_ID` | DLT Template ID of the OTP template |
| `SMS_LOGIN_TEMPLATE` | The approved template text word for word, with `{code}` where DLT has `{#var#}`. Operators block any mismatch |

The sender ID and both DLT IDs can be left empty when Gupshup keeps them with the account. Texts with characters an ordinary
SMS can't have (Hindi, ₹, curly quotes) are sent as Unicode.

**Delivery reports** (`app/sms_delivery.py`): Gupshup accepting an SMS doesn't mean it arrives. The portal's SMS settings show
an address (`/webhooks/gupshup/sms/<secret>`) to paste into Gupshup under Settings → Advanced Account Settings → Realtime
Delivery URL, and then whether the latest messages were delivered, or why not. Both of Gupshup's formats work (GET, and POST
with a JSON array). Only the last 4 digits of the number are kept, for 30 days. Changing `SECRET_KEY` changes the address.

Test it with `ENVIRONMENT=development SMS_PROVIDER=gupshup` and a real broker mobile before going live.


## WhatsApp login codes (Gupshup)

Instead of SMS, mobile login codes can go on WhatsApp through Gupshup (`app/whatsapp.py`), with a Meta-approved
**Authentication** template. An admin sets it in the portal (**Settings → WhatsApp**) and switches on **Send mobile login
codes on WhatsApp**. Gupshup has two kinds of accounts:

- **API key** (api.gupshup.io): API key, app name, business number with country code, and template ID.
- **User ID and password** (Enterprise gateway, `GUPSHUP_WHATSAPP_URL`): the WhatsApp account's user ID and password (not the
  SMS account's), and the approved template text and footer, which Gupshup compares word for word. The code is sent again as
  `buttonUrlParam` for the Copy code button. Gupshup refuses numbers that haven't opted in (error 315); with **Opt brokers in
  when they ask for a code** on, we call `OPT_IN` for that number and send once more. That marks the number as agreeing to the
  company's WhatsApp messages, so it's off unless an admin decides to.

Whether each message arrived: in the Gupshup console, App > Integration > Webhooks, a webhook for **Campaign Manager and
API → Delivery events** with the address shown in the portal (`/webhooks/gupshup/whatsapp/<secret>`). Account and template
events sent there are written to the log.

The API key or password is stored encrypted with a key derived from `SECRET_KEY`. While WhatsApp is switched off, codes go by
SMS exactly as above; email codes are never affected. `/auth/otp/request` answers `"channel": "whatsapp"` and the app says so.
The test button works before switching on. Gupshup accepting a message doesn't guarantee delivery (it's
asynchronous), so check the test phone.

## Who sees which project

Three layers. Salesforce decides which projects are in the app at all (its projects endpoint). On top of that an
admin can limit any project to selected brokers on the portal's **Projects** page; the choice is stored here
(`project_access`, `project_brokers`), not in Salesforce. A broker only gets projects open to them in
`GET /projects`, gets 404 for others' brochures, and can't submit leads for them. Their existing leads stay
visible.

Each broker can also have their own list (`broker_access`, `broker_projects`), chosen by the HOD or admin who approves the
registration (portal, or the page behind the email's Approve button) and changed later on the broker's page
(`PUT /admin/brokers/{id}/projects` `{ all, projectIds }`, the same body `POST /admin/brokers/{id}/approve` needs). They then
see only those. `all` (admins only) = no list: every project open to brokers, also later ones, as for brokers approved before
this existed. HODs choose among their own projects and leave the others as they are. Choosing a limited project for a broker
adds them to its selected brokers, and the other way round (`app/project_access.py`).

## Project look & media

On the portal's **Projects** page an admin can give each project an icon (logo), a cover image and video links.
Images are uploaded to this backend (`MEDIA_DIR`, default `backend/media/`) and served publicly at `/media/...`
under random names; an uploaded cover replaces Salesforce's `imageUrl`. Videos are links (YouTube, Vimeo, ...),
not uploads. The broker app's project list and details include `Icon_URL__c`, `Cover_Image_URL__c` and
`Videos[]` (`Title`, `URL__c`, `Thumbnail_URL__c`). Paths are relative; the apps prefix their API base URL.

## What we expect from Salesforce

**1. Salesforce's standard REST API** (`app/salesforce/live.py`), logged in with OAuth 2.0 client credentials
through a Connected App (`SALESFORCE_TOKEN_URL`, `SALESFORCE_CLIENT_ID`, `SALESFORCE_CLIENT_SECRET`). No custom
Apex endpoints are needed. Existing data is read live; nothing is copied or imported.

| Data | Salesforce object and fields |
|------|------------------------------|
| Channel Partners | `Account`, record type "Channel Partner": `Name`, `CP_Mobile__c`, `CP_Email__c`, `RERA_NO__c`, `PAN__c`, `GSTIN__c`, `Profession__c`, `CP_Address__c`, `Website` |
| Approval | `Account.Approval_Status__c`: Pending Approval / Approved / Rejected. Blank = a partner from before the app, treated as approved |
| "Added in Salesforce" | `SALESFORCE_PARTNER_ADDED_FIELD` (an Account field, once it exists). Until then Approved (or blank) counts as added |
| Rejection reason | `SALESFORCE_REJECTION_REASON_FIELD` once it exists; until then kept in our database |
| Projects | Salesforce's Apex REST endpoint `GET /services/apexrest/v1/broker-app/projects` (`SALESFORCE_PROJECTS_ENDPOINT`), which returns only the projects brokers may see, so Salesforce owns the visibility rule. Returns only projects with `Is_Available_For_Broker_App__c` = Yes and `Status__c` = Active, as a JSON array of `{ projectId, projectName, projectStatus, address, projectType, imageUrl, websiteUrl, brochureUrl, paymentScheduleUrl, planBrochureUrl }` (spec of 6 Nov 2026; URLs are often null, `[]` = none switched on). Read live on every request; a project not in the list is hidden and takes no leads. Empty setting = query `Project__c` where `SALESFORCE_PROJECT_VISIBLE_FIELD` is ticked/Yes instead; brochure links from `Brochure_URL__c`, `Plan_Brochure_URL__c`, `Payment_Schedule_URL__c`, `Website_URL__c`, `Site_Address_Map_Link__c`; cover `Image_URL__c` |
| Leads | `Lead` with lookups `Project__c` and `Channel_Partner__c` (names configurable). **Waiting on access:** the integration user needs read + create on Lead, and Field History Tracking on `Lead.Status` for the status timeline. Then set `SALESFORCE_LEAD_OBJECT=Lead` |

Mobile numbers are matched on their digits only, so stored formats such as `98300 12345` or `09830012345` still match.
Login codes go to `CP_Email__c`, so a partner without an email can't log in until it is filled in.

**2. Webhook Salesforce calls** whenever a Channel Partner's `Approval_Status__c` or "added" field changes:

```http
POST https://<our-api>/webhooks/salesforce/partner-updated
Content-Type: application/json
X-Signature: <hex HMAC-SHA256 of the raw body, key = SALESFORCE_WEBHOOK_SECRET>

{ "accountId": "001XXXXXXXXXXXX" }
```

We re-read the account through API 1 (the payload is just a pointer), update our copy, and the first
time the broker is `Active` with `Added__c` true we send the "account ready" push. Repeats are safe.
Respond-code 2xx means done; Salesforce should retry on anything else.

**Webhook Salesforce calls when a lead's status or site visit date changes** (signed the same way):

```http
POST https://<our-api>/webhooks/salesforce/lead-updated
Content-Type: application/json
X-Signature: <hex HMAC-SHA256 of the raw body, key = SALESFORCE_WEBHOOK_SECRET>

{ "leadId": "00QXXXXXXXXXXXXXXX", "opportunityId": "006XXXXXXXXXXXXXXX", "status": "Qualified",
  "opportunityStage": "Visit Done", "siteVisitDate": "2026-11-12T11:00:00+05:30",
  "changedAt": "2026-11-10T09:30:00Z", "changedBy": "Priya Sen" }
```

`leadId` and/or `opportunityId` is required, and so is `status` until the lead is converted. Once `opportunityId` is
sent, `leadId` and `status` are optional (empty strings count as not sent; a missing status keeps the current one), so
an update may name only the Opportunity (we store it the first time it's sent with the lead). Stage names are matched
without regard to capitalisation; `siteVisitDate` (the Lead's Site Visit Date, `New_Site_Visit_Date__c`: `YYYY-MM-DD`
or an ISO 8601 date-time; left out = unchanged),
`changedAt` (ISO 8601) and `changedBy` are optional; times without a zone are GMT, as Salesforce sends them. `unitPriceInclParking` (rupees, may be null) comes with a booked stage (see "Brokerage"); the answer then has `booking` set to the booking's brokerage status. A new visit date with the same status counts as a change. `status` is always the Lead Status; once converted, `opportunityStage` carries the Opportunity's Stage (StageName, a
separate picklist: Site Visit, Visit Confirmed, Visit Done, Revisit, Booked, Closed Won, ...), stored next to it (left
out = unchanged). With a stage, it decides the visit split: Site Visit / Visit Confirmed = confirmed, Visit Done or any
later stage = done. The newest update by `changedAt` wins: an older one
arriving late goes into the history but doesn't replace the current status or visit date. We update our copy of the
lead (my leads, lead history and the dashboards read it), add the change to the lead's history, and push "Lead
update" to the broker who submitted it. Answers: 200 `{"received": true, "known": true, "changed": true|false, ...}`;
`known: false` for a lead not created through the app (ignored, no retry needed); `changed: false` for a repeat of
the current status (safe to resend); 401 bad signature; 422 bad body. Retry on anything else.

Dashboards split site visits by that date (`app/metrics.py` `visit_stage`): **visit confirmed** = status Visit confirmed
with the date still ahead or not set; **visit done** = Visit confirmed or Qualified with the date passed (a date without a
time counts as done the day after). Salesforce has no "visit done" status, so a no-show counts as done until the status
changes. **Qualified** (Salesforce's converted Lead Status) is the conversion figure, and **Booked** counts converted
leads whose Opportunity stage is Booked or Closed Won (Booking Cancelled doesn't count).

**3. Leads.** Nothing a broker submits goes to Salesforce until it's approved (`app/lead_approvals.py`):

1. `POST /enquiries` keeps the lead in our `lead_requests` table ("LRQ…" Id, shown to the broker as "Awaiting approval")
   and emails every active admin and the project's HODs and sales managers (portal: Settings → Users) all its details
   with Approve/Reject links (`/lead-review`). Admins can also decide on the portal's Leads page. The first decision
   counts. Without working SMTP no emails go out, and only the portal works.
2. **Duplicates** (same mobile number, any project or broker) are always accepted from the broker. The email, the review
   page and the portal then show every lead and submission of that customer side by side: channel partner, project, site
   visit, status and history, after re-reading them from Salesforce. The one whose site visit was **done** first (the
   Opportunity reached Visit Done or later) is marked and on top; when none is done, the earliest visit date is. A date
   that only passed doesn't count as done. In one click a reviewer picks a waiting lead (created in Salesforce, the other
   waiting ones are rejected) or keeps an existing one (the waiting ones are rejected); they can also decide just one.
   Another project's waiting leads stay with its reviewers. Brokers never see who has the customer.
   Not accepted at all (409, `lead_approvals.closed_to_new_leads`): a customer who has booked, and one whose Opportunity is
   at Site Visit or later, until 30 days after the visit (Settings → Broker app → Lead rules; 0 = off).
   `LEAD_LOCK_DAYS` (0 = off) can refuse a customer for that many days after their newest lead instead (409).
3. Approving creates the lead in Salesforce. If Salesforce refuses it as a duplicate we didn't know of (409), the request
   is flagged and waits for that confirmation. An accepted duplicate is sent with `"allowDuplicate": true`
   (`SALESFORCE_LEAD_ALLOW_DUPLICATE_KEY`), or the `Sforce-Duplicate-Rule-Header` with the standard REST API.
   **Salesforce's leads endpoint has to honour `allowDuplicate`**; until it does, the lead stays waiting with that reason.
4. When approving, the reviewer can suggest another site visit date. Salesforce is given that date if the form's site visit
   date has an endpoint key; our copy keeps the broker's date with it, and the broker is told.
5. Rejecting needs a reason, which the broker sees. The lead never reaches Salesforce.

## Brokerage

A broker earns brokerage on each booking: the project's **brokerage %** of the booking amount. It's paid in two parts. Once
booked, they can withdraw the first (the project's **withdrawable %**, default 90%); once that has been paid in full, the
rest opens by itself (`brokerage.open_rest`; API status `on_hold` until then, `released` after). Brokers request withdrawals
in the app and an admin or HOD approves or rejects each one; the transfer itself is made outside it.

- **Terms per project** (portal → Projects → Brokerage): admins set the brokerage %; admins and the project's sales
  managers set the withdrawable %. Stored in `project_brokerage` (basis points).
- **Locked at booking**: a booking (`bookings` table, one per lead) keeps the terms in force when it was booked. A
  booking made before its project had a brokerage % takes the first one set.
- **Booking amount**: `unitPriceInclParking` (`Unit_Price_Incl_Parking__c`, rounded to whole rupees) from the lead-updated webhook or from
  `GET /v1/broker-app/opportunities`. It is the unit's price including parking (the earlier `bookingAmount` is ignored), sent once and never changed by Salesforce: we store the first amount received and ignore any later value, so a booking's brokerage never moves.
- **Booked** = Opportunity stage Booked or Closed Won. **Booking Cancelled** stage: nothing more is withdrawable (shown
  as cancelled); any amount already paid is recovered outside the app. Leads booked before this existed get their
  booking the next time the broker's leads refresh.
- **Withdrawals** (portal → Withdrawals, admins and the project's HODs): a broker asks to be paid the brokerage on **one
  booking** at a time (never pooled across bookings), up to what that booking has left: its withdrawable amount minus its
  requests not cancelled or rejected. Bills (up to 10 PDFs or photos) are optional. An admin or HOD **approves** the request
  (`acknowledged` in the API and database) or **rejects** it with a reason the broker sees (they can ask again), there or
  from the email's buttons (`/withdrawal-review`). Once the money is transferred outside the app they **close** it as paid
  with the transfer reference. The broker is notified each time and can cancel only before it's approved. Stored in
  `withdrawals` (paise; the first bill in the database, like registration documents, the rest in `withdrawal_bills`). The dashboard shows totals across bookings.
- Amounts are worked out in paise: brokerage = amount × % rounded to the paisa; withdrawable = brokerage × withdrawable
  % rounded; the second part = the rest.

## Lead form

The broker app's "Create Lead" form is defined by admins in the portal (**Settings → Lead form**): each field
has a label, the Salesforce Lead field it's sent to, a type (text, long text, mobile, email, date, number,
dropdown) and whether it's required or shown. Core fields (customer first and last name, mobile, email,
project, site visit date, address) can be renamed and re-pointed but not removed. The app reads the form from
`GET /lead-form`; `POST /enquiries` with `{ "fields": { key: value } }` is checked against it, mapped to the
Salesforce field names, and given the broker's Salesforce Account Id (`Channel_Partner__c`) from the login.

## Salesforce APIs used (7 Nov 2026 spec)

Salesforce has removed standard REST access for our integration user (`SALESFORCE_STANDARD_API=false`), so the
backend uses only the Salesforce team's endpoints, with one token from the client-credentials flow:

| Need | Call |
|------|------|
| Every Channel Partner (admin broker list, email login, approval status, profile details) | `GET /services/apexrest/v1/broker-accounts/list` (paged: `lastId=<nextId>` while `hasMore`; cached 1 minute) |
| Does a broker exist (login, registration checks, before creating) | `GET /services/apexrest/v1/broker-accounts?mobile=<10 digits>&recordTypeId=<Channel Partner>` → `{ success, accountId, accountName }` |
| Create an approved broker | `POST /services/apexrest/v1/broker-accounts` (keys from the account form; `accType` = Type) |
| Projects brokers may see, with attached files | `GET /services/apexrest/v1/broker-app/projects` |
| Download a project file | `GET /services/data/<version>/sobjects/ContentVersion/<versionId>/VersionData` (their spec) |
| Create a lead | `POST /services/apexrest/v1/broker-app/leads` (keys from the lead form's endpoint keys; `company` = `SALESFORCE_LEAD_COMPANY`) |

Leads: every lead carries the submitting broker's Salesforce Account Id (the `accountId` returned when their
account was created; it's also the Id their login session holds) under `SALESFORCE_LEAD_BROKER_KEY`
(`channelPartnerAccountId`), which Salesforce saves to `Channel_Partner_Broker_Account__c`. The endpoint can't
report status changes, and refuses (409) any lead whose mobile already exists on any lead, in any project, unless a
reviewer accepted the duplicate (`allowDuplicate`). So every
lead created through the app is also kept in our `leads` table (`app/lead_store.py`) with the submitting broker:
"my leads", lead details, the dashboards and the portal's lead list come from there, and statuses stay "New" until
Salesforce offers a way to read them. Failed POSTs are
never retried on their own; approving again first checks whether the lead was created after all. Fields the endpoint doesn't accept yet (site visit
date, address, configuration, remarks) have no endpoint key and are kept only in our copy.

What their API doesn't return comes from our database (`app/partner_store.py`): email → mobile for email login,
profile details, the admin broker list. The GET check doesn't return `approvalStatus` yet; every account the app
creates is Approved, so until Salesforce adds it an existing account counts as approved. Brokers who existed in
Salesforce before the app are known only by name and mobile until they first log in with their mobile; email login
works for them after that. Changing an existing Salesforce account's approval status isn't possible without the
standard API. Before creating an account (including Retry), the backend checks with the GET whether Salesforce
already has one for that mobile, because the POST doesn't check for duplicates and a timed-out POST may have worked.

Project files open through `GET /files/<versionId>?name=&exp=&sig=`: a link the project response signs, valid for
`FILE_LINK_MINUTES` (60), so the Salesforce token never reaches the app and no login is needed to open it in a browser.

## Account form

Admins manage the registration form in the portal (**Settings → Account form**, `GET/PUT /admin/settings/account-form`,
`POST …/reset`; stored in `app_settings`, audited). Each field has a label, the Account API name it's saved to
(`sfField`, checked against Salesforce's Account describe when saving in live mode), the JSON key Salesforce's
broker-accounts endpoint expects (`endpointKey`; `block.key` = inside a nested object; empty = not sent),
a type (text, long text, mobile, phone, email, number, dropdown, website, PAN, GSTIN, PIN code), a section (business
or contact), and whether it's required or shown. Name, CP mobile and CP email are core: they can be
renamed but keep their field and stay required, because login and duplicate checks use them. Type, Is_Broker__c,
Approval_Status__c, RecordTypeId, OwnerId and Profession__c are set by the backend and can't be form fields.

The same definition drives the app's registration screen, the account POST on approval, the fields read from
Salesforce for each partner (unknown names are skipped, so a typo can't break login), the broker's Profile tab
(`details` in `/me`), the portal's broker details and the registration email and review page. A new field must also be mapped
in Salesforce's endpoint (ask the Salesforce team for its JSON key) before it's added here. Defaults are in
`app/account_form.py` (the Salesforce team's spec of 7 Nov 2026).

## Registration and approval

A registration from the app is stored in our database (`registrations` table, Id `REG…`) as Pending Approval.
Nothing goes to Salesforce until an HOD or admin approves it. Approval POSTs the Channel Partner account to
`SALESFORCE_BROKER_ACCOUNTS_ENDPOINT` (`/services/apexrest/v1/broker-accounts`) with the account form's fields under
their endpoint keys (accountName, cpMobile (10 digits), cpEmail, reraNo, countryCode, phone, pan, gstin, cpAddress by
default; billing and shipping addresses aren't accepted by Salesforce, so they aren't collected), recordTypeId = the
Channel Partner record
type (`SALESFORCE_PARTNER_RECORD_TYPE_ID`, else looked up by name; a different record type in Salesforce's reply is
logged as an error), OwnerId (`SALESFORCE_PARTNER_OWNER_ID`, if set), and the fixed values
Type = `SALESFORCE_PARTNER_TYPE` (Channel Partner), Is_Broker__c = Yes, Approval_Status__c = Approved. The broker is then
notified and can log in. Profession__c is always Channel Partner (not asked; Salesforce's endpoint doesn't take it yet).

A rejected registration never reaches Salesforce; the broker sees the reason in the app and may register again.
If Salesforce refuses an approved account, the registration stays Approved with Salesforce's message, listed on
the portal's Approvals page under "Approved · not yet in Salesforce" with a **Retry Salesforce** button. Accounts
created in Salesforce as Pending Approval before this change are still approved or rejected in Salesforce.

## RERA application and documents

A broker gives their **RERA number**, or the **RERA application number** while RERA hasn't approved them yet (`app/rera.py`;
switch the field off in the account form to insist on the number). With only an application number they can be approved
and log in, but `GET /lead-form` and `POST /enquiries` answer 403 until an HOD or admin records the RERA number on the
portal's Approvals page (`GET /admin/rera-pending`, `POST /admin/brokers/{id}/rera`). Salesforce has no endpoint to update an
account, so the number must be entered there by hand.

For each number (RERA, RERA application, PAN, GSTIN) the broker can upload a PDF, JPG or PNG up to 5 MB, optional
(`app/broker_documents.py`). The app sends each file to `POST /auth/register/documents` (no login yet, rate limited) and names
the returned token in the registration. Files are kept in the database (`broker_documents`), never in the public media
folder; only reviewers open them, in the portal (`GET /admin/documents/{id}`) or from their approval email while the
registration is undecided (`GET /broker-review/document`). Files never submitted are deleted after a day.

## HODs and sales managers

Both run one or more projects, and a project can have several of each (`app/sales_managers.py`). Admins add them in
**Settings → Users** (name, email, role, projects, and optionally a portal password), and can edit all of it there
(`PUT /admin/settings/sales-managers/{id}` `{ name, email, role: "sales_manager" | "head", projectIds?, password? }`). A new
email, role or password signs them out; a new email also retires the approval links sent to the old address. The former email-only contacts of a project are converted to sales managers when the server
starts or `init-db` runs.

| For their projects | Sales manager | HOD | Admin (all projects) |
|---|---|---|---|
| Dashboard, leads, brokers with leads there | yes | yes | yes |
| Approve or reject leads | yes | yes | yes |
| Upload project content, look and links | yes | yes | yes |
| Broker registrations and RERA numbers (not tied to a project: every HOD gets all) | no (emailed) | yes | yes |
| Brokerage: see it, set the terms | no | yes | yes |
| Withdrawals: approve, reject, close as paid | no (emailed) | yes | yes |
| Who sees the project | no | yes | yes |
| Who runs the project | no | no | yes |
| Settings, people and roles | no | no | yes |

The backend enforces this: `Reviewer`, `Head` and `Admin` in `app/deps.py`. In the database (`admin_users.role`) an HOD is
`head` and a sales manager is **`hod`**, the value from when sales managers were called HODs. Everyone who had that role
before the two were split is a sales manager until an admin makes them an HOD.

- **Emails** (`app/reviews.py`, `app/lead_approvals.py`, `app/staff_emails.py`). "Everyone" = the admins and the project's
  HODs and sales managers. Those who can't decide get the same email without the buttons.

  | When | Sent to | Attached | Buttons for |
  |---|---|---|---|
  | A broker registers | admins, every HOD, every sales manager (no project yet) | the documents uploaded | admins, HODs |
  | A lead is submitted | everyone | nothing: the lead form has no file field | everyone |
  | A lead is booked (Booked or Closed Won), once per booking | everyone; the brokerage only to admins and HODs | nothing | nobody |
  | A broker claims brokerage | everyone | the bills, up to 15 MB in all | admins, HODs |

  Attachments stop at 15 MB per email, and a mail server that refuses them gets the email without them; the files can
  always be opened from the links and the portal.
- **Project content** (`app/project_content.py`, `/admin/projects/{id}/content`): schemes (text and/or a file, optional last
  day), photos, documents (PDF, Office, images) and videos (MP4/MOV up to 50 MB, or a YouTube link). Brokers see them in the
  app's project page. Files go to `MEDIA_DIR` under unguessable public names, as brokers share them with customers. nginx
  needs `client_max_body_size 60m`.

Admins set or reset their password (`PUT /admin/settings/sales-managers/{id}/password`), and any portal user
changes their own (`POST /admin/auth/password`, current password required, 8+ characters); both sign the user out elsewhere.

When a broker registers, every HOD and every active admin is emailed the details with **Approve** and **Deny**
buttons (sales managers get a copy without them). Either can decide, there or in the portal, and the first decision counts: approving creates the account in
Salesforce, and after a rejection nothing reaches Salesforce. New leads work the same way, for the project's HODs and sales managers. A button opens
`GET /broker-review/review` (shows the registration only; mail scanners that open links decide nothing); the reviewer confirms
on that page (`POST /broker-review/review`, a reason is required to deny). Every decision is audited and retires the open links
for that registration. Links are single-use, stored only as hashes, and expire after `REVIEW_LINK_DAYS` (7). Links use
`PUBLIC_BASE_URL`, which must be this backend's public address.

## Production checklist

- `ENVIRONMENT=production` refuses to start without a strong `SECRET_KEY`, `SALESFORCE_MODE=live` and a
  webhook secret. `/docs` is off in production.
- **Email:** an admin sets the sending account in the portal (**Settings → Email**: email + app password, with
  Gmail / Microsoft 365 presets and a test button, which can also send samples of the notification emails: `app/sample_emails.py`). The app password is stored encrypted with a key derived
  from `SECRET_KEY` (changing that key means entering it again). Without a saved account the `SMTP_*` values in
  `.env` are used; in production with neither, login codes are refused rather than logged. Use a mailbox on the
  company domain and make sure SPF/DKIM cover it, or codes land in spam.
- **Push:** run `npx eas-cli init` in the mobile app so devices get Expo push tokens.
- **Media:** `MEDIA_DIR` must be on a persistent disk or mounted volume (and shared if you run several
  servers), or uploaded project images are lost on redeploy. Include it in backups.
- Run behind HTTPS (Nginx/IIS/a load balancer), e.g. `uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 4`.
  The rate limits in `app/ratelimit.py` are per process: with several workers, add the same limits at the proxy.
- `CORS_ORIGINS` = the admin portal's production origin only.
- Create tables with `python -m app.cli init-db` and set `AUTO_CREATE_TABLES=false`. Add Alembic before the
  first schema change after go-live.
