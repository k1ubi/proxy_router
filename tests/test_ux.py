"""Tests for group spin-up, --dry-run, and JSON output."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from proxyrouter import runner
from proxyrouter.cli import main
from proxyrouter.manifest import Tunnel
from proxyrouter.state import Store

MANIFEST = json.dumps([
    {"id": "a", "type": "upstream", "tags": ["grp"],
     "options": {"host": "10.0.0.1", "port": 1080}},
    {"id": "b", "type": "upstream", "tags": ["grp"],
     "options": {"host": "10.0.0.2", "port": 1081}},
    {"id": "c", "type": "upstream", "tags": ["other"],
     "options": {"host": "10.0.0.3", "port": 1082}},
])


def _env(tmp_path, monkeypatch):
    manifest = tmp_path / "proxy.json"
    manifest.write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setenv("PROXY_ROUTER_MANIFEST", str(manifest))
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path / "home"))


def test_up_all_brings_up_everything(tmp_path, monkeypatch, capsys):
    _env(tmp_path, monkeypatch)
    rc = main(["up", "--all", "--no-check"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Brought up 3/3" in out
    store = Store(tmp_path / "home" / "state.json")
    assert {r.tunnel_id for r in store.records()} == {"a", "b", "c"}


def test_up_by_tag(tmp_path, monkeypatch, capsys):
    _env(tmp_path, monkeypatch)
    rc = main(["up", "--tag", "grp", "--no-check"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Brought up 2/2" in out
    store = Store(tmp_path / "home" / "state.json")
    assert {r.tunnel_id for r in store.records()} == {"a", "b"}


def test_up_unknown_tag_errors(tmp_path, monkeypatch, capsys):
    _env(tmp_path, monkeypatch)
    rc = main(["up", "--tag", "nope"])
    assert rc == 1
    assert "No tunnels tagged" in capsys.readouterr().out


def test_up_dry_run_launches_nothing(tmp_path, monkeypatch, capsys):
    _env(tmp_path, monkeypatch)
    rc = main(["up", "--all", "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "static" in out  # upstream preview mentions static
    store = Store(tmp_path / "home" / "state.json")
    assert store.records() == []  # nothing actually started


def test_up_requires_a_target(tmp_path, monkeypatch, capsys):
    _env(tmp_path, monkeypatch)
    rc = main(["up"])
    assert rc == 1
    assert "id, --tag, or --all" in capsys.readouterr().out


def test_status_json(tmp_path, monkeypatch, capsys):
    _env(tmp_path, monkeypatch)
    main(["up", "a", "--no-check"])
    capsys.readouterr()
    rc = main(["status", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    data = json.loads(out)
    assert data[0]["id"] == "a"
    assert data[0]["proxy_type"] == "socks5"
    assert data[0]["state"] == "static"


def test_list_json(tmp_path, monkeypatch, capsys):
    _env(tmp_path, monkeypatch)
    rc = main(["list", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    ids = {t["id"] for t in json.loads(out)}
    assert ids == {"a", "b", "c"}


def test_preview_for_ssh_keeps_password_off_the_command(tmp_path, monkeypatch):
    t = Tunnel(id="s", type="ssh", psw="secretpw",
               options={"host": "h", "user": "u"})
    # sshpass present: the password goes via the SSHPASS env (sshpass -e), so
    # it never appears on the command line the preview would show.
    monkeypatch.setattr("proxyrouter.backends.ssh.shutil.which",
                        lambda name: "/usr/bin/sshpass")
    preview = runner.preview(t)
    assert "secretpw" not in preview
    assert "sshpass" in preview and "-e" in preview
