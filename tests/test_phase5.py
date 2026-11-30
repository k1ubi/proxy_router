"""Tests for Phase 5 (audit log, report, teardown, doctor)."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from proxyrouter import audit, ops
from proxyrouter.state import Store, TunnelRecord

# ---------- audit ----------

def test_audit_log_and_read(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    audit.log_event("up", tunnel_id="web", backend="Neo-ReGeorg",
                    host="127.0.0.1", port=8080, tags=["clientA"])
    audit.log_event("down", tunnel_id="web", backend="Neo-ReGeorg")
    events = audit.read_events()
    assert [e["event"] for e in events] == ["up", "down"]
    assert events[0]["tags"] == ["clientA"]
    assert events[0]["operator"]  # populated


def test_audit_render_markdown(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    audit.log_event("up", tunnel_id="web", backend="ssh", host="h", port=22)
    md = audit.render("md")
    assert md.startswith("| Time (UTC) |")
    assert "web" in md and "ssh" in md


def test_audit_render_markdown_escapes_pipes(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    # A host with a pipe must not break the table layout.
    audit.log_event("up", tunnel_id="web", backend="ssh", host="a|b", port=22)
    md = audit.render("md")
    assert "a\\|b" in md  # the literal pipe is escaped, not a column break
    rows = md.splitlines()
    header_cols = rows[0].split(" | ")
    data_rows = rows[2:]  # after header + separator
    # the escaped value stays in one cell, so column count matches the header
    assert data_rows and all(
        len(ln.split(" | ")) == len(header_cols) for ln in data_rows)


def test_audit_render_csv(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    audit.log_event("up", tunnel_id="web", backend="ssh", tags=["a", "b"])
    csv_text = audit.render("csv")
    assert "ts,event,tunnel_id" in csv_text
    assert "a;b" in csv_text  # tags joined


def test_audit_render_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    assert "No audit events" in audit.render("md")


def test_audit_survives_bad_line(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    audit.audit_path().write_text('{"event":"up"}\nnot-json\n', encoding="utf-8")
    assert len(audit.read_events()) == 1


# ---------- teardown ----------

def test_teardown_stops_and_removes_configs(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_HOME", str(tmp_path))
    store = Store(tmp_path / "state.json")
    store.add(TunnelRecord("a", "upstream", 1080, 0, time.time(), "", "",
                           host="10.0.0.5"))
    # a leftover generated config
    (tmp_path / "proxychains-a.conf").write_text("x", encoding="utf-8")
    result = ops.teardown(store)
    assert result.stopped == 1
    assert result.removed_configs
    assert store.records() == []
    assert not list(tmp_path.glob("proxychains-*.conf"))


# ---------- doctor ----------

def test_doctor_reports_each_backend_tool():
    rows = ops.doctor()
    tools = {r.tool for r in rows}
    assert {"ssh", "chisel", "proxychains4", "neoreg.py"} <= tools
    # python3 should be found
    assert any(r.tool == "python3" and r.path for r in rows)


def test_doctor_neoreg_path(tmp_path, monkeypatch):
    monkeypatch.setenv("PROXY_ROUTER_NEOREG", str(tmp_path))
    (tmp_path / "neoreg.py").write_text("#", encoding="utf-8")
    rows = ops.doctor()
    neoreg = next(r for r in rows if r.tool == "neoreg.py")
    assert neoreg.path and neoreg.path.endswith("neoreg.py")
