"""Tests for the webhook alert helper."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from proxyrouter import notify


def test_alert_url_prefers_explicit_then_env(monkeypatch):
    monkeypatch.delenv(notify.ENV_VAR, raising=False)
    assert notify.alert_url(None) is None
    assert notify.alert_url("https://x/explicit") == "https://x/explicit"
    monkeypatch.setenv(notify.ENV_VAR, "https://x/env")
    assert notify.alert_url(None) == "https://x/env"
    assert notify.alert_url("https://x/explicit") == "https://x/explicit"


def test_post_none_url_is_noop():
    assert notify.post(None, "hi") is False


def test_post_sends_text_payload_and_reads_status(monkeypatch):
    sent = {}

    class _Resp:
        status_code = 200

    def fake_post(url, json=None, timeout=None):
        sent["url"], sent["json"], sent["timeout"] = url, json, timeout
        return _Resp()

    if notify.requests is None:  # pragma: no cover - requests should be present
        import types
        monkeypatch.setattr(notify, "requests", types.SimpleNamespace())
    monkeypatch.setattr(notify.requests, "post", fake_post, raising=False)

    assert notify.post("https://hook/abc", "hello") is True
    assert sent["url"] == "https://hook/abc"
    assert sent["json"] == {"text": "hello"}


def test_post_swallows_errors(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("network down")

    if notify.requests is None:  # pragma: no cover
        import types
        monkeypatch.setattr(notify, "requests", types.SimpleNamespace())
    monkeypatch.setattr(notify.requests, "post", boom, raising=False)
    assert notify.post("https://hook/abc", "hello") is False


def test_post_non_2xx_is_false(monkeypatch):
    class _Resp:
        status_code = 500

    monkeypatch.setattr(notify.requests, "post",
                        lambda *a, **k: _Resp(), raising=False)
    assert notify.post("https://hook/abc", "hello") is False
