"""SSH dynamic port-forward backend (``ssh -D``).

Exposes a local SOCKS5 proxy over an SSH connection — no extra tooling on the
target, just an account you can SSH into. Manifest ``options``:

    host                 (required) SSH host
    user                 SSH user (default: current user)
    ssh_port             SSH port (default: 22)
    identity             path to a private key file
    strict_host_key      "yes" | "no" | "accept-new" (default: accept-new)
    extra                list of extra ssh arguments

If ``psw`` is set and ``sshpass`` is on PATH, it is used for password auth;
otherwise key or agent auth is expected. The key/password is masked in output.
"""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

from .base import Backend, BackendError

if TYPE_CHECKING:
    from ..manifest import Tunnel


class SSHBackend(Backend):
    name = "ssh"

    def build_command(self, tunnel: "Tunnel", port: int, key: str | None) -> list[str]:
        opts = tunnel.options
        host = opts.get("host")
        if not host:
            raise BackendError(f"ssh tunnel '{tunnel.id}' needs options.host")
        user = opts.get("user")
        target = f"{user}@{host}" if user else host
        strict = str(opts.get("strict_host_key", "accept-new"))

        cmd: list[str] = []
        if key:  # password auth via sshpass, if available
            sshpass = shutil.which("sshpass")
            if not sshpass:
                raise BackendError(
                    f"ssh tunnel '{tunnel.id}' has a password but sshpass is not "
                    "installed; use a key via options.identity instead."
                )
            # -e reads the password from the SSHPASS env var (see spawn_env),
            # so it never lands in argv and is not visible in `ps`.
            cmd += [sshpass, "-e"]

        cmd += [
            "ssh",
            "-D", f"127.0.0.1:{port}",
            "-N",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "ServerAliveInterval=30",
            "-o", f"StrictHostKeyChecking={strict}",
        ]
        if opts.get("ssh_port"):
            cmd += ["-p", str(opts["ssh_port"])]
        if opts.get("identity"):
            cmd += ["-i", str(opts["identity"])]
        if opts.get("jump"):  # ProxyJump: pivot the SSH connection itself
            cmd += ["-J", str(opts["jump"])]
        extra = opts.get("extra", [])
        if isinstance(extra, list):
            cmd += [str(x) for x in extra]
        cmd.append(target)
        return cmd

    def spawn_env(self, tunnel: "Tunnel", key: str | None) -> dict[str, str] | None:
        # Hand the password to sshpass via SSHPASS (used with -e), keeping it
        # out of argv so it can't be read from `ps`.
        return {"SSHPASS": key} if key else None
