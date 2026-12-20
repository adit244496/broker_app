"""
Salesforce credentials entered in the portal (Settings -> Salesforce): one set for the production org and one for the
sandbox, and which of them this server uses. The secrets are stored encrypted (SECRET_KEY) and never sent back.

With no set in use, the SALESFORCE_* values in .env apply, as before. A set in use replaces .env's login URL, client
ID and secret, webhook secret, Channel Partner record type and account owner; every other SALESFORCE_* setting
(endpoints, fields) still comes from .env. The production server uses the production set and the test server
(TEST-SETUP.md) the sandbox one; both see both sets, since the test database started as a copy.

Every worker checks the saved row's time on each use, so a change applies to the next request without a restart.
"""

import json
import threading
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import SessionLocal, utcnow
from app.models import AdminUser, AppSetting
from app.security import decrypt_secret, encrypt_secret

KEY = "salesforce_credentials"
Env = Literal["production", "sandbox"]
ENVS: tuple[Env, ...] = ("production", "sandbox")
DEFAULT_LOGIN_URL = {"production": "https://login.salesforce.com", "sandbox": "https://test.salesforce.com"}
SECRETS = ("clientSecret", "webhookSecret")
PLAIN = ("loginUrl", "clientId", "partnerRecordTypeId", "partnerOwnerId")


def _load(db: Session) -> tuple[dict, AppSetting | None]:
    row = db.get(AppSetting, KEY)
    data = json.loads(row.value) if row else {}
    data.setdefault("active", None)
    data.setdefault("sets", {})
    return data, row


def _save(db: Session, data: dict, admin: AdminUser) -> None:
    row = db.get(AppSetting, KEY) or AppSetting(key=KEY)
    row.value = json.dumps(data)
    row.updated_by = admin.id
    row.updated_at = utcnow()  # also when only the JSON changed: workers watch this
    db.add(row)


def view(db: Session) -> dict:
    """What the portal shows: never the secrets themselves."""
    data, row = _load(db)
    sets = {}
    for env in ENVS:
        s = data["sets"].get(env)
        if not s:
            sets[env] = {"saved": False, "loginUrl": DEFAULT_LOGIN_URL[env]}
            continue
        sets[env] = {
            "saved": True,
            **{k: s.get(k) or "" for k in PLAIN},
            "hasClientSecret": bool(s.get("clientSecret")),
            "hasWebhookSecret": bool(s.get("webhookSecret")),
            # Saved with another SECRET_KEY: must be entered again.
            "secretsUnreadable": any(s.get(k) and decrypt_secret(s[k]) is None for k in SECRETS),
            "updatedAt": s.get("updatedAt"),
            "updatedBy": s.get("updatedBy"),
        }
    by = db.get(AdminUser, row.updated_by) if row and row.updated_by else None
    return {"active": data["active"], "sets": sets, "changedAt": row.updated_at.isoformat() if row else None, "changedBy": by.name if by else None}


def _clean_url(url: str) -> str:
    url = url.strip().rstrip("/")
    return url.split("/services/")[0]


def merged_set(db: Session, env: Env, values: dict) -> dict:
    """The set as it would be saved: blank secrets keep the saved ones. Plain values, secrets decrypted."""
    data, _ = _load(db)
    saved = data["sets"].get(env) or {}
    out = {k: (values.get(k) or "").strip() for k in PLAIN}
    out["loginUrl"] = _clean_url(out["loginUrl"] or DEFAULT_LOGIN_URL[env])
    for k in SECRETS:
        new = (values.get(k) or "").strip()
        out[k] = new or (decrypt_secret(saved[k]) if saved.get(k) else "") or ""
    return out


def save_set(db: Session, env: Env, values: dict, admin: AdminUser) -> None:
    plain = merged_set(db, env, values)
    data, _ = _load(db)
    data["sets"][env] = {
        **{k: plain[k] for k in PLAIN},
        **{k: encrypt_secret(plain[k]) if plain[k] else "" for k in SECRETS},
        "updatedAt": utcnow().isoformat(),
        "updatedBy": admin.name,
    }
    _save(db, data, admin)


def set_active(db: Session, env: Env | None, admin: AdminUser) -> None:
    data, _ = _load(db)
    data["active"] = env
    _save(db, data, admin)


def settings_for(base: Settings, plain: dict) -> Settings:
    """`base` with a credential set's values in place of .env's."""
    return base.model_copy(update={
        "salesforce_mode": "live",
        "salesforce_token_url": f"{plain['loginUrl']}/services/oauth2/token",
        "salesforce_client_id": plain["clientId"],
        "salesforce_client_secret": plain["clientSecret"],
        "salesforce_webhook_secret": plain["webhookSecret"] or base.salesforce_webhook_secret,
        "salesforce_partner_record_type_id": plain["partnerRecordTypeId"],
        "salesforce_partner_owner_id": plain["partnerOwnerId"],
    })


def _active_plain(db: Session) -> dict | None:
    data, _ = _load(db)
    env = data.get("active")
    s = data["sets"].get(env) if env else None
    if not s:
        return None
    plain = {k: s.get(k) or "" for k in PLAIN}
    for k in SECRETS:
        plain[k] = (decrypt_secret(s[k]) or "") if s.get(k) else ""
    return plain


# ---------- What the server uses now ----------

_lock = threading.Lock()
_cache: tuple[object, Settings] | None = None


def _version(db: Session) -> object:
    return db.scalar(select(AppSetting.updated_at).where(AppSetting.key == KEY))


def effective_settings() -> Settings:
    """get_settings(), with the portal's credential set in use applied. Cached until the saved row changes."""
    global _cache
    base = get_settings()
    try:
        with SessionLocal() as db:
            version = _version(db)
            with _lock:
                if _cache and _cache[0] == version:
                    return _cache[1]
            plain = _active_plain(db) if version is not None else None
    except Exception:  # noqa: BLE001 - no database (e.g. a script before init-db): .env only
        return base
    result = settings_for(base, plain) if plain and plain["clientId"] and plain["clientSecret"] else base
    with _lock:
        _cache = (version, result)
    return result


def has_active_set() -> bool:
    try:
        with SessionLocal() as db:
            plain = _active_plain(db)
    except Exception:  # noqa: BLE001
        return False
    return bool(plain and plain["clientId"] and plain["clientSecret"])


def reset_cache() -> None:
    global _cache
    with _lock:
        _cache = None
