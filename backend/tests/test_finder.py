import ipaddress

import httpx

from app.ultimate import finder
from app.ultimate.finder import find_ultimates, home_networks

NET = [ipaddress.ip_network("192.168.1.0/24")]
VERSION = {"version": "0.1", "errors": []}
INFO = {"product": "C64 Ultimate", "firmware_version": "1.1.0", "hostname": "c64u", "errors": []}


def _network(devices, asked=None):
    """A home network: {ip: handler}; every other address does not answer."""
    def handler(request: httpx.Request):
        if asked is not None:
            asked.append(request)
        device = devices.get(request.url.host)
        if device is None:
            raise httpx.ConnectTimeout("nobody home")
        return device(request)
    return httpx.MockTransport(handler)


def _ultimate(request):
    return httpx.Response(200, json=INFO if request.url.path == "/v1/info" else VERSION)


def test_only_private_networks_are_searched():
    nets = home_networks(["192.168.1.50", "192.168.1.20", "100.100.10.10", "8.8.8.8", "169.254.3.4", "10.1.2.3"])
    assert [str(n) for n in nets] == ["192.168.1.0/24", "10.1.2.0/24"]
    assert len(home_networks([f"10.0.{i}.1" for i in range(9)])) == finder.MAX_NETWORKS


async def test_finds_the_ultimate_among_other_devices():
    asked = []
    r = await find_ultimates(NET, _network({
        "192.168.1.1": lambda q: httpx.Response(200, text="<html>router</html>"),
        "192.168.1.5": lambda q: httpx.Response(200, json={"version": "7"}),          # some other JSON API
        "192.168.1.6": lambda q: httpx.Response(200, json=["x"]),
        "192.168.1.7": lambda q: httpx.Response(200, content=b"x" * 100_000),
        "192.168.1.8": lambda q: httpx.Response(302, headers={"location": "http://example.org/"}),
        "192.168.1.64": _ultimate,
    }, asked))
    assert r["searched"] == ["192.168.1.0/24"]
    assert r["found"] == [{"host": "192.168.1.64", "product": "C64 Ultimate", "hostname": "c64u",
                           "firmwareVersion": "1.1.0", "passwordRequired": False, "confirmed": True}]
    assert len({q.url.host for q in asked}) == 254
    assert all(q.method == "GET" and "x-password" not in q.headers and q.url.host.startswith("192.168.1.") for q in asked)


async def test_password_protected_devices_are_only_possible_matches():
    r = await find_ultimates(NET, _network({"192.168.1.2": lambda q: httpx.Response(403, text="Forbidden"),
                                            "192.168.1.64": _ultimate}))
    assert [(d["host"], d["confirmed"], d["passwordRequired"]) for d in r["found"]] == [
        ("192.168.1.64", True, False), ("192.168.1.2", False, True)]


async def test_device_that_drops_the_second_request_is_still_found():
    def flaky(request):
        if request.url.path == "/v1/info":
            raise httpx.ReadTimeout("busy")
        return httpx.Response(200, json=VERSION)
    r = await find_ultimates(NET, _network({"192.168.1.64": flaky}))
    assert r["found"][0]["host"] == "192.168.1.64" and r["found"][0]["product"] == ""


def test_find_endpoint(app_client, monkeypatch):
    async def fake():
        return {"found": [], "searched": ["192.168.1.0/24"]}
    monkeypatch.setattr(finder, "find_ultimates", fake)
    with app_client() as c:
        assert c.post("/api/setup/find").json() == {"found": [], "searched": ["192.168.1.0/24"]}
