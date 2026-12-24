"""Find Ultimates on the home network, so nobody has to look up an IP address.

The Ultimate has no announcement protocol the console can rely on, so every address of this computer's own
private /24 networks is asked for ``GET /v1/version``. Read-only, no password is ever sent, and nothing outside
the private (RFC 1918) ranges is contacted.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
from typing import Any

import httpx

from app.services.network import _all_ipv4, _route_ip

_HOME_NETS = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
MAX_NETWORKS = 4                # home network first, then a few other adapters (WSL, Docker, a second NIC)
PARALLEL = 128
CONNECT_TIMEOUT = 1.5           # an unused address never answers; Wi-Fi devices can take a moment
READ_TIMEOUT = 4.0
MAX_BODY = 8192                 # the real answers are a few hundred bytes


def home_networks(ips: list[str] | None = None) -> list[ipaddress.IPv4Network]:
    """The /24 around each private address of this computer; the adapter with the default route comes first."""
    if ips is None:
        ips = [ip for ip in (_route_ip("192.0.2.1"), *_all_ipv4()) if ip]
    nets = []
    for ip in ips:
        if any(ipaddress.ip_address(ip) in n for n in _HOME_NETS):
            net = ipaddress.IPv4Network(f"{ip}/24", strict=False)
            if net not in nets:
                nets.append(net)
    return nets[:MAX_NETWORKS]


async def _get(client: httpx.AsyncClient, url: str) -> tuple[int, dict[str, Any]]:
    """Status and JSON object of a small answer ({} when it is something else)."""
    async with client.stream("GET", url) as r:
        body = b""
        async for chunk in r.aiter_bytes():
            body += chunk
            if len(body) > MAX_BODY:
                return r.status_code, {}
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    return r.status_code, data if isinstance(data, dict) else {}


async def _identify(client: httpx.AsyncClient, host: str) -> dict[str, Any] | None:
    try:
        status, version = await _get(client, f"http://{host}/v1/version")
    except (httpx.HTTPError, OSError):
        return None
    found = {"host": host, "product": "", "hostname": "", "firmwareVersion": "", "passwordRequired": False,
             "confirmed": True}
    if status == 403:           # an Ultimate with a network password — or some other device that says no
        return {**found, "passwordRequired": True, "confirmed": False}
    if status != 200 or not version.get("version") or not isinstance(version.get("errors"), list):
        return None
    try:
        _, info = await _get(client, f"http://{host}/v1/info")
    except (httpx.HTTPError, OSError):
        info = {}
    return {**found, "product": str(info.get("product") or ""), "hostname": str(info.get("hostname") or ""),
            "firmwareVersion": str(info.get("firmware_version") or "")}


async def find_ultimates(networks: list[ipaddress.IPv4Network] | None = None,
                         transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """Ask every address of the home networks; confirmed Ultimates first."""
    networks = home_networks() if networks is None else networks
    gate = asyncio.Semaphore(PARALLEL)
    # trust_env=False: a configured web proxy must not be asked for addresses at home.
    async with httpx.AsyncClient(
            timeout=httpx.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT, pool=None), trust_env=False,
            limits=httpx.Limits(max_connections=None, max_keepalive_connections=0),
            headers={"User-Agent": "c64-ai-console"}, transport=transport) as client:

        async def ask(host: str) -> dict[str, Any] | None:
            async with gate:
                return await _identify(client, host)

        answers = await asyncio.gather(*(ask(str(ip)) for net in networks for ip in net.hosts()))
    found = sorted((a for a in answers if a), key=lambda a: not a["confirmed"])
    return {"found": found, "searched": [str(n) for n in networks]}
