from __future__ import annotations

import ipaddress
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import ConfigStore, Settings  # noqa: E402
from app.ultimate.capabilities import CapabilityMatrix, CapabilityProber  # noqa: E402
from app.ultimate.client import UltimateClient  # noqa: E402
from app.ultimate.input import InputController  # noqa: E402
from app.ultimate.simulator import SimulatedUltimate  # noqa: E402
from app.ultimate.transport import SimulatedTransport  # noqa: E402


async def build(profile: str = "modern"):
    sim = SimulatedUltimate(profile=profile, load_delay=0.05)
    client = UltimateClient(SimulatedTransport(sim))
    caps = CapabilityMatrix()
    caps.__dict__.update((await CapabilityProber(client).probe()).__dict__)
    inputs = InputController(client, caps, type_delay_ms=0)
    return sim, client, caps, inputs


@pytest.fixture
def make_config(tmp_path):
    def _make(**overrides) -> ConfigStore:
        base = {"DATA_DIR": str(tmp_path / "data"), "SIMULATE_C64": True, "CORS_ORIGINS": "",
                "COVER_ART_ONLINE": False, "NEWS_MONITOR": False, **overrides}
        return ConfigStore(Settings(_env_file=None, **base), overrides_file=tmp_path / "data" / "settings.json")
    return _make


@pytest.fixture
def app_client(make_config):
    from fastapi.testclient import TestClient

    from app.main import create_app

    def _make(**overrides):
        return TestClient(create_app(make_config(**overrides)))
    return _make


@pytest.fixture(autouse=True)
def _no_archive_lookups(monkeypatch):
    """Tests never reach the online archives (Ask looks games up there); test_sources opts back in with fakes."""
    from app.services import sources

    async def none(title, limit=3):  # noqa: ANN001, ARG001
        return []

    monkeypatch.setattr(sources, "archive_matches", none)


@pytest.fixture(autouse=True)
def _only_this_computer(monkeypatch):
    """No test may reach a real C64, the home network or the internet: any other address is refused at the socket."""
    real_connect, real_connect_ex, real_sendto = socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto

    def check(sock, address):
        if sock.family not in (socket.AF_INET, socket.AF_INET6):
            return
        try:
            ok = ipaddress.ip_address(address[0]).is_loopback
        except ValueError:
            ok = address[0] in ("localhost", "")
        if not ok:
            raise OSError(f"tests may not use the network ({address[0]})")

    def connect(self, address):
        check(self, address)
        return real_connect(self, address)

    def connect_ex(self, address):
        check(self, address)
        return real_connect_ex(self, address)

    def sendto(self, data, *args):
        check(self, args[-1])
        return real_sendto(self, data, *args)

    if sys.platform == "win32":  # asyncio on Windows does not go through socket.connect
        from asyncio.windows_events import IocpProactor
        pro_connect, pro_sendto = IocpProactor.connect, IocpProactor.sendto

        def proactor_connect(self, conn, address):
            check(conn, address)
            return pro_connect(self, conn, address)

        def proactor_sendto(self, conn, buf, flags=0, addr=None):
            if addr is not None:
                check(conn, addr)
            return pro_sendto(self, conn, buf, flags, addr)

        monkeypatch.setattr(IocpProactor, "connect", proactor_connect)
        monkeypatch.setattr(IocpProactor, "sendto", proactor_sendto)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", sendto)
