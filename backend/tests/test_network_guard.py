"""The guard in conftest.py: no test can reach another computer, whichever way it opens the connection."""

import asyncio
import socket

import pytest

ELSEWHERE = ("192.0.2.1", 80)  # an address that is reserved for documentation


async def test_async_connections_are_refused():
    with pytest.raises(OSError, match="may not use the network"):
        await asyncio.open_connection(*ELSEWHERE)


async def test_async_datagrams_are_refused():
    loop = asyncio.get_running_loop()
    with pytest.raises(OSError, match="may not use the network"):
        await loop.create_datagram_endpoint(asyncio.DatagramProtocol, remote_addr=ELSEWHERE)


def test_plain_sockets_are_refused():
    with socket.socket() as s, pytest.raises(OSError, match="may not use the network"):
        s.connect(ELSEWHERE)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s, pytest.raises(OSError, match="may not use the network"):
        s.sendto(b"x", ELSEWHERE)
