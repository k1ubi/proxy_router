"""Rotating SOCKS5 front-end.

Phase 4 (rotation). Exposes one local SOCKS5 port that spreads each incoming
connection across a group of running tunnels — round-robin or random — so a
scan or a burst of requests exits through different pivots. Useful for recon
and spraying where you want to vary the source or dodge per-source rate limits.

    router.py rotate --tag clientA --listen 127.0.0.1:1090
    router.py rotate web,ssh1 --strategy random

Only CONNECT (TCP) is handled, and only SOCKS5 upstream tunnels (the local
listeners this tool starts). The target address is passed to the chosen upstream
unchanged, so a domain name is resolved at the exit (remote DNS). If an upstream
fails to connect, the next one in the group is tried.

The protocol parsing and the picker are pure functions so they can be tested
without sockets; the asyncio server wires them to real connections.
"""

from __future__ import annotations

import asyncio
import itertools
import random
import socket
import struct
from dataclasses import dataclass

from .state import Store

SOCKS_VERSION = 0x05
CMD_CONNECT = 0x01
ATYP_IPV4 = 0x01
ATYP_DOMAIN = 0x03
ATYP_IPV6 = 0x04
REP_OK = 0x00
REP_GENERAL_FAIL = 0x01


class RotationError(Exception):
    pass


# ---------- upstream selection ----------

Upstream = tuple[str, int]  # (host, port) of a SOCKS5 proxy


def select_upstreams(selector: str | None, tag: str | None,
                     store: Store, tunnels=None) -> list[Upstream]:
    """Running SOCKS5 upstreams for an explicit id list or a manifest tag."""
    store.prune_dead()
    records = store.records()
    chosen = []
    if selector:
        wanted = {p.strip() for p in selector.split(",") if p.strip()}
        chosen = [r for r in records
                  if r.tunnel_id in wanted or str(r.port) in wanted]
    elif tag:
        ids = {t.id for t in (tunnels or []) if tag in getattr(t, "tags", [])}
        chosen = [r for r in records if r.tunnel_id in ids]
    else:
        raise RotationError("Give tunnel ids (rotate a,b) or a --tag.")

    socks = [(r.host, r.port) for r in chosen if r.proxy_type == "socks5"]
    if not socks:
        raise RotationError(
            "No running socks5 tunnels match. Start them with 'up' first "
            "(rotation forwards through socks5 upstreams only)."
        )
    return socks


# ---------- picker ----------

class Picker:
    def __init__(self, upstreams: list[Upstream], strategy: str = "roundrobin"):
        if not upstreams:
            raise RotationError("No upstreams to rotate across.")
        self.upstreams = list(upstreams)
        self.strategy = strategy
        self._cycle = itertools.cycle(range(len(self.upstreams)))

    def pick(self) -> Upstream:
        if self.strategy == "random":
            return random.choice(self.upstreams)
        return self.upstreams[next(self._cycle)]

    def order_from(self, start: Upstream) -> list[Upstream]:
        """``start`` first, then the rest — the failover order for one request."""
        rest = [u for u in self.upstreams if u != start]
        return [start, *rest]


# ---------- SOCKS5 protocol helpers (pure) ----------

@dataclass
class Target:
    atyp: int
    addr_field: bytes  # DST.ADDR exactly as on the wire (len-prefixed for domain)
    port: int

    def human(self) -> str:
        if self.atyp == ATYP_DOMAIN:
            host = self.addr_field[1:].decode("utf-8", "replace")
        elif self.atyp == ATYP_IPV4:
            host = socket.inet_ntop(socket.AF_INET, self.addr_field)
        elif self.atyp == ATYP_IPV6:
            host = socket.inet_ntop(socket.AF_INET6, self.addr_field)
        else:
            host = "?"
        return f"{host}:{self.port}"

    def connect_request(self) -> bytes:
        return (bytes([SOCKS_VERSION, CMD_CONNECT, 0x00, self.atyp])
                + self.addr_field + struct.pack("!H", self.port))


def addr_field_len(atyp: int, first_byte: int) -> int:
    """Length of the DST.ADDR field for an atyp (first_byte = domain length)."""
    if atyp == ATYP_IPV4:
        return 4
    if atyp == ATYP_IPV6:
        return 16
    if atyp == ATYP_DOMAIN:
        return 1 + first_byte
    raise RotationError(f"Unsupported address type {atyp}")


# ---------- asyncio server ----------

async def _read_exactly(reader: asyncio.StreamReader, n: int) -> bytes:
    data = await reader.readexactly(n)
    return data


