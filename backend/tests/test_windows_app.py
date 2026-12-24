"""The installed Windows app (packaging/windows): its launcher and the switches it sets in the console."""

from __future__ import annotations

import importlib.util
import os
import socket
import sys
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[2] / "packaging" / "windows" / "launcher.py"


@pytest.fixture
def launcher():
    spec = importlib.util.spec_from_file_location("rp_launcher", LAUNCHER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def clean_process(monkeypatch):
    """Put the environment and the current folder back afterwards."""
    before, cwd = dict(os.environ), os.getcwd()
    yield
    os.chdir(cwd)
    os.environ.clear()
    os.environ.update(before)


def test_other_programs_settings_are_ignored(launcher, tmp_path, clean_process):
    os.environ.update(DATABASE_URL="sqlite:///other.db", AI_API_KEY="someone-elses", C64_ULTIMATE_HOST="192.0.2.1")
    home = tmp_path / "home"
    launcher.prepare_environment(home, 8099, None, home / "backups")
    from app.config import ConfigStore, Settings
    s = ConfigStore(Settings()).settings
    assert s.data_path == (home / "data").resolve()
    assert s.database_url.endswith("/home/data/c64console.db")
    assert (s.AI_API_KEY, s.C64_ULTIMATE_HOST, s.UPDATE_REPO, s.WEB_PORT) == ("", "", "", 8099)
    # its own folder: BackupService deletes the oldest zips in whatever folder it is given
    from app.services.backup import BackupService, default_dir
    assert BackupService(lambda: s).folder == home / "backups" != default_dir()


def test_bind_skips_a_port_in_use(launcher):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        used = busy.getsockname()[1]
        with launcher.bind(used, lan=False) as s:
            host, port = s.getsockname()
            assert host == "127.0.0.1" and port != used


def test_network_choice_is_remembered_and_a_broken_file_is_harmless(launcher, tmp_path):
    st = launcher.State(tmp_path)
    assert st.read() == {}
    st.write(lan=True)
    st.write(port=8074)
    assert launcher.State(tmp_path).read() == {"lan": True, "port": 8074}
    st.file.write_text("{broken")
    assert st.read() == {}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_one_copy_per_data_folder(launcher, tmp_path):
    a, same, other = (launcher.Instance(tmp_path / n) for n in ("a", "a", "b"))
    assert a.acquire() and not same.acquire() and other.acquire()
    assert not a.quit_requested()
    assert not same.ask_to_quit(timeout=0.3)            # asked, but still running
    assert a.quit_requested() and not other.quit_requested()


async def test_the_installed_app_never_updates_from_the_open_source_releases(monkeypatch):
    from app.services import app_update

    class Net:
        async def get(self, *_a, **_k):
            raise AssertionError("must not look for releases")

    monkeypatch.setattr(app_update, "PACKAGED", True)
    u = app_update.AppUpdate(lambda: type("S", (), {"UPDATE_REPO": "owner/name"})(), "1.0")
    u.http = Net()
    st = await u.check()
    assert st["packaged"] and not st["newer"] and st["error"] is None and not st["canApply"]
    with pytest.raises(RuntimeError):
        u.apply()
