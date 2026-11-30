"""Tests for Phase 4 (expiry, chaining, ssh ProxyJump, health watch)."""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from proxyrouter import backends, chainrun, expiry, health
from proxyrouter.manifest import Tunnel
from proxyrouter.state import Store, TunnelRecord

# ---------- expiry ----------

def test_expiry_none_never_expires():
    assert expiry.is_expired(None) is False


def test_expiry_past_and_future():
    assert expiry.is_expired("2000-01-01") is True
    assert expiry.is_expired("2999-01-01") is False


def test_expiry_day_itself_is_valid():
    today = date(2026, 6, 1)
    assert expiry.is_expired("2026-06-01", today=today) is False
    assert expiry.is_expired("2026-05-31", today=today) is True


def test_expiry_default_today_is_utc():
    from datetime import datetime, timezone
    # The default boundary must track the UTC calendar date, not the host's
    # local timezone, so scope is deterministic across machines.
    assert expiry._today_utc() == datetime.now(timezone.utc).date()


def test_expiry_bad_date():
    with pytest.raises(expiry.ExpiryError):
        expiry.is_expired("not-a-date")


def test_launch_refuses_expired(tmp_path, monkeypatch):
    from proxyrouter import runner
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    store = Store(tmp_path / "state.json")
    t = Tunnel(id="old", type="upstream",
               options={"host": "h", "port": 1}, expires="2000-01-01")
    with pytest.raises(runner.LaunchError, match="expired"):
        runner.launch(t, "auto", check=False, store=store)
    # --force overrides
    result = runner.launch(t, "auto", check=False, force=True, store=store)
    assert result.record.tunnel_id == "old"


# ---------- chaining ----------

def test_resolve_chain_in_order(tmp_path):
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("a", "ssh", 1080, os.getpid(), 0, "/l", "c"))
    store.add(TunnelRecord("b", "upstream", 1081, 0, 0, "", "",
                           host="10.0.0.5", proxy_type="socks5"))
    specs = chainrun.resolve_chain("a,b", store)
    assert specs == [("socks5", "127.0.0.1", 1080), ("socks5", "10.0.0.5", 1081)]


def test_resolve_chain_unknown_part_raises(tmp_path):
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("a", "ssh", 1080, os.getpid(), 0, "/l", "c"))
    with pytest.raises(chainrun.ChainError):
        chainrun.resolve_chain("a,nope", store)


def test_resolve_rejects_tun_tunnel(tmp_path):
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("lig", "ligolo-ng", 11601, os.getpid(), 0, "/l", "c",
                           host="0.0.0.0", proxy_type="tun"))
    with pytest.raises(chainrun.ChainError, match="proxychains can't use"):
        chainrun.resolve_specs("lig", store)


def test_chain_conf_name(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("a", "ssh", 1080, os.getpid(), 0, "/l", "c"))
    store.add(TunnelRecord("b", "ssh", 1081, os.getpid(), 0, "/l", "c"))
    conf, specs = chainrun.write_conf("a,b", store)
    assert conf.name == "proxychains-a-b.conf"
    assert len(specs) == 2


# ---------- ssh ProxyJump ----------

def test_ssh_proxyjump():
    t = Tunnel(id="s", type="ssh", options={"host": "deep", "jump": "edge@bastion"})
    cmd = backends.get("ssh").build_command(t, 8080, None)
    assert "-J" in cmd and "edge@bastion" in cmd


# ---------- health ----------

def _manifest(*tunnels) -> dict[str, Tunnel]:
    return {t.id: t for t in tunnels}


def test_plan_tick_restarts_dead_process_tunnel(tmp_path):
    store = Store(tmp_path / "state.json")
    # desired "web" has no record -> should restart
    tunnels = _manifest(Tunnel(id="web", type="Neo-ReGeorg", url="http://x", psw="k"))
    plan = health.plan_tick(["web"], tunnels, store)
    assert plan.restart == ["web"]


