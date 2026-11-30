"""Tests for the rotating SOCKS5 front-end (Phase 4 rotation)."""

from __future__ import annotations

import asyncio
import os
import socket
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from proxyrouter import rotation
from proxyrouter.rotation import Picker, RotationError, Target, select_upstreams
from proxyrouter.state import Store, TunnelRecord

# ---------- upstream selection ----------

def _live(tid, port, ptype="socks5", host="127.0.0.1"):
    """A state record with our own (live) PID so prune_dead keeps it."""
    return TunnelRecord(tid, "x", port, os.getpid(), 0, "/l", "c",
                        host=host, proxy_type=ptype)


def test_select_by_ids(tmp_path):
    store = Store(tmp_path / "s.json")
    store.add(_live("a", 1080))
    store.add(_live("b", 1081))
    ups = select_upstreams("a,b", None, store)
    assert set(ups) == {("127.0.0.1", 1080), ("127.0.0.1", 1081)}


def test_select_by_tag(tmp_path):
    from proxyrouter.manifest import Tunnel
    store = Store(tmp_path / "s.json")
    store.add(_live("a", 1080))
    store.add(_live("b", 1081))
    tunnels = [Tunnel(id="a", type="ssh", tags=["clientA"]),
               Tunnel(id="b", type="ssh", tags=["clientB"])]
    ups = select_upstreams(None, "clientA", store, tunnels)
    assert ups == [("127.0.0.1", 1080)]


def test_select_skips_non_socks5(tmp_path):
    store = Store(tmp_path / "s.json")
    store.add(_live("a", 1080, ptype="http", host="10.0.0.1"))
    with pytest.raises(RotationError, match="socks5"):
        select_upstreams("a", None, store)


def test_select_requires_selector_or_tag(tmp_path):
    store = Store(tmp_path / "s.json")
    with pytest.raises(RotationError, match="ids"):
        select_upstreams(None, None, store)


# ---------- picker ----------

def test_picker_roundrobin():
    p = Picker([("h", 1), ("h", 2), ("h", 3)], "roundrobin")
    seq = [p.pick() for _ in range(4)]
    assert seq == [("h", 1), ("h", 2), ("h", 3), ("h", 1)]


def test_picker_random_is_member():
    p = Picker([("h", 1), ("h", 2)], "random")
    for _ in range(10):
        assert p.pick() in [("h", 1), ("h", 2)]


def test_picker_order_from_puts_start_first():
    p = Picker([("h", 1), ("h", 2), ("h", 3)])
    assert p.order_from(("h", 2)) == [("h", 2), ("h", 1), ("h", 3)]


def test_picker_empty_raises():
    with pytest.raises(RotationError):
        Picker([])


# ---------- protocol helpers ----------

def test_target_connect_request_ipv4():
    t = Target(atyp=1, addr_field=socket.inet_aton("1.2.3.4"), port=443)
    req = t.connect_request()
    assert req[:4] == bytes([5, 1, 0, 1])
    assert req[4:8] == socket.inet_aton("1.2.3.4")
    assert req[8:] == struct.pack("!H", 443)
    assert t.human() == "1.2.3.4:443"


def test_target_connect_request_domain():
    domain = b"example.com"
    addr_field = bytes([len(domain)]) + domain
    t = Target(atyp=3, addr_field=addr_field, port=80)
    req = t.connect_request()
    assert req[3] == 3
    assert req[4] == len(domain)
    assert t.human() == "example.com:80"


# ---------- integration: client -> rotator -> upstream -> echo ----------

def test_rotation_end_to_end():
    async def scenario():
        # 1. echo target
        async def echo(reader, writer):
            data = await reader.read(1024)
            writer.write(data)
            await writer.drain()
            writer.close()
        echo_srv = await asyncio.start_server(echo, "127.0.0.1", 0)
        echo_port = echo_srv.sockets[0].getsockname()[1]

        # 2. a minimal SOCKS5 upstream that connects onward and relays
        async def upstream(reader, writer):
            greeting = await reader.readexactly(2)  # VER, NMETHODS
            await reader.readexactly(greeting[1])   # the methods
            writer.write(bytes([5, 0]))
            await writer.drain()
            head = await reader.readexactly(4)
            atyp = head[3]
            if atyp == 1:
                addr = await reader.readexactly(4)
                host = socket.inet_ntoa(addr)
            else:
                dlen = (await reader.readexactly(1))[0]
                host = (await reader.readexactly(dlen)).decode()
            port = struct.unpack("!H", await reader.readexactly(2))[0]
            writer.write(bytes([5, 0, 0, 1]) + b"\x00\x00\x00\x00\x00\x00")
            await writer.drain()
            t_reader, t_writer = await asyncio.open_connection(host, port)
            t_writer.write(await reader.read(1024))
            await t_writer.drain()
            writer.write(await t_reader.read(1024))
            await writer.drain()
            writer.close()
        up_srv = await asyncio.start_server(upstream, "127.0.0.1", 0)
        up_port = up_srv.sockets[0].getsockname()[1]

        # 3. the rotator forwarding to the upstream
        picker = Picker([("127.0.0.1", up_port)])
        rot_srv = await asyncio.start_server(
            lambda r, w: rotation._handle_client(r, w, picker, 5.0),
            "127.0.0.1", 0)
        rot_port = rot_srv.sockets[0].getsockname()[1]

        # 4. a client speaking SOCKS5 to the rotator, targeting the echo server
        r, w = await asyncio.open_connection("127.0.0.1", rot_port)
        w.write(bytes([5, 1, 0]))            # greeting, no-auth
        await w.drain()
        assert await r.readexactly(2) == bytes([5, 0])
        w.write(bytes([5, 1, 0, 1]) + socket.inet_aton("127.0.0.1")
                + struct.pack("!H", echo_port))  # CONNECT echo
        await w.drain()
        reply = await r.readexactly(4)
        assert reply[1] == 0                 # success
        await r.readexactly(6)               # BND.ADDR + port
        w.write(b"ping")
        await w.drain()
        got = await r.readexactly(4)

        echo_srv.close()
        up_srv.close()
        rot_srv.close()
        return got

    got = asyncio.run(asyncio.wait_for(scenario(), timeout=10))
    assert got == b"ping"
