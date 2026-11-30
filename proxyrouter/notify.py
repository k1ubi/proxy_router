"""Best-effort alerts to a Slack-compatible incoming webhook.

Used by ``watch`` to tell the operator when a tunnel dies and is restarted (or
can't be), so an unattended ``watch`` isn't silent about trouble. Alerts are
best-effort: a webhook that is slow, down or misconfigured must never crash the
watch loop or block a restart, so every failure is swallowed (and noted).

The payload is ``{"text": "..."}``, which Slack, Mattermost and most
Slack-compatible receivers accept. Point it at the webhook with ``--alert-url``
on ``watch`` or the ``PROXY_ROUTER_ALERT_URL`` environment variable.
"""

from __future__ import annotations

import os

try:  # requests is a declared dependency, but stay import-safe
    import requests  # type: ignore
except Exception:  # pragma: no cover - requests missing
    requests = None

ENV_VAR = "PROXY_ROUTER_ALERT_URL"


def alert_url(explicit: str | None = None) -> str | None:
    """The configured webhook URL: the explicit one, else the environment."""
    return explicit or os.environ.get(ENV_VAR) or None


def post(url: str | None, text: str, *, timeout: float = 5.0) -> bool:
    """POST ``{"text": text}`` to ``url``. Returns True on a 2xx response.

    Never raises: a None url, a missing ``requests``, or any network/HTTP error
    returns False so the caller (the watch loop) carries on regardless.
    """
    if not url or requests is None:
        return False
    try:
        resp = requests.post(url, json={"text": text}, timeout=timeout)
        return 200 <= resp.status_code < 300
    except Exception:
        return False
