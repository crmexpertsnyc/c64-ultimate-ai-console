"""Who gets in (matrix S): /mcp, wrong-password limits and the settings that open doors."""

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import create_app

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", "Host": "localhost"}
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
}


@pytest.fixture(autouse=True)
def _reset_failures():
    auth._failures.clear()
    yield
    auth._failures.clear()


@pytest.fixture
def lan(make_config):
    return lambda **kw: TestClient(create_app(make_config(**kw)), client=("192.0.2.77", 5000))


def test_mcp_does_not_believe_the_host_header(lan):
    with lan() as c:
        assert c.post("/mcp", json=INIT, headers=HEADERS).status_code == 403
        assert c.post("/mcp", json=INIT, headers={**HEADERS, "X-Forwarded-For": "127.0.0.1"}).status_code == 403


def test_mcp_on_this_computer_works_with_a_password_set(make_config):
    with TestClient(create_app(make_config()), client=("127.0.0.1", 5000), base_url="http://localhost:8064") as c:
        c.put("/api/auth/password", json={"new": "retro64!"})
        c.cookies.clear()
        assert c.post("/mcp", json=INIT, headers=HEADERS).status_code == 200
        assert c.post("/mcp", json=INIT, headers={**HEADERS, "X-Forwarded-For": "192.0.2.9"}).status_code == 403


def test_allowed_hosts_still_need_the_password(lan):
    with lan(MCP_ALLOWED_HOSTS="c64box") as c:
        h = {**HEADERS, "Host": "c64box:8064"}
        assert c.post("/mcp", json=INIT, headers=h).status_code == 200
        c.put("/api/auth/password", json={"new": "retro64!"})
        c.cookies.clear()
        assert c.post("/mcp", json=INIT, headers=h).status_code == 401


def test_wrong_passwords_are_counted_per_real_device(lan):
    with lan() as c:
        c.put("/api/auth/password", json={"new": "retro64!"})
        c.cookies.clear()
        codes = [
            c.post("/api/auth/login", json={"password": "x"}, headers={"X-Forwarded-For": f"192.0.2.{i}"}).status_code
            for i in range(auth.MAX_FAILURES + 1)
        ]
        assert codes[-1] == 429 and set(codes[:-1]) == {401}
        assert c.put("/api/auth/password", json={"current": "retro64!", "new": "changed1"}).status_code == 429


def test_settings_that_open_doors(lan):
    with lan() as c:
        for key, value in (("MCP_TOKEN", "mine"), ("MCP_ALLOWED_HOSTS", "evil"), ("BBS_AUTO_APPROVE", True)):
            assert c.put("/api/settings", json={key: value}).status_code == 403
        assert c.put("/api/settings", json={"MCP_ENABLED": True, "BBS_IDLE_MINUTES": 30}).status_code == 200  # no door moved
        c.put("/api/auth/password", json={"new": "retro64!"})  # signs this device in
        assert c.put("/api/settings", json={"BBS_AUTO_APPROVE": True}).status_code == 200
