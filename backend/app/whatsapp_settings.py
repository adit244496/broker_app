"""
The Gupshup WhatsApp account login codes can be sent from. Admins set it in the portal (API key, or user
ID and password, whichever kind of account it is; the secret is encrypted) and switch WhatsApp on for mobile login codes;
while it's off or incomplete, codes go by SMS as before.
"""

import json
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models import AppSetting
from app.security import decrypt_secret
from app.config import get_settings
from app.whatsapp import GatewayConfig, GupshupWhatsAppConfig

KEY = "gupshup_whatsapp"
CODE = "{code}"
# Meta's fixed wording for Authentication templates, as the Gupshup console shows it ({{1}} is the code).
DEFAULT_BODY = "*{code}* is your verification code. For your security, do not share this code."


def normalize_body(text: str) -> str:
    """Accepts the template as pasted from the console; keeps the inner spacing and the * signs exactly."""
    return text.strip().replace("{{1}}", CODE).replace("{#var#}", CODE)


@dataclass
class SavedWhatsApp:
    api_key_enc: str
    source: str
    app_name: str
    template_id: str
    code_in_button: bool
    # On = mobile login codes go by WhatsApp instead of SMS.
    enabled: bool
    # "api_key" | "password". The details of the other kind stay saved, so switching back needs no retyping.
    method: str = "api_key"
    userid: str = ""
    password_enc: str = ""
    body: str = DEFAULT_BODY
    footer: str = ""
    auto_opt_in: bool = False

    def to_config(self) -> GupshupWhatsAppConfig | GatewayConfig | None:
        if self.method == "password":
            password = self.password()
            if not password or not self.userid:
                return None
            return GatewayConfig(self.userid, password, self.body, self.footer, self.code_in_button, self.auto_opt_in, get_settings().gupshup_whatsapp_url)
        api_key = decrypt_secret(self.api_key_enc) if self.api_key_enc else None
        if not api_key:
            return None
        return GupshupWhatsAppConfig(api_key, self.source, self.app_name, self.template_id, self.code_in_button)

    def password(self) -> str | None:
        return decrypt_secret(self.password_enc) if self.password_enc else None


def load_saved(db: Session) -> tuple[SavedWhatsApp, AppSetting] | None:
    row = db.get(AppSetting, KEY)
    if not row:
        return None
    return SavedWhatsApp(**json.loads(row.value)), row


def save(db: Session, wa: SavedWhatsApp, admin_id: int) -> AppSetting:
    """Caller commits."""
    row = db.get(AppSetting, KEY) or AppSetting(key=KEY)
    row.value = json.dumps(wa.__dict__)
    row.updated_by = admin_id
    db.add(row)
    return row


def active_config(db: Session) -> GupshupWhatsAppConfig | GatewayConfig | None:
    """The WhatsApp account to send login codes with, or None to use SMS."""
    saved = load_saved(db)
    if not saved or not saved[0].enabled:
        return None
    return saved[0].to_config()
