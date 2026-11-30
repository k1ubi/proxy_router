"""Append-only audit log for engagement reporting and deconfliction.

Phase 5: every meaningful action (up, down, restart, probe, teardown) is logged
as one JSON line under the runtime directory, with a UTC timestamp and the
operator's username. ``report`` renders the log as a Markdown or CSV timeline for
the engagement write-up.
"""

from __future__ import annotations

import csv
import getpass
import io
import json
import time
from pathlib import Path

from . import paths

_FIELDS = ["ts", "event", "tunnel_id", "backend", "host", "port", "tags",
           "operator", "detail"]


def audit_path() -> Path:
    return paths.state_dir() / "audit.jsonl"


def log_event(event: str, *, tunnel_id: str = "", backend: str = "",
              host: str = "", port: int | str = "", tags: list[str] | None = None,
              detail: str = "") -> None:
    """Append one audit record. Best-effort: never raises into the caller."""
    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "event": event,
        "tunnel_id": tunnel_id,
        "backend": backend,
        "host": host,
        "port": port,
        "tags": tags or [],
        "operator": _operator(),
        "detail": detail,
    }
    try:
        with open(audit_path(), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError:
        pass


def _operator() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return "unknown"


def read_events() -> list[dict]:
    try:
        lines = audit_path().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    events = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def render(fmt: str = "md") -> str:
    events = read_events()
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for e in events:
            row = dict(e)
            row["tags"] = ";".join(e.get("tags", []))
            writer.writerow(row)
        return buf.getvalue()

    # Markdown timeline
    if not events:
        return "_No audit events recorded._\n"
    lines = ["| Time (UTC) | Event | Tunnel | Backend | Endpoint | Tags | Operator |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for e in events:
        endpoint = f"{e.get('host', '')}:{e.get('port', '')}".strip(":")
        tags = ", ".join(e.get("tags", []))
        cells = [e.get("ts", ""), e.get("event", ""), e.get("tunnel_id", ""),
                 e.get("backend", ""), endpoint, tags, e.get("operator", "")]
        lines.append("| " + " | ".join(_md_cell(c) for c in cells) + " |")
    return "\n".join(lines) + "\n"


def _md_cell(value: object) -> str:
    """Make a value safe inside a Markdown table cell: escape pipes and flatten
    newlines so one odd field (a host or tag with ``|``) can't break the table."""
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")
