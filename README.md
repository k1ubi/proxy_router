```
0xkyubi@lab:~/proxy_router $ whoami
──────────────────────────────────────────────────────────────────
CLI that collapses Neo-reGeorg tunnels into one manifest.
list, route, kill — no more hunting through terminal history.
```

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
root@node:~/proxy_router# python3 router.py up 1 --proxychain
[SUCCESS] Added proxy to /etc/proxychains4.conf: socks5 127.0.0.1 8080 #router_tunnel

root@node:~/proxy_router# python3 router.py status
ID         BACKEND        PORT   PID      UP       STATE
1          Neo-ReGeorg    8080   4120     2m13s    ready

root@node:~/proxy_router# python3 router.py down 1     # stop one tunnel (by id or port)
[INFO] Stopped 1 tunnel(s) matching '1'.

root@node:~/proxy_router# python3 router.py down all    # stop only tunnels this tool started
[INFO] Stopped 1 tunnel(s).
```

The original flags (`--list`, `--proxy-id`, `--port`, `--killall`, `--proxychain`,
`--clean`) still work as aliases.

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

> built for authorized penetration tests, CTFs, and red-team engagements you have explicit permission to run.

---

`.: . . : <[ end of transmission ]> : . :.`
