"""Tests for Phase 2 proxychains handling (session config + hardened system edit)."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from proxyrouter import chainrun, proxychains
from proxyrouter.state import Store, TunnelRecord

# ---------- per-session config ----------

def test_write_session_conf(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    path = proxychains.write_session_conf([("socks5", "127.0.0.1", 1080)], "1")
    text = path.read_text()
    assert "[ProxyList]" in text
    assert "socks5 127.0.0.1 1080" in text
    assert path.name == "proxychains-1.conf"


def test_write_session_conf_multi_hop_order(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    specs = [("socks5", "127.0.0.1", 1080), ("socks5", "127.0.0.1", 1081)]
    path = proxychains.write_session_conf(specs, "chain")
    lines = [ln for ln in path.read_text().splitlines() if ln.startswith("socks5")]
    assert lines == ["socks5 127.0.0.1 1080", "socks5 127.0.0.1 1081"]


def test_write_session_conf_empty_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    with pytest.raises(ValueError):
        proxychains.write_session_conf([], "x")


def test_session_conf_is_atomic(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    proxychains.write_session_conf([("socks5", "127.0.0.1", 1080)], "1")
    # no leftover temp file in the runtime dir
    assert not list(Path(tmp_path).glob("*.tmp"))


# ---------- hardened system edit ----------

def _seed_system_conf(tmp_path) -> str:
    cfg = tmp_path / "proxychains4.conf"
    cfg.write_text(
        "strict_chain\nproxy_dns\n\n[ProxyList]\nsocks4 127.0.0.1 9050\n",
        encoding="utf-8",
    )
    return str(cfg)


def test_system_add_inserts_under_proxylist(tmp_path):
    cfg = _seed_system_conf(tmp_path)
    proxychains.system_add(8080, cfg)
    lines = Path(cfg).read_text().splitlines()
    idx_header = lines.index("[ProxyList]")
    # new entry sits right after the header
    assert lines[idx_header + 1] == "socks5 127.0.0.1 8080 #router_tunnel"
    # a backup was made
    assert list(tmp_path.glob("proxychains4.conf.proxyrouter.*.bak"))


def test_system_add_is_idempotent(tmp_path):
    cfg = _seed_system_conf(tmp_path)
    proxychains.system_add(8080, cfg)
    proxychains.system_add(8080, cfg)
    text = Path(cfg).read_text()
    assert text.count("socks5 127.0.0.1 8080 #router_tunnel") == 1


def test_system_add_appends_proxylist_when_missing(tmp_path):
    cfg = tmp_path / "noheader.conf"
    cfg.write_text("strict_chain\n", encoding="utf-8")
    proxychains.system_add(8080, str(cfg))
    text = cfg.read_text()
    assert "[ProxyList]" in text
    assert "socks5 127.0.0.1 8080 #router_tunnel" in text


def test_system_clean_removes_only_marked(tmp_path):
    cfg = _seed_system_conf(tmp_path)
    proxychains.system_add(8080, cfg)
    proxychains.system_clean(cfg)
    text = Path(cfg).read_text()
    assert "#router_tunnel" not in text
    # the pre-existing tor entry is untouched
    assert "socks4 127.0.0.1 9050" in text


# ---------- chainrun spec resolution ----------

def test_resolve_ports_from_state(tmp_path):
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("a", "Neo-ReGeorg", 1080, os.getpid(),
                           time.time(), "/l", "c"))
    assert chainrun.resolve_specs("a", store) == [("socks5", "127.0.0.1", 1080)]
    assert chainrun.resolve_specs("1080", store) == [("socks5", "127.0.0.1", 1080)]


def test_resolve_ports_none_raises(tmp_path):
    store = Store(tmp_path / "state.json")
    with pytest.raises(chainrun.ChainError):
        chainrun.resolve_specs("missing", store)


def test_resolve_specs_single_hop_for_duplicate_records(tmp_path):
    """One selector == one hop: duplicate records for an id must not turn
    `pc <id>` into a silent multi-hop chain. Newest record wins."""
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("a", "ssh", 1080, os.getpid(),
                           time.time() - 10, "/l", "c"))
    store.add(TunnelRecord("a", "ssh", 2080, os.getpid(),
                           time.time(), "/l", "c"))
    specs = chainrun.resolve_specs("a", store)
    assert specs == [("socks5", "127.0.0.1", 2080)]


def test_run_through_requires_command(tmp_path):
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("a", "Neo-ReGeorg", 1080, os.getpid(),
                           time.time(), "/l", "c"))
    with pytest.raises(chainrun.ChainError, match="No command"):
        chainrun.run_through("a", [], store)


def test_run_through_builds_proxychains_argv(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("a", "Neo-ReGeorg", 1080, os.getpid(),
                           time.time(), "/l", "c"))
    monkeypatch.setattr(chainrun.shutil, "which",
                        lambda name: "/usr/bin/proxychains4" if "proxychains4" in name else None)
    captured = {}

    def fake_call(argv):
        captured["argv"] = argv
        return 0

    monkeypatch.setattr(chainrun.subprocess, "call", fake_call)
    rc = chainrun.run_through("a", ["curl", "https://x"], store)
    assert rc == 0
    argv = captured["argv"]
    assert argv[0] == "/usr/bin/proxychains4"
    assert argv[1] == "-f"
    assert argv[-2:] == ["curl", "https://x"]
    # the config it points at really exists and lists the tunnel
    conf = Path(argv[2])
    assert "socks5 127.0.0.1 1080" in conf.read_text()


def test_run_through_missing_binary(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("a", "Neo-ReGeorg", 1080, os.getpid(),
                           time.time(), "/l", "c"))
    monkeypatch.setattr(chainrun.shutil, "which", lambda name: None)
    with pytest.raises(chainrun.ChainError, match="not found"):
        chainrun.run_through("a", ["echo", "hi"], store)
