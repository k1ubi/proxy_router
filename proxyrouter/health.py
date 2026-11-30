"""Health checks and the restart loop.

Phase 4: ``watch`` keeps a chosen set of tunnels alive. On each tick it checks
every desired tunnel, restarts process-backed ones that have died (with an
exponential backoff per tunnel), and stops any whose engagement date has passed.

The per-tick decision is factored into ``plan_tick`` so it can be tested without
running the loop.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from . import backends, expiry, notify, ports
from .manifest import Tunnel, load_tunnels
from .runner import LaunchError, launch
from .state import Store


@dataclass
class Health:
    tunnel_id: str
    present: bool          # is there a live state record?
    ready: bool            # does its port answer / is it a static upstream?
    expired: bool


@dataclass
class TickPlan:
    restart: list[str] = field(default_factory=list)
    stop_expired: list[str] = field(default_factory=list)
    healthy: list[str] = field(default_factory=list)


def assess(desired: list[str], tunnels_by_id: dict[str, Tunnel],
           store: Store) -> list[Health]:
    records = {r.tunnel_id: r for r in store.prune_dead()}
    out: list[Health] = []
    for tid in desired:
        rec = records.get(tid)
        tunnel = tunnels_by_id.get(tid)
        exp = expiry.is_expired(tunnel.expires) if tunnel else False
        if rec is None:
            out.append(Health(tid, present=False, ready=False, expired=exp))
            continue
        if rec.pid <= 0:  # static upstream, always "ready"
            ready = True
        else:
            ready = ports.is_listening(rec.port)
        out.append(Health(tid, present=True, ready=ready, expired=exp))
    return out


def plan_tick(desired: list[str], tunnels_by_id: dict[str, Tunnel],
              store: Store) -> TickPlan:
    plan = TickPlan()
    for h in assess(desired, tunnels_by_id, store):
        if h.expired:
            if h.present:
                plan.stop_expired.append(h.tunnel_id)
            continue
        backend = backends.get(tunnels_by_id[h.tunnel_id].type) \
            if h.tunnel_id in tunnels_by_id else None
        # Static upstreams never need restarting; only process-backed ones do.
        process_backed = backend.spawns_process if backend else True
        if process_backed and (not h.present or not h.ready):
            plan.restart.append(h.tunnel_id)
        else:
            plan.healthy.append(h.tunnel_id)
    return plan


def watch(desired: list[str], *, interval: float = 30.0,
          max_backoff: float = 300.0, store: Store | None = None,
          iterations: int | None = None, alert_url: str | None = None) -> None:
    """Loop: restart dead desired tunnels, stop expired ones.

    ``iterations`` bounds the loop (used by tests); None runs until interrupted.
    If ``alert_url`` (or ``PROXY_ROUTER_ALERT_URL``) is set, a Slack-compatible
    webhook is notified when a tunnel is restarted, fails to restart, or is
    stopped for expiry — so an unattended watch isn't silent about trouble.
    """
    store = store or Store()
    url = notify.alert_url(alert_url)
    backoff: dict[str, float] = {}
    next_try: dict[str, float] = {}
    count = 0
    print(f"[INFO] Watching {', '.join(desired)} every {interval:g}s. Ctrl-C to stop.")
    if url:
        print("[INFO] Restart/expiry alerts will be sent to the configured webhook.")
    try:
        while iterations is None or count < iterations:
            count += 1
            tunnels_by_id = {t.id: t for t in load_tunnels()}
            plan = plan_tick(desired, tunnels_by_id, store)

            for tid in plan.stop_expired:
                for rec in store.find(tid):
                    store.stop(rec)
                print(f"[INFO] Stopped expired tunnel '{tid}'.")
                notify.post(url, f"proxy-router: tunnel '{tid}' stopped (expired).")

            now = time.monotonic()
            for tid in plan.restart:
                if now < next_try.get(tid, 0.0):
                    continue  # still in backoff
                tunnel = tunnels_by_id.get(tid)
                if tunnel is None:
                    continue
                try:
                    launch(tunnel, "auto", check=False, store=store)
                    print(f"[INFO] Restarted tunnel '{tid}'.")
                    notify.post(url, f"proxy-router: tunnel '{tid}' was down and "
                                     "has been restarted.")
                    backoff.pop(tid, None)
                    next_try.pop(tid, None)
                except LaunchError as exc:
                    delay = min(max(backoff.get(tid, interval) * 2, interval),
                                max_backoff)
                    backoff[tid] = delay
                    next_try[tid] = now + delay
                    print(f"[WARN] Restart of '{tid}' failed ({exc}); "
                          f"retry in {delay:g}s.")
                    notify.post(url, f"proxy-router: tunnel '{tid}' is down and the "
                                     f"restart failed ({exc}); retrying in {delay:g}s.")

            if iterations is None or count < iterations:
                time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[INFO] Stopped watching.")
