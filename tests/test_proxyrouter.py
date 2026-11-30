"""Tests for the Phase 0/1 core (manifest, secrets, ports, state).

Run from the repo root:  python3 -m pytest -q
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from proxyrouter import ports, secrets
from proxyrouter.manifest import ManifestError, load_tunnels
from proxyrouter.state import Store, TunnelRecord

# ---------- manifest ----------

def _write_manifest(tmp_path: Path, data) -> Path:
    p = tmp_path / "proxy.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_manifest_loads_minimal_entry(tmp_path):
    p = _write_manifest(tmp_path, [{"id": "1", "url": "http://x", "psw": "k"}])
    tunnels = load_tunnels(p)
    assert len(tunnels) == 1
    assert tunnels[0].type == "Neo-ReGeorg"  # default
    assert tunnels[0].verify is True


def test_manifest_rejects_duplicate_ids(tmp_path):
    p = _write_manifest(tmp_path, [{"id": "1"}, {"id": "1"}])
    with pytest.raises(ManifestError, match="Duplicate"):
        load_tunnels(p)


def test_manifest_rejects_unknown_field(tmp_path):
    p = _write_manifest(tmp_path, [{"id": "1", "bogus": 1}])
    with pytest.raises(ManifestError, match="unknown field"):
        load_tunnels(p)


def test_manifest_requires_id(tmp_path):
    p = _write_manifest(tmp_path, [{"url": "http://x"}])
    with pytest.raises(ManifestError, match="missing required field 'id'"):
        load_tunnels(p)


def test_manifest_bad_json(tmp_path):
    p = tmp_path / "proxy.json"
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(ManifestError, match="not valid JSON"):
        load_tunnels(p)


# ---------- secrets ----------

def test_resolve_literal_secret():
    assert secrets.resolve_secret("plain") == "plain"


def test_resolve_env_secret(monkeypatch):
    monkeypatch.setenv("TUN_KEY", "s3cr3t")
    assert secrets.resolve_secret("env:TUN_KEY") == "s3cr3t"


def test_resolve_env_secret_missing(monkeypatch):
    monkeypatch.delenv("MISSING_KEY", raising=False)
    with pytest.raises(secrets.SecretError):
        secrets.resolve_secret("env:MISSING_KEY")


def test_mask_hides_secret():
    cmd = ["python3", "neoreg.py", "-k", "hunter2", "-u", "http://x"]
    masked = secrets.masked_command(cmd, "hunter2")
    assert "hunter2" not in masked
    assert "***" in masked


def test_mask_no_secret_is_noop():
    assert secrets.mask("nothing here", None) == "nothing here"


# ---------- ports ----------

def test_pick_free_and_is_free():
    port = ports.pick_free()
    assert port is not None
    assert ports.is_free(port)


def test_is_listening_false_on_closed_port():
    # Pick a free port, nothing is listening there.
    port = ports.pick_free()
    assert ports.is_listening(port) is False


def test_wait_until_listening_times_out_quickly():
    port = ports.pick_free()
    start = time.monotonic()
    assert ports.wait_until_listening(port, timeout=0.5) is False
    assert time.monotonic() - start < 2.0


# ---------- state ----------

def test_state_add_and_prune(tmp_path):
    store = Store(tmp_path / "state.json")
    # our own live PID
    alive = TunnelRecord("1", "Neo-ReGeorg", 8080, os.getpid(),
                         time.time(), "/tmp/x.log", "cmd")
    # a PID that is (almost certainly) dead
    dead = TunnelRecord("2", "Neo-ReGeorg", 8081, 999999,
                        time.time(), "/tmp/y.log", "cmd")
    store.add(alive)
    store.add(dead)
    survivors = store.prune_dead()
    ids = {r.tunnel_id for r in survivors}
    assert "1" in ids
    assert "2" not in ids


def test_state_find_by_id_and_port(tmp_path):
    store = Store(tmp_path / "state.json")
    rec = TunnelRecord("a", "Neo-ReGeorg", 9090, os.getpid(),
                       time.time(), "/tmp/a.log", "cmd")
    store.add(rec)
    assert len(store.find("a")) == 1
    assert len(store.find("9090")) == 1
    assert store.find("nope") == []


def test_state_remove(tmp_path):
    store = Store(tmp_path / "state.json")
    rec = TunnelRecord("a", "Neo-ReGeorg", 9091, os.getpid(),
                       time.time(), "/tmp/a.log", "cmd")
    store.add(rec)
    store.remove(rec)
    assert store.records() == []


def test_state_write_is_atomic_json(tmp_path):
    path = tmp_path / "state.json"
    store = Store(path)
    store.add(TunnelRecord("a", "Neo-ReGeorg", 1, os.getpid(),
                           time.time(), "/l", "c"))
    # file is valid JSON and no leftover temp file
    json.loads(path.read_text())
    assert not (tmp_path / "state.json.tmp").exists()


# ---------- launch dedup (regression) ----------

def test_launch_replaces_prior_record_for_same_id(tmp_path, monkeypatch):
    """A second `up <id>` (or a watch restart of a hung tunnel) must leave
    exactly one record for that id. Otherwise `pc <id>` silently routes
    through a duplicated 2-hop chain and the old process leaks."""
    from proxyrouter import backends, runner
    from proxyrouter.backends.base import Backend
    from proxyrouter.manifest import Tunnel

    class _SleepBackend(Backend):
        name = "sleeptest"

        def build_command(self, tunnel, port, key):
            return ["sleep", "30"]

    backends.register(_SleepBackend())
    try:
        ports_seq = iter([9100, 9101])
        monkeypatch.setattr(runner.ports, "pick_free", lambda: next(ports_seq))
        monkeypatch.setattr(runner.ports, "is_free", lambda p: True)
        monkeypatch.setattr(runner.ports, "wait_until_listening",
                            lambda *a, **k: True)

        store = Store(tmp_path / "state.json")
        t = Tunnel(id="dup", type="sleeptest")
        r1 = runner.launch(t, "auto", check=False, store=store).record
        r2 = runner.launch(t, "auto", check=False, store=store).record

        recs = store.records()
        assert len(recs) == 1
        assert recs[0].pid == r2.pid
        assert r1.pid != r2.pid
        assert not Store.is_alive(r1)  # the superseded process was stopped
        store.stop(recs[0])
    finally:
        backends._REGISTRY.pop("sleeptest", None)
