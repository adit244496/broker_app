"""
Which brokers' data the portal shows: those of the Salesforce org this server is connected to (Settings -> Salesforce).

Brokers, their leads, lead requests, bookings and withdrawals are kept in our database for whichever org they were
made in. Switching the server between the sandbox and production then shows each org's own, without moving or
deleting anything: a record is shown when its broker is one of the connected org's Channel Partner accounts.
Projects need nothing: Salesforce lists them per org.

None = no filter: Salesforce can't list its accounts (or is down), and hiding everything would be worse.
"""

from typing import Any

from sqlalchemy import true


def partner_ids(sf: Any) -> set[str] | None:
    ids = getattr(sf, "partner_ids_in_salesforce", None)
    if ids is None:
        return None
    try:
        return ids()
    except Exception:  # noqa: BLE001 - shown unfiltered rather than not at all
        return None


def where(column: Any, ids: set[str] | None) -> Any:
    return true() if ids is None else column.in_(ids or {""})
