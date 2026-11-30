"""Tests for Phase 3 backends (ssh, chisel, upstream, ligolo, registry)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from proxyrouter import backends, runner
from proxyrouter.backends.base import BackendError
from proxyrouter.manifest import Tunnel
from proxyrouter.state import Store

# ---------- registry ----------

def test_registry_knows_all_backends():
    names = set(backends.available())
    assert {"neo-regeorg", "ssh", "chisel", "upstream", "ligolo-ng", "frp",
            "wireguard"} <= names


def test_get_is_case_insensitive():
    assert backends.get("SSH").name == "ssh"
    assert backends.get("Neo-ReGeorg").name == "Neo-ReGeorg"


def test_get_unknown_raises():
    with pytest.raises(BackendError, match="Unknown tunnel type"):
        backends.get("nonsense-backend")


# ---------- ssh ----------

def _ssh_tunnel(**opts) -> Tunnel:
    return Tunnel(id="s", type="ssh", options=opts)


def test_ssh_build_command_basic():
    cmd = backends.get("ssh").build_command(
        _ssh_tunnel(host="h", user="u", ssh_port=2222, identity="/k/id"), 8080, None)
    assert cmd[0] == "ssh"
    assert "-D" in cmd and "127.0.0.1:8080" in cmd
    assert "-N" in cmd
    assert cmd[-1] == "u@h"
    assert "-p" in cmd and "2222" in cmd
    assert "-i" in cmd and "/k/id" in cmd


def test_ssh_requires_host():
    with pytest.raises(BackendError, match="needs options"):
        backends.get("ssh").build_command(_ssh_tunnel(), 8080, None)


def test_ssh_password_without_sshpass(monkeypatch):
    monkeypatch.setattr("proxyrouter.backends.ssh.shutil.which", lambda name: None)
    with pytest.raises(BackendError, match="sshpass"):
        backends.get("ssh").build_command(_ssh_tunnel(host="h"), 8080, "pw")


def test_ssh_password_with_sshpass(monkeypatch):
    monkeypatch.setattr("proxyrouter.backends.ssh.shutil.which",
                        lambda name: "/usr/bin/sshpass")
    t = _ssh_tunnel(host="h")
    cmd = backends.get("ssh").build_command(t, 8080, "pw")
    # password goes via SSHPASS env (-e), never into argv (no `ps` exposure)
    assert cmd[:2] == ["/usr/bin/sshpass", "-e"]
    assert "pw" not in cmd
    assert "-p" not in cmd
    assert "ssh" in cmd
    assert backends.get("ssh").spawn_env(t, "pw") == {"SSHPASS": "pw"}
    assert backends.get("ssh").spawn_env(t, None) is None


# ---------- chisel ----------

def test_chisel_build_command():
    t = Tunnel(id="c", type="chisel", options={"server": "https://h:8080",
                                               "fingerprint": "abc"})
    cmd = backends.get("chisel").build_command(t, 9090, "user:pass")
    assert cmd[:2] == ["chisel", "client"]
    assert "--auth" in cmd and "user:pass" in cmd
    assert "--fingerprint" in cmd and "abc" in cmd
    assert cmd[-1] == "127.0.0.1:9090:socks"
    assert "https://h:8080" in cmd


def test_chisel_requires_server():
    with pytest.raises(BackendError, match="needs options"):
        backends.get("chisel").build_command(Tunnel(id="c", type="chisel"), 9090, None)


# ---------- upstream ----------

def test_upstream_proxy_spec():
    t = Tunnel(id="u", type="upstream",
               options={"host": "10.0.0.5", "port": 1080, "proxy_type": "socks5"})
    spec = backends.get("upstream").proxy_spec(t, 0)
    assert spec == ("socks5", "10.0.0.5", 1080)


def test_upstream_requires_host_port():
    t = Tunnel(id="u", type="upstream", options={"host": "10.0.0.5"})
    with pytest.raises(BackendError, match="host and options"):
        backends.get("upstream").proxy_spec(t, 0)


def test_upstream_rejects_bad_type():
    t = Tunnel(id="u", type="upstream",
               options={"host": "h", "port": 1, "proxy_type": "wireguard"})
    with pytest.raises(BackendError, match="proxy_type"):
        backends.get("upstream").proxy_spec(t, 0)


def test_upstream_launch_records_without_process(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    store = Store(tmp_path / "state.json")
    t = Tunnel(id="u", type="upstream",
               options={"host": "10.0.0.5", "port": 1080, "proxy_type": "http"})
    result = runner.launch(t, "auto", check=False, store=store)
    r = result.record
    assert r.pid == 0
    assert (r.proxy_type, r.host, r.port) == ("http", "10.0.0.5", 1080)
    # a pid-0 record survives pruning and can be removed by down
    assert store.prune_dead()
    store.stop(r)
    assert store.records() == []


def test_upstream_relaunch_does_not_duplicate_record(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    store = Store(tmp_path / "state.json")
    t = Tunnel(id="u", type="upstream",
               options={"host": "10.0.0.5", "port": 1080, "proxy_type": "socks5"})
    runner.launch(t, "auto", check=False, store=store)
    runner.launch(t, "auto", check=False, store=store)
    recs = store.records()
    assert len(recs) == 1  # re-up replaces, never stacks a duplicate


# ---------- ligolo ----------

def _ligolo(**opts) -> Tunnel:
    return Tunnel(id="l", type="ligolo-ng", options=opts)


def test_ligolo_build_command_defaults():
    cmd = backends.get("ligolo-ng").build_command(_ligolo(), 0, None)
    assert cmd[0] == "ligolo-proxy"
    assert "-laddr" in cmd and "0.0.0.0:11601" in cmd
    assert "-selfcert" in cmd


def test_ligolo_build_command_options():
    t = _ligolo(proxy_bin="/opt/ligolo", listen="0.0.0.0:9000",
                selfcert=False, agent_password="pw", extra=["-v"])
    cmd = backends.get("ligolo-ng").build_command(t, 0, None)
    assert cmd[0] == "/opt/ligolo"
    assert "9000" in " ".join(cmd)
    assert "-selfcert" not in cmd
    assert "-agentpassword" in cmd and "pw" in cmd
    assert "-v" in cmd


def test_ligolo_proxy_spec_is_tun():
    spec = backends.get("ligolo-ng").proxy_spec(_ligolo(listen="0.0.0.0:11601"), 0)
    assert spec == ("tun", "0.0.0.0", 11601)


def test_ligolo_does_not_allocate_local_port():
    b = backends.get("ligolo-ng")
    assert b.allocates_local_port is False
    assert b.exposes_local_socks is False


def test_ligolo_route_hints():
    t = _ligolo(tun="ligolo", routes=["10.10.0.0/24", "192.168.1.0/24"])
    hints = backends.get("ligolo-ng").route_hints(t)
    assert hints == [
        "sudo ip route add 10.10.0.0/24 dev ligolo",
        "sudo ip route add 192.168.1.0/24 dev ligolo",
    ]


# ---------- frp ----------

def _frp(**opts) -> Tunnel:
    return Tunnel(id="f", type="frp", options=opts)


def test_frp_build_command():
    t = _frp(config="/e/frpc.toml", bind_port=10800, frpc_bin="/opt/frpc",
             extra=["--log-level", "debug"])
    cmd = backends.get("frp").build_command(t, 0, None)
    assert cmd[:3] == ["/opt/frpc", "-c", "/e/frpc.toml"]
    assert cmd[-2:] == ["--log-level", "debug"]


def test_frp_build_command_default_bin():
    cmd = backends.get("frp").build_command(
        _frp(config="/e/frpc.toml", bind_port=10800), 0, None)
    assert cmd[0] == "frpc"


def test_frp_requires_config():
    with pytest.raises(BackendError, match="needs options"):
        backends.get("frp").build_command(_frp(bind_port=10800), 0, None)


def test_frp_requires_bind_port():
    with pytest.raises(BackendError, match="bind_port"):
        backends.get("frp").build_command(_frp(config="/e/frpc.toml"), 0, None)


def test_frp_bind_port_must_be_numeric():
    with pytest.raises(BackendError, match="port number"):
        backends.get("frp").build_command(
            _frp(config="/e/frpc.toml", bind_port="nope"), 0, None)


def test_frp_proxy_spec_is_local_socks():
    t = _frp(config="/e/frpc.toml", bind_port=10800, bind_addr="127.0.0.1")
    assert backends.get("frp").proxy_spec(t, 0) == ("socks5", "127.0.0.1", 10800)


def test_frp_does_not_allocate_local_port():
    b = backends.get("frp")
    assert b.allocates_local_port is False
    assert b.exposes_local_socks is True


# ---------- wireguard ----------

def _wg(**opts) -> Tunnel:
    return Tunnel(id="w", type="wireguard", options=opts)


def test_wireguard_setup_and_teardown_commands():
    b = backends.get("wireguard")
    t = _wg(config="/etc/wireguard/wg0.conf")
    assert b.setup_command(t, None) == ["wg-quick", "up", "/etc/wireguard/wg0.conf"]
    assert b.teardown_command(t) == ["wg-quick", "down", "/etc/wireguard/wg0.conf"]


def test_wireguard_custom_binary():
    b = backends.get("wireguard")
    t = _wg(config="wg0", wg_quick_bin="/opt/wg-quick")
    assert b.setup_command(t, None)[0] == "/opt/wg-quick"


def test_wireguard_requires_config():
    with pytest.raises(BackendError, match="needs options"):
        backends.get("wireguard").setup_command(_wg(), None)


def test_wireguard_proxy_spec_is_tun():
    b = backends.get("wireguard")
    # endpoint, when given, is the recorded host
    assert b.proxy_spec(_wg(config="wg0", endpoint="vpn.example.com"), 0) == \
        ("tun", "vpn.example.com", 0)
    # otherwise the interface name (derived from the config basename)
    assert b.proxy_spec(_wg(config="/etc/wireguard/corp.conf"), 0) == \
        ("tun", "corp", 0)


def test_wireguard_flags_and_route_hints():
    b = backends.get("wireguard")
    assert b.spawns_process is False
    assert b.exposes_local_socks is False
    assert b.allocates_local_port is False
    hints = b.route_hints(_wg(config="wg0", interface="wg0",
                              routes=["10.0.0.0/8"]))
    assert hints == ["sudo ip route add 10.0.0.0/8 dev wg0"]


def test_wireguard_launch_runs_setup_and_records_teardown(tmp_path, monkeypatch):
    """up runs wg-quick up (one-shot), records a tun endpoint + the teardown
    command; down runs wg-quick down. No real wg-quick: capture the calls."""
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    calls = []

    class _Done:
        returncode = 0
        stderr = b""

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        return _Done()

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setattr("proxyrouter.state.subprocess.run", fake_run)

    store = Store(tmp_path / "state.json")
    t = Tunnel(id="vpn", type="wireguard",
               options={"config": "/etc/wireguard/wg0.conf", "interface": "wg0"})
    result = runner.launch(t, "auto", check=False, store=store)
    assert calls[0] == ["wg-quick", "up", "/etc/wireguard/wg0.conf"]
    rec = result.record
    assert rec.pid == 0
    assert rec.proxy_type == "tun"
    assert rec.teardown_cmd == ["wg-quick", "down", "/etc/wireguard/wg0.conf"]

    # down runs the teardown command and drops the record
    store.stop(store.records()[0])
    assert ["wg-quick", "down", "/etc/wireguard/wg0.conf"] in calls
    assert store.records() == []
