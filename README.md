```
0xkyubi@lab:~/proxy_router $ whoami
──────────────────────────────────────────────────────────────────
CLI that collapses pivot tunnels into one manifest.
up, route, chain, kill — no more hunting through terminal history.
```

**`// what it is`**

proxy_router manages the SOCKS/pivot tunnels you stand up during an authorized
engagement. Declare each tunnel once in a manifest, then `up` / `down` /
`status` them by name, route commands through them with `proxychains`, chain
several into a multi-hop path, rotate traffic across a group, and keep them
alive — all from one tool instead of a scrollback full of one-off `ssh -D` and
`chisel` invocations.

- **One manifest, many backends** — Neo-reGeorg, `ssh -D`, chisel, static
  upstream, ligolo-ng, frp and WireGuard, behind a single interface.
- **State that persists** — `status`, per-tunnel `down`, and health survive
  across invocations (no more hunting PIDs).
- **proxychains, done safely** — per-session configs by default; multi-hop
  chaining with `pc a,b -- <cmd>`.
- **Rotation** — one local SOCKS port that spreads connections across a group,
  with failover and remote DNS.
- **Unattended health** — `watch` restarts dead tunnels with backoff and can
  ping a webhook on trouble.
- **Engagement hygiene** — manifest expiry dates, an audit log for the
  write-up, masked secrets, and `env:NAME` references so keys stay out of the
  manifest.

> Built for authorized penetration tests, CTFs and red-team engagements you
> have explicit permission to run.

**`// install`**

```console
pip install .        # gives a `proxy-router` command (or run `python3 router.py`)
python3 router.py doctor   # check which backend tools you have
```

**`// commands`**

| command | does |
| --- | --- |
| `list [--json]` | show tunnels in the manifest |
| `up <id> [-p PORT] [--proxychain] [--force]` | start a single tunnel (auto port by default) |
| `up --tag T \| --all [--dry-run] [--no-check]` | bring up a whole group at once, or preview what would run |
| `down <id\|port\|all>` | stop tunnels this tool started |
| `status [--json]` | show running tunnels |
| `pc <id[,id2]> -- <cmd>` | run a command through a tunnel (or a chain) |
| `conf <id[,id2]>` | write a proxychains config |
| `watch <ids> [--interval N] [--alert-url URL]` | keep tunnels up, restart dead ones, optionally alert a webhook |
| `rotate <ids\|--tag T> [--strategy ...]` | one SOCKS port that rotates across a tunnel group |
| `report [--format md\|csv]` | print the engagement audit log |
| `teardown [--system-conf]` | stop everything and clean up |
| `doctor` | check backend tools are installed |

**`// topology`**

```
   [ operator ]
        │
        │  proxychains4  (socks5 :: 127.0.0.1:<PORT>)
        ▼
 ┌────────────────┐              reads               ┌───────────────────────┐
 │   router.py    │ ─────────────────────────────────▶│  Proxies/proxy.json   │
 │  (this repo)   │                                    │  id · country · url  │
 └───────┬────────┘                                    └───────────────────────┘
         │ spawns
         ▼
 ┌────────────────┐        encrypted tunnel        ┌──────────────────────────┐
 │  Neo-reGeorg   │ ═══════════════════════════════▶│   target webshell        │
 │  (neoreg.py)   │◀═══════════════════════════════ │   e.g. /tunnel.php       │
 └────────────────┘                                  └──────────────────────────┘
```

**`// usage`**

```console
root@node:~/proxy_router# python3 router.py list
ID: 1, Type: Neo-ReGeorg, Country: Local [example]

root@node:~/proxy_router# python3 router.py up 1 --port 8080
Executing: python3 Neo-reGeorg/neoreg.py -k *** -u http://127.0.0.1/tunnel.php -p 8080 --skip
[SUCCESS] Tunnel '1' up on 127.0.0.1:8080 (pid 4120, probe: HTTP 200)
          Logs: ~/.proxy_router/logs/1-8080.log

root@node:~/proxy_router# python3 router.py up 1            # auto-picks a free port

root@node:~/proxy_router# python3 router.py up --tag clientA   # bring up the whole group
root@node:~/proxy_router# python3 router.py up --all --dry-run # preview, launch nothing

root@node:~/proxy_router# python3 router.py status
ID         BACKEND        PORT   PID      UP       STATE
1          Neo-ReGeorg    8080   4120     2m13s    ready

root@node:~/proxy_router# python3 router.py pc 1 -- curl https://target.internal
[INFO] Routing through 127.0.0.1:8080 via ~/.proxy_router/proxychains-1.conf
...

root@node:~/proxy_router# python3 router.py conf 1     # just write the config, run it yourself
[SUCCESS] Wrote proxychains config for 127.0.0.1:8080: ~/.proxy_router/proxychains-1.conf
          proxychains4 -f ~/.proxy_router/proxychains-1.conf <command>

root@node:~/proxy_router# python3 router.py down 1     # stop one tunnel (by id or port)
[INFO] Stopped 1 tunnel(s) matching '1'.

root@node:~/proxy_router# python3 router.py down all    # stop only tunnels this tool started
[INFO] Stopped 1 tunnel(s).
```

