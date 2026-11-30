"""Load and validate the proxy manifest.

Phase 0: the old loader crashed on any schema problem and gave no line-level
feedback. This validates each entry and returns typed errors, while staying
backward compatible with the original field names (id, country, url, psw, type).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import paths


class ManifestError(Exception):
    pass


@dataclass
class Tunnel:
    id: str
    type: str
    url: str | None = None
    psw: str | None = None
    country: str = "Unknown"
    # Phase 0 probe/connection options (all optional, backward compatible):
    verify: bool = True
    headers: dict[str, str] = field(default_factory=dict)
    user_agent: str | None = None
    cookies: dict[str, str] = field(default_factory=dict)
    upstream_proxy: str | None = None
    timeout: float = 10.0
    # Engagement metadata:
    tags: list[str] = field(default_factory=list)
    expires: str | None = None
    notes: str | None = None
    # Backend-specific settings (ssh/chisel/ligolo/upstream); see each backend.
    options: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any], index: int) -> "Tunnel":
        if not isinstance(raw, dict):
            raise ManifestError(f"Entry #{index} is not an object.")
        if "id" not in raw:
            raise ManifestError(f"Entry #{index} is missing required field 'id'.")
        tunnel_type = str(raw.get("type", "Neo-ReGeorg"))
        known = {
            "id", "type", "url", "psw", "country", "verify", "headers",
            "user_agent", "cookies", "upstream_proxy", "timeout", "tags",
            "expires", "notes", "options",
        }
        unknown = set(raw) - known
        if unknown:
            raise ManifestError(
                f"Entry '{raw['id']}' has unknown field(s): {', '.join(sorted(unknown))}."
            )
        options = raw.get("options", {})
        if not isinstance(options, dict):
            raise ManifestError(f"Entry '{raw['id']}' field 'options' must be an object.")
        return cls(
            id=str(raw["id"]),
            type=tunnel_type,
            url=raw.get("url"),
            psw=raw.get("psw"),
            country=str(raw.get("country", "Unknown")),
            verify=bool(raw.get("verify", True)),
            headers=dict(raw.get("headers", {})),
            user_agent=raw.get("user_agent"),
            cookies=dict(raw.get("cookies", {})),
            upstream_proxy=raw.get("upstream_proxy"),
            timeout=float(raw.get("timeout", 10.0)),
            tags=list(raw.get("tags", [])),
            expires=raw.get("expires"),
            notes=raw.get("notes"),
            options=dict(options),
        )


def load_tunnels(path: Path | None = None) -> list[Tunnel]:
    path = path or paths.manifest_path()
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        example = Path(path).with_name("proxy.example.json")
        hint = ""
        if example.exists():
            hint = f" Copy {example.name} to {Path(path).name} to get started."
        raise ManifestError(f"Manifest not found: {path}.{hint}") from exc
    except json.JSONDecodeError as exc:
        raise ManifestError(f"Manifest is not valid JSON ({path}): {exc}") from exc

    if not isinstance(raw, list):
        raise ManifestError("Manifest must be a JSON array of tunnel objects.")

    tunnels = [Tunnel.from_dict(entry, i) for i, entry in enumerate(raw)]

    seen: set[str] = set()
    for t in tunnels:
        if t.id in seen:
            raise ManifestError(f"Duplicate tunnel id: {t.id}")
        seen.add(t.id)
    return tunnels


def select_tunnel(selection_id: str, path: Path | None = None) -> Tunnel | None:
    for t in load_tunnels(path):
        if t.id == str(selection_id):
            return t
    return None
