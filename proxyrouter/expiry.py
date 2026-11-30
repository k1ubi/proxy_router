"""Engagement expiry.

Phase 4: a tunnel's manifest ``expires`` date (``YYYY-MM-DD``) is the last day
it may be used, so scope is respected. ``up`` refuses an expired tunnel and
``watch`` auto-stops one that passes its date while running. ``--force`` on
``up`` overrides, for the case where the date is wrong rather than the scope.
"""

from __future__ import annotations

from datetime import date, datetime, timezone


class ExpiryError(Exception):
    pass


def _today_utc() -> date:
    """Today's date in UTC.

    Engagement scope must not depend on the operator machine's local timezone
    (which can differ from the client's, and shifts the cut-off by hours), so
    the expiry boundary is evaluated against the UTC calendar date.
    """
    return datetime.now(timezone.utc).date()


def parse(expires: str | None) -> date | None:
    if not expires:
        return None
    try:
        return datetime.strptime(expires.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise ExpiryError(
            f"Invalid expires date '{expires}' (expected YYYY-MM-DD)."
        ) from exc


def is_expired(expires: str | None, today: date | None = None) -> bool:
    """True if ``expires`` is before today (the expiry day itself is still OK)."""
    parsed = parse(expires)
    if parsed is None:
        return False
    return parsed < (today or _today_utc())