**Proxychains.** The safe default is a per-session config file under
`~/.proxy_router/` — `pc <id> -- <cmd>` runs a command through a tunnel, and
`conf <id>` just writes the config. Editing `/etc/proxychains4.conf` in place is
opt-in behind `--system-conf` (or the `--clean` flag to remove entries); it now
makes a backup, writes atomically, and inserts under `[ProxyList]`.

**Multi-hop, expiry and health.**

```console
# chain operator traffic through several tunnels, in order (a -> b -> target)
root@node:~# python3 router.py pc a,b -- nmap -sT 10.10.0.0/24

# keep a set of tunnels alive, restarting any that die (backoff per tunnel)
root@node:~# python3 router.py watch web ssh1 --interval 30

# alert a Slack-compatible webhook when a tunnel dies/restarts or expires
root@node:~# python3 router.py watch web ssh1 --alert-url https://hooks.slack.com/services/XXX
root@node:~# PROXY_ROUTER_ALERT_URL=https://hooks.slack.com/services/XXX python3 router.py watch web

# a tunnel past its manifest `expires` date is refused (override with --force),
# and `watch` auto-stops one that expires while running
```

For SSH you can also pivot the connection itself with `options.jump` (ssh
`ProxyJump`), so the tunnel is established through a bastion.

**Rotation.** `rotate` exposes one local SOCKS5 port that spreads each incoming
connection across a group of running tunnels, so a scan or a burst of requests
exits through different pivots (vary the source, dodge per-source rate limits).

```console
# round-robin across every running tunnel tagged clientA, listen on :1090
root@node:~# python3 router.py rotate --tag clientA --listen 127.0.0.1:1090

# or name tunnels explicitly, picking a random exit per connection
root@node:~# python3 router.py rotate web,ssh1 --strategy random
root@node:~# proxychains4 -f <(echo "socks5 127.0.0.1 1090") nmap -sT 10.0.0.0/24
```

Rotation forwards through SOCKS5 upstreams (the local listeners this tool
starts) and fails over to the next tunnel if one is down. Target names are
resolved at the exit (remote DNS).

The original flags (`--list`, `--proxy-id`, `--port`, `--killall`, `--proxychain`,
`--clean`) still work as aliases. Note: `--proxychain` now writes a per-session
config instead of editing the system file; use `--system-conf` for the old
behaviour.

**`// backends`**

The `type` field picks a backend. Backend-specific settings go under `options`.

| type | what it runs | key `options` |
| --- | --- | --- |
| `Neo-ReGeorg` | `neoreg.py` webshell tunnel | url, psw |
| `ssh` | `ssh -D` dynamic SOCKS | host, user, ssh_port, identity |
| `chisel` | `chisel client ... :socks` | server, fingerprint; psw = `--auth` |
| `upstream` | a static SOCKS/HTTP proxy (no process) | host, port, proxy_type |
| `ligolo-ng` | supervises the ligolo **proxy** (agent listener) | listen, selfcert, agent_password, tun, routes |
| `frp` | supervises an `frpc` SOCKS visitor over a relay | config, bind_port, bind_addr |
| `wireguard` | brings a WireGuard interface up/down via `wg-quick` | config, interface, routes |

`ligolo-ng` routes through a TUN interface, not a SOCKS port, so `up` manages the
proxy process and readiness on the agent listener while `pc`/`conf`/`rotate`
skip it. Starting the per-agent tunnel and adding routes stays a manual step in
the ligolo session (it needs an attached session and usually root); `up` prints
the `ip route add` hints from `options.routes` to make that quick.

`frp` pivots through a relay you control: an `frpc` on the target exposes a
`socks5` plugin as an `stcp` proxy, and a visitor `frpc` on your box binds it to
a local port. This backend supervises the visitor and verifies that local SOCKS
port, so `pc`/`conf`/`rotate` drive it like any other SOCKS tunnel. frp's config
holds its own secrets (the `stcp` key) and is version-specific, so you supply the
visitor config via `options.config` and name its `options.bind_port`.

`wireguard` is a VPN, routing through a TUN interface and the host routing table
(via the peer's `AllowedIPs`), not a SOCKS port — so like `ligolo-ng` it is a
`tun` endpoint that `pc`/`conf`/`rotate` skip. There's no process to supervise:
`up` runs `wg-quick up <config>` and records the matching `wg-quick down` so
`down`/`teardown` deactivate the interface cleanly. `wg-quick` usually needs
root. `up --dry-run` prints the exact `wg-quick up` it would run.

**`// manifest`**

Copy `Proxies/proxy.example.json` to `Proxies/proxy.json` and keep the real file
out of git. Secrets can be read from the environment with `env:NAME`, so the key
never lives in the manifest:

```json
{
    "id": "1",
    "country": "Local",
    "url": "http://127.0.0.1/tunnel.php",
    "psw": "env:TUNNEL1_KEY",
    "type": "Neo-ReGeorg",
    "verify": true,
    "user_agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
    "tags": ["example"]
}
```

Paths are resolved independently of the working directory. Override with
`PROXY_ROUTER_MANIFEST`, `PROXY_ROUTER_HOME` and `PROXY_ROUTER_NEOREG`.

**`// license`** — GPLv3 (see [`LICENSE`](LICENSE)). See [`CHANGELOG.md`](CHANGELOG.md) for release history.

---

`.: . . : <[ end of transmission ]> : . :.`
