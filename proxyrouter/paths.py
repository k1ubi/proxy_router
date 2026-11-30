"""Filesystem locations, resolved independently of the current directory.

Phase 0: the old script read ``Proxies/proxy.json`` relative to the working
directory, so it only ran from inside the repo. Everything here is resolved
from the package location or from environment overrides instead.
"""

from __future__ import annotations

import os
from pathlib import Path

# Repo root = the directory that contains this package.
PKG_DIR = Path(__file__).resolve().parent
REPO_ROOT = PKG_DIR.parent


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


def manifest_path() -> Path:
    """Path to the proxy manifest.

    Override with ``PROXY_ROUTER_MANIFEST`` or the ``--manifest`` flag.
    """
    return _env_path("PROXY_ROUTER_MANIFEST", REPO_ROOT / "Proxies" / "proxy.json")


def state_dir() -> Path:
    """Per-user runtime directory (state file, logs, generated configs)."""
    base = _env_path("PROXY_ROUTER_HOME", Path.home() / ".proxy_router")
    base.mkdir(parents=True, exist_ok=True)
    return base


def state_file() -> Path:
    return state_dir() / "state.json"


def log_dir() -> Path:
    d = state_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def regeorg_path() -> Path:
    """Directory holding ``neoreg.py``.

    Override with ``PROXY_ROUTER_NEOREG``; defaults next to the repo.
    """
    return _env_path("PROXY_ROUTER_NEOREG", REPO_ROOT / "Neo-reGeorg")
