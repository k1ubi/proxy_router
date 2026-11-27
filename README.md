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
root@node:~/proxy_router# python3 router.py --list
ID: 1, Type: Neo-ReGeorg, Country: Local

root@node:~/proxy_router# python3 router.py --proxy-id 1 --port 8080
Executing: python3 Neo-reGeorg/neoreg.py -k examplepsw -u http://127.0.0.1/tunnel.php -p 8080

root@node:~/proxy_router# python3 router.py --proxy-id 1 --port 8080 --proxychain
[SUCCESS] Added proxy to /etc/proxychains4.conf: socks5 127.0.0.1 8080 #router_tunnel

root@node:~/proxy_router# python3 router.py --killall
[INFO] Terminated 1 Neo-reGeorg process(es).

root@node:~/proxy_router# python3 router.py --clean
[SUCCESS] Removed all #router_tunnel entries from proxychains config.
```

**`// manifest`**

```json
{
    "id": "1",
    "country": "Local",
    "url": "http://127.0.0.1/tunnel.php",
    "psw": "examplepsw",
    "type": "Neo-ReGeorg"
}
```

> built for authorized penetration tests, CTFs, and red-team engagements you have explicit permission to run.

---

`.: . . : <[ end of transmission ]> : . :.`
