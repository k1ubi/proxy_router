# Changelog

All notable changes to proxy_router are documented here. This project follows
[Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-11-30

First stable release. proxy_router grew from a single-file Neo-reGeorg launcher
into a small but complete pivot/tunnel manager for authorized engagements,
organised as the `proxyrouter/` package behind a `proxy-router` CLI.

### Backends
- **Neo-reGeorg** webshell tunnels (the original backend, now behind a plugin
  interface).
- **ssh** dynamic SOCKS (`ssh -D`), with `ProxyJump` bastion support via
  `options.jump`. Passwords are passed to `sshpass` through the `SSHPASS`
  environment variable (`sshpass -e`), never on the command line.
- **chisel** client (`chisel client … :socks`).
- **upstream** — a static SOCKS/HTTP proxy recorded with no local process.
- **ligolo-ng** — supervises the ligolo proxy; modelled as a TUN endpoint that
  proxychains/rotation correctly skip, with `ip route add` hints.
- **frp** — supervises an `frpc` SOCKS visitor over a relay you control.
- **wireguard** — brings an interface up/down via `wg-quick` (one-shot
  activator; TUN endpoint).

### Features
- Persistent tunnel **state** (PID/port/backend/host), so `status`, per-tunnel
  `down`, and health all work across invocations.
- **proxychains** integration: a safe per-session config by default (`pc`,
  `conf`), with opt-in hardened edits to the system config (`--system-conf`),
  and **multi-hop chaining** (`pc a,b -- …`).
- **rotate** — a from-scratch asyncio SOCKS5 front-end that spreads each
  connection across a group of tunnels (round-robin/random) with failover and
  remote DNS.
- **watch** — keeps tunnels alive with per-tunnel backoff, and can alert a
  Slack-compatible webhook on restart/failure/expiry (`--alert-url` or
  `PROXY_ROUTER_ALERT_URL`).
- Engagement **expiry** (manifest `expires`, evaluated in UTC; `--force` to
  override), an append-only **audit log** with `report` (Markdown/CSV),
  `teardown` and `doctor`.
- **Workflow**: group spin-up (`up --tag`/`up --all`), `up --dry-run` previews,
  and `list`/`status --json`.
- **Secret hygiene**: `env:NAME` manifest references, masked command output,
  and secrets kept out of process argv.
- Paths resolve independently of the working directory, overridable via
  `PROXY_ROUTER_MANIFEST`, `PROXY_ROUTER_HOME`, `PROXY_ROUTER_NEOREG`.

### Notes
- Licensed under the GNU General Public License v3.0 (see `LICENSE`).
- 115 tests; `ruff` clean; CI runs both on each push.
