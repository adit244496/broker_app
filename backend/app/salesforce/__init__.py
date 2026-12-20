import threading

from app.config import Settings
from app.salesforce.base import SalesforceGateway

_lock = threading.Lock()
_current: tuple[Settings, SalesforceGateway] | None = None


def _build(settings: Settings) -> SalesforceGateway:
    if settings.salesforce_mode == "live":
        from app.account_form import sf_fields_to_read
        from app.salesforce.live import LiveSalesforce

        from app.lead_store import LocalLeads
        from app.partner_store import LocalPartners

        sf = LiveSalesforce(settings)
        sf.extra_partner_fields = sf_fields_to_read
        sf.local = LocalPartners()
        sf.local_leads = LocalLeads()
        return sf
    from app.salesforce.mock import MockSalesforce

    return MockSalesforce()


def get_salesforce() -> SalesforceGateway:
    """One gateway per set of credentials: a new one once an admin switches or changes them in the portal."""
    global _current
    from app.salesforce_settings import effective_settings

    settings = effective_settings()
    with _lock:
        if _current is None or _current[0] is not settings:
            _current = (settings, _build(settings))
        return _current[1]