def test_plan_tick_leaves_static_upstream_alone(tmp_path):
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("corp", "upstream", 1080, 0, 0, "", "",
                           host="10.0.0.5", proxy_type="socks5"))
    tunnels = _manifest(Tunnel(id="corp", type="upstream",
                               options={"host": "10.0.0.5", "port": 1080}))
    plan = health.plan_tick(["corp"], tunnels, store)
    assert plan.healthy == ["corp"]
    assert plan.restart == []


def test_plan_tick_stops_expired(tmp_path):
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("old", "Neo-ReGeorg", 1080, os.getpid(), 0, "/l", "c"))
    tunnels = _manifest(Tunnel(id="old", type="Neo-ReGeorg", url="http://x",
                               psw="k", expires="2000-01-01"))
    plan = health.plan_tick(["old"], tunnels, store)
    assert plan.stop_expired == ["old"]
    assert plan.restart == []


def test_watch_restarts_once(tmp_path, monkeypatch):
    store = Store(tmp_path / "state.json")
    web = Tunnel(id="web", type="Neo-ReGeorg", url="http://x", psw="k")
    monkeypatch.setattr(health, "load_tunnels", lambda: [web])
    calls = []

    def fake_launch(tunnel, port, **kw):
        calls.append(tunnel.id)
        return None

    monkeypatch.setattr(health, "launch", fake_launch)
    monkeypatch.setattr(health.time, "sleep", lambda *_: None)
    health.watch(["web"], interval=0, store=store, iterations=1)
    assert calls == ["web"]


def test_watch_alerts_webhook_on_restart(tmp_path, monkeypatch):
    store = Store(tmp_path / "state.json")
    web = Tunnel(id="web", type="Neo-ReGeorg", url="http://x", psw="k")
    monkeypatch.setattr(health, "load_tunnels", lambda: [web])
    monkeypatch.setattr(health, "launch", lambda *a, **k: None)
    monkeypatch.setattr(health.time, "sleep", lambda *_: None)
    posted = []
    monkeypatch.setattr(health.notify, "post",
                        lambda url, text, **kw: posted.append((url, text)) or True)
    health.watch(["web"], interval=0, store=store, iterations=1,
                 alert_url="https://hooks.example/abc")
    assert posted and posted[0][0] == "https://hooks.example/abc"
    assert "restarted" in posted[0][1] and "web" in posted[0][1]


def test_watch_alerts_on_restart_failure(tmp_path, monkeypatch):
    from proxyrouter.runner import LaunchError
    store = Store(tmp_path / "state.json")
    web = Tunnel(id="web", type="Neo-ReGeorg", url="http://x", psw="k")
    monkeypatch.setattr(health, "load_tunnels", lambda: [web])

    def boom(*a, **k):
        raise LaunchError("backend exited")

    monkeypatch.setattr(health, "launch", boom)
    monkeypatch.setattr(health.time, "sleep", lambda *_: None)
    posted = []
    monkeypatch.setattr(health.notify, "post",
                        lambda url, text, **kw: posted.append(text) or True)
    health.watch(["web"], interval=0, store=store, iterations=1,
                 alert_url="https://hooks.example/abc")
    assert posted and "restart failed" in posted[0]


def test_watch_no_alert_without_url(tmp_path, monkeypatch):
    store = Store(tmp_path / "state.json")
    web = Tunnel(id="web", type="Neo-ReGeorg", url="http://x", psw="k")
    monkeypatch.setattr(health, "load_tunnels", lambda: [web])
    monkeypatch.setattr(health, "launch", lambda *a, **k: None)
    monkeypatch.setattr(health.time, "sleep", lambda *_: None)
    monkeypatch.delenv("PROXY_ROUTER_ALERT_URL", raising=False)
    posted = []
    monkeypatch.setattr(health.notify, "post",
                        lambda url, text, **kw: posted.append(url) or True)
    health.watch(["web"], interval=0, store=store, iterations=1)
    # With no webhook configured, any post() carries url=None (a no-op), so
    # nothing is actually delivered.
    assert all(url is None for url in posted)