async def _negotiate_inbound(reader, writer) -> None:
    header = await _read_exactly(reader, 2)
    if header[0] != SOCKS_VERSION:
        raise RotationError("Not a SOCKS5 client.")
    nmethods = header[1]
    await _read_exactly(reader, nmethods)
    writer.write(bytes([SOCKS_VERSION, 0x00]))  # no-auth
    await writer.drain()


async def _read_target(reader) -> Target:
    head = await _read_exactly(reader, 4)
    ver, cmd, _rsv, atyp = head
    if ver != SOCKS_VERSION:
        raise RotationError("Bad SOCKS5 request version.")
    if cmd != CMD_CONNECT:
        raise RotationError("Only CONNECT is supported.")
    if atyp == ATYP_DOMAIN:
        dlen = (await _read_exactly(reader, 1))[0]
        addr_field = bytes([dlen]) + await _read_exactly(reader, dlen)
    else:
        addr_field = await _read_exactly(reader, addr_field_len(atyp, 0))
    port = struct.unpack("!H", await _read_exactly(reader, 2))[0]
    return Target(atyp=atyp, addr_field=addr_field, port=port)


async def _open_via_upstream(up: Upstream, target: Target, timeout: float):
    """Open a connection to ``target`` through SOCKS5 upstream ``up``."""
    host, port = up
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(host, port), timeout=timeout)
    # greeting: version, 1 method, no-auth
    writer.write(bytes([SOCKS_VERSION, 0x01, 0x00]))
    await writer.drain()
    greeting = await asyncio.wait_for(_read_exactly(reader, 2), timeout=timeout)
    if greeting[1] != 0x00:
        writer.close()
        raise RotationError("Upstream rejected no-auth.")
    writer.write(target.connect_request())
    await writer.drain()
    reply = await asyncio.wait_for(_read_exactly(reader, 4), timeout=timeout)
    if reply[1] != REP_OK:
        writer.close()
        raise RotationError(f"Upstream CONNECT failed (rep {reply[1]}).")
    # consume BND.ADDR + BND.PORT
    batyp = reply[3]
    if batyp == ATYP_DOMAIN:
        blen = (await _read_exactly(reader, 1))[0]
        await _read_exactly(reader, blen + 2)
    else:
        await _read_exactly(reader, addr_field_len(batyp, 0) + 2)
    return reader, writer


async def _relay(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await src.read(65536)
            if not data:
                break
            dst.write(data)
            await dst.drain()
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        try:
            dst.close()
        except OSError:
            pass


async def _handle_client(reader, writer, picker: Picker, timeout: float) -> None:
    try:
        await _negotiate_inbound(reader, writer)
        target = await _read_target(reader)
    except (RotationError, asyncio.IncompleteReadError, OSError):
        writer.close()
        return

    up_reader = up_writer = None
    for up in picker.order_from(picker.pick()):
        try:
            up_reader, up_writer = await _open_via_upstream(up, target, timeout)
            break
        except (RotationError, asyncio.TimeoutError, OSError):
            up_reader = up_writer = None
            continue

    if up_writer is None:  # every upstream failed
        writer.write(bytes([SOCKS_VERSION, REP_GENERAL_FAIL, 0x00, ATYP_IPV4])
                     + b"\x00\x00\x00\x00\x00\x00")
        await writer.drain()
        writer.close()
        return

    # success reply to the client, then splice both directions
    writer.write(bytes([SOCKS_VERSION, REP_OK, 0x00, ATYP_IPV4])
                 + b"\x00\x00\x00\x00\x00\x00")
    await writer.drain()
    await asyncio.gather(_relay(reader, up_writer), _relay(up_reader, writer))


async def _serve(host: str, port: int, picker: Picker, timeout: float) -> None:
    server = await asyncio.start_server(
        lambda r, w: _handle_client(r, w, picker, timeout), host, port)
    addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
    print(f"[INFO] Rotating SOCKS5 on {addrs} across "
          f"{len(picker.upstreams)} tunnel(s) ({picker.strategy}). Ctrl-C to stop.")
    async with server:
        await server.serve_forever()


def run(listen: str, upstreams: list[Upstream], *, strategy: str = "roundrobin",
        timeout: float = 10.0) -> None:
    host, _, port_s = listen.rpartition(":")
    if not host:
        host, port_s = "127.0.0.1", listen
    picker = Picker(upstreams, strategy)
    try:
        asyncio.run(_serve(host, int(port_s), picker, timeout))
    except KeyboardInterrupt:
        print("\n[INFO] Rotation stopped.")
