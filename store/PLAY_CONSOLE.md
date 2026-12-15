# Play Console: store listing and App content answers

App: **AmbujaNeotia Partner360** (`com.ambujaneotia.neocp`)

## Graphics (this folder)

| Play Console field | File | Size |
|---|---|---|
| App icon | `play-icon-512.png` | 512 × 512 |
| Feature graphic | `feature-graphic-1024x500.png` | 1024 × 500 |
| Phone screenshots | take on a phone (see below) | 2 to 8 images |

To regenerate them from a new logo: `python store/make_graphics.py <logo.jpg> store assets`
(this also rewrites the app's own icons in `assets/`).

**Phone screenshots:** at least 2, PNG or JPEG, portrait, each side between 320 and 3840 px. Take 4 to 6 on a phone
with a test account: Dashboard, Leads list, Lead details, New lead form, Brokerage, Projects. Don't use screens
that show a real customer's name or number.

## Main store listing

- **App name:** AmbujaNeotia Partner360
- **Short description (80 max):**
  `Register leads, track bookings and brokerage for Ambuja Neotia channel partners`
- **Full description:** see the text agreed in chat (lead registration, tracking, projects, brokerage, secure login).
- **App category:** Business
- **Contact email:** the company's support email (shown publicly)
- **Website:** optional, for example https://www.ambujaneotia.com

## App content (Policy → App content)

### Privacy policy
`https://neocp.ambujaneotia.com/api/privacy`

Set `PRIVACY_EMAIL` and `PRIVACY_PHONE` in the server `.env` so the page shows a real contact.

### App access
Choose **All or some functionality is restricted** and add one set of instructions:

- **Name:** Reviewer login
- **Username:** the test partner's registered mobile number or email
- **Password:** that account's password
- **Other information:**
  `Log in screen → enter the mobile number → tap "Log in with password" → enter the password.
  The account is a test channel partner with sample leads.`

To prepare it:
1. Register a test partner with your own spare number. Approve it in the portal and link it in Salesforce if needed.
2. Log in on the phone with the OTP, then set a password under Profile.
3. Add one or two dummy leads so the screens aren't empty.

Keep this account active for as long as the app is on Play.

### Ads
**No, my app does not contain ads.**

### Content rating (IARC questionnaire)
- **Category:** All Other App Types (or Utility / Productivity / Communication)
- **Violence, sexuality, language, controlled substances, gambling:** No to all
- **Do users interact or exchange content with each other?** No (leads go only to Ambuja Neotia)
- **Does the app share the user's current location?** No
- **Digital purchases?** No
- **Expected result:** Everyone / PEGI 3 / IARC 3+

### Target audience and content
- **Target age groups:** **18 and over** only
- **Could the app unintentionally appeal to children?** No

### News app
No.

### COVID-19 contact tracing and status apps
No (my app is not a publicly available COVID-19 app).

### Data safety
**Overview**
- **Does your app collect or share any of the required user data types?** Yes
- **Is all of the user data encrypted in transit?** Yes
- **Do you provide a way for users to request that their data is deleted?** Yes. In the app (Profile → Delete account)
  and at `https://neocp.ambujaneotia.com/api/delete-account`

**Data types.** For every type below:
- Collected: Yes
- Shared: **No**. Salesforce, Azure, SMS/WhatsApp/email providers and Firebase act as service providers, which
  Google does not count as sharing.
- Processed ephemerally: No
- Required or optional: as marked

| Category → type | Required? | Purposes |
|---|---|---|
| Personal info → Name | Required | App functionality, Account management |
| Personal info → Email address | Required | App functionality, Account management |
| Personal info → User IDs | Required | Account management, Fraud prevention, security and compliance |
| Personal info → Address | Required | Account management |
| Personal info → Phone number | Required | App functionality, Account management, Fraud prevention, security and compliance |
| Personal info → Other info (RERA no., PAN, GSTIN) | Required | Account management, Fraud prevention, security and compliance |
| Financial info → Other financial info (brokerage, withdrawal amounts and bills) | Optional | App functionality |
| Photos and videos → Photos (document photos you upload) | Optional | App functionality, Account management |
| Files and docs (RERA/PAN/GST documents, invoices) | Optional | App functionality, Account management |
| App info and performance → none | | |
| Device or other IDs (push notification token) | Optional | App functionality |

Customers' names, phone numbers and emails that a broker enters in a lead are covered by the Personal info rows above.

**Not collected:** location, contacts, messages, call logs, web browsing, app activity/analytics, advertising ID,
health, audio, calendar.

### Account deletion
- **Can users create an account from within the app?** Yes
- **Delete account URL:** `https://neocp.ambujaneotia.com/api/delete-account`
- **Do you provide a way for users to delete some data without deleting the account?** No (or Yes, by email to the
  privacy contact, if you want to offer that)

### Government apps
No.

### Financial features
**My app doesn't provide any financial features.** Brokerage tracking and payout requests to Ambuja Neotia are not
banking, loans, payments or investment services. If Google asks again, describe them as "commission statements for
registered channel partners; payouts are made by bank transfer outside the app".

### Health apps
No health features.

## Before you publish
- **Store settings:**
  - App category: Business
  - Contact details: email (required), phone and website (optional)
- **Play account:** declare **Trader status** (the banner at the top of Play Console). For a company account, choose
  "Trader" and enter the company's details.
- **New personal developer accounts:** a closed test with at least 12 testers for 14 days is required before Production.
  Organisation accounts are exempt.
