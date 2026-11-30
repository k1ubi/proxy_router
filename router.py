#!/usr/bin/env python3
"""proxy_router entry point.

Subcommands:  list | up <id> | down <id|port|all> | status
Legacy flags: -l/--list, -id/--proxy-id, -p/--port, -kk/--killall,
              --proxychain, --clean   (kept for backward compatibility)

Examples:
    python3 router.py list
    python3 router.py up 1 --port 8080
    python3 router.py up 1              # auto-picks a free port
    python3 router.py status
    python3 router.py down 1
    python3 router.py down all
"""

from proxyrouter.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
