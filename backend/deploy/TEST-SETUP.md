# Test setup: a second copy of the app on the Salesforce sandbox

Production (`/api`, the portal at `/`) talks to the production Salesforce org. The test setup is a second copy on
the same server, with its own code folder, `.env`, database, media folder and port, connected to the Salesforce
sandbox:

| What | Production | Test |
|---|---|---|
| Admin portal | `https://neocp.ambujaneotia.com/` | `https://neocp.ambujaneotia.com/test/` (orange TEST strip) |
| API | `https://neocp.ambujaneotia.com/api` (port 8019) | `https://neocp.ambujaneotia.com/test-api` (port 8020) |
| Code | `~/broker_app/broker_app` | `~/broker_app/test-app` |
| Service | `broker-api` | `broker-api-test` |
| Database | `broker_app` | `broker_app_test` |
| Salesforce | production org | sandbox |
| Mobile app | Partner360 (`com.ambujaneotia.neocp`) | Partner360 Test (`com.ambujaneotia.neocp.test`), `eas build --profile test` |

The test database starts as a **copy** of the production database, so everything recorded while the app used the
sandbox (test brokers, leads, bookings, withdrawals, project setup) carries on there. Make the copy **before**
removing that data from production (Settings -> Salesforce -> Remove old data).

Run everything below on the server as `srvadmin`.

## 1. Copy the database

```bash
sudo -u postgres createdb -O broker_app broker_app_test
sudo -u postgres pg_dump broker_app | sudo -u postgres psql -q broker_app_test
sudo -u postgres psql broker_app_test -c "select count(*) as leads from leads"   # same count as production
```

## 2. Code and virtualenv

```bash
cd ~/broker_app
git clone ~/broker_app/broker_app test-app
cd test-app && git remote set-url origin "$(git -C ~/broker_app/broker_app remote get-url origin)"
cd backend
python3 -m venv venv && venv/bin/pip install -q -r requirements.txt
cp -a ~/broker_app/broker_app/backend/media ./media      # project photos and uploads
```

## 3. `.env`

Start from production's and change only what differs:

```bash
cp ~/broker_app/broker_app/backend/.env .env
nano .env
```

| Setting | Test value |
|---|---|
| `DATABASE_URL` | same, but ending in `/broker_app_test` |
| `PUBLIC_BASE_URL` | `https://neocp.ambujaneotia.com/test-api` |
| `ENVIRONMENT_LABEL` | `TEST`: this server logs in accounts that only the sandbox has |
| `EMAIL_SUBJECT_PREFIX` | `[TEST]`, so staff can tell its emails apart |

The Salesforce credentials don't need to be in `.env`: enter both sets in the portal (Settings -> Salesforce ->
Credentials) and choose which one each server uses: **Production** on the production portal, **Sandbox** on the
test portal (`/test/`), after step 6. The copied database already holds whatever was saved before the copy.

Keep `SECRET_KEY` the same as production: the SMTP and SMS passwords saved in the portal are encrypted with it, and
the copied database holds them. With another key they must be entered again in the test portal.

The test server sends real SMS and emails with those accounts. Brokers and staff in the copied data can get them.

## 4. Service

```bash
sudo cp deploy/broker-api-test.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now broker-api-test
curl http://127.0.0.1:8020/health          # {"status":"ok"}
```

## 5. Nginx

Add the "TEST setup" block from `deploy/nginx-broker-app.conf` (the `/test-api/` and `/test/` locations) to
`/etc/nginx/sites-available/broker-neocp`, inside the `server` block that has `listen 443 ssl` (certbot's), above
`location /`. Change nothing else, and no other site's file.

```bash
sudo nano /etc/nginx/sites-available/broker-neocp
sudo nginx -t && sudo systemctl reload nginx
curl https://neocp.ambujaneotia.com/test-api/health
```

## 6. Test portal

```bash
cd ~/broker_app/test-app/admin
npm ci
VITE_API_BASE_URL=https://neocp.ambujaneotia.com/test-api VITE_BASE_PATH=/test/ VITE_ENV_LABEL=TEST npm run build
sudo mkdir -p /var/www/broker-admin-test/test
sudo rsync -a --delete dist/ /var/www/broker-admin-test/test/
```

Open `https://neocp.ambujaneotia.com/test/`, log in with the same admin account, go to Settings -> Salesforce ->
Credentials, set **This server uses** to **Sandbox** (save the sandbox set first if it isn't there) and check the
connection says **Sandbox** and the old brokers and leads are there.

## Test accounts on production

Production (no `ENVIRONMENT_LABEL`) refuses to log in an account its Salesforce org doesn't have: "This is a test
account. It can only be used in the Partner360 Test app." Brokers who were already logged in stay logged in until the
old data is removed (Settings -> Salesforce -> Remove old data). Brokers see no difference between the two: what they
see follows the org the server is switched to.

## 7. Test mobile app (Android)

On your PC, in the project folder:

```bash
npx eas-cli@latest build --platform android --profile test
```

It installs as **Partner360 Test**, next to the real app. EAS asks to create a keystore for the new package the
first time. For an OTA update to the test app, set the same variables the profile sets:
`APP_VARIANT=test EXPO_PUBLIC_API_BASE_URL=https://neocp.ambujaneotia.com/test-api npx eas-cli@latest update --channel test`.

## 8. Sandbox webhooks

Ask the Salesforce team to point the **sandbox** webhooks at
`https://neocp.ambujaneotia.com/test-api/webhooks/salesforce/lead-updated` and `.../partner-updated`.

## Updating the test setup

```bash
cd ~/broker_app/test-app && git pull
cd backend && venv/bin/python -m app.cli init-db && sudo systemctl restart broker-api-test
# portal: repeat step 6
```
