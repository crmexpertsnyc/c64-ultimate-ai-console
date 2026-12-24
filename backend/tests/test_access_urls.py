"""Addresses offered to phones: every real network this PC is on, virtual adapters last."""
import asyncio
import re
from pathlib import Path

from app.services import network


def test_a_pc_on_cable_and_wifi_offers_both_addresses(monkeypatch):
    async def none(*_):
        return None
    monkeypatch.setattr(network, "_route_ip", lambda target: "192.168.1.50")
    monkeypatch.setattr(network, "_all_ipv4", lambda: ["172.31.48.1", "192.168.1.50", "192.168.4.60", "100.100.10.10"])
    monkeypatch.setattr(network, "_tailscale_name", none)
    monkeypatch.setattr(network, "_tailscale_https", none)
    urls = asyncio.run(network.access_urls(8064))
    assert [u["url"] for u in urls if u["kind"] == "lan"] == ["http://192.168.1.50:8064", "http://192.168.4.60:8064"]
    assert urls[0]["primary"] and urls[0]["url"] == "http://192.168.1.50:8064"
    assert urls[-1]["url"] == "http://172.31.48.1:8064" and urls[-1]["kind"] == "other"


def test_it_notices_when_only_this_pc_can_connect():
    """Started with --host 127.0.0.1 the network address refuses; with 0.0.0.0 every address answers."""
    async def run():
        out = []
        for bind in ("127.0.0.1", "0.0.0.0"):
            server = await asyncio.start_server(lambda r, w: w.close(), bind, 0)
            out.append(await network.answers_at("127.0.0.2", server.sockets[0].getsockname()[1]))
            server.close()
        return out
    assert asyncio.run(run()) == [False, True]


def test_every_way_of_starting_lets_other_devices_in():
    """uvicorn listens on this PC only unless told otherwise: each start command must say --host 0.0.0.0."""
    root = Path(__file__).parents[2]
    files = [root / "README.md", *(root / "scripts").glob("*"), *(root / "docker").glob("*"), *(root / "docs").glob("*.md")]
    starts = [(f.name, line) for f in files if f.is_file() for line in f.read_text(encoding="utf-8").splitlines()
              if re.search(r"uvicorn app\.main:app", line) and not re.search(r"pkill|CommandLine", line)]
    assert len(starts) >= 6
    assert [s for s in starts if "--host 0.0.0.0" not in s[1]] == []
