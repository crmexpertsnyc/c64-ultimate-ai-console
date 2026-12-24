"""🧩 SoftPatch: only the RAM version, only on 1.2.1, only when checksum and copy are right, never started."""

import hashlib
from types import SimpleNamespace

import httpx
import pytest
from fake_ftp import FakeFtp

from app.services.softpatch import ASSET_PREFIX, SoftPatch, SoftPatchError, pick_release
from app.ultimate.client import DeviceInfo

DATA = b"soft patch" * 5000


def release(n, data=DATA, **over):
    v = f"1.2.1s2p{n}"

    def asset(name, content):
        return {"name": name, "size": len(content), "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
                "browser_download_url": f"{ASSET_PREFIX}v{v}/{name}"}
    return {"tag_name": f"v{v}", "published_at": "2026-12-21T12:42:58Z", "draft": False, "prerelease": False,
            "assets": [asset(f"Prkl_FlashPatch_{v}.ue2", b"flash"), asset(f"Prkl_SoftPatch_{v}.cfw", b"cfw"),
                       asset(f"Prkl_SoftPatch_{v}.ue2", data)], **over}


@pytest.fixture
def ftp():
    f = FakeFtp()
    yield f
    f.close()


@pytest.fixture
def make(tmp_path, ftp):
    def _make(fw="1.2.1", fpga="126", product="C64 Ultimate", served=DATA, releases=None, caps="supported",
              simulate=False, launching=False, redirect=None):
        async def info():
            return DeviceInfo(product=product, firmware_version=fw, fpga_version=fpga)

        def web(request):
            web.urls.append(str(request.url))
            if request.url.host == "api.github.com":
                return httpx.Response(200, json=releases if releases is not None else [release(9), release(23), release(21)])
            if redirect and request.url.host == "github.com":
                return httpx.Response(302, headers={"location": redirect})
            return httpx.Response(200, content=served)
        web.urls = []
        device = SimpleNamespace(connected=True, client=SimpleNamespace(info=info), caps=SimpleNamespace(state=lambda _: caps))
        settings = SimpleNamespace(SIMULATE_C64=simulate, C64_ULTIMATE_HOST="127.0.0.1", C64_ULTIMATE_PASSWORD="",
                                   data_path=tmp_path)
        sp = SoftPatch(device, lambda: settings, lambda: launching)
        sp.http = httpx.AsyncClient(transport=httpx.MockTransport(web), follow_redirects=True)
        sp.ftp_port, sp.urls = ftp.port, web.urls
        return sp
    return _make


async def test_newest_softpatch_is_copied(make, ftp):
    sp = make()
    r = await sp.prepare()
    assert r["version"] == "1.2.1s2p23" and r["folder"] == "Temp"
    assert ftp.files == {"/Temp/Prkl_SoftPatch_1.2.1s2p23.ue2": DATA}
    assert not any("Flash" in u for u in sp.urls)
    await sp.prepare()                                          # again after a power cycle: no second download
    assert sum("SoftPatch" in u for u in sp.urls) == 1


async def test_wrong_checksum_never_reaches_the_c64(make, ftp):
    with pytest.raises(SoftPatchError, match="checksum"):
        await make(served=DATA[:-1] + b"!").prepare()
    assert not ftp.files and not ftp.commands


async def test_cut_off_copy_is_removed(make, ftp):
    ftp.cut = 100
    with pytest.raises(SoftPatchError, match="not complete"):
        await make().prepare()
    assert not ftp.files


async def test_unexpected_website_is_refused(make, ftp):
    with pytest.raises(SoftPatchError, match="unexpected website"):
        await make(redirect="https://example.com/x").prepare()
    assert not ftp.commands
    assert (await make(redirect="https://release-assets.githubusercontent.com/x").prepare())["version"]


@pytest.mark.parametrize(("over", "words"), [
    ({"fw": "1.1.0"}, "official firmware 1.2.1"), ({"fpga": "122"}, "FPGA 126"),
    ({"product": "Ultimate 64"}, "only for the Commodore"),
    ({"caps": "unsupported"}, "File transfer is off"), ({"simulate": True}, "simulation"),
])
async def test_not_offered_on_other_machines(make, ftp, over, words):
    sp = make(**over)
    st = await sp.status()
    assert not st["ready"] and words in st["reason"]
    with pytest.raises(SoftPatchError):
        await sp.prepare()
    assert not sp.urls and not ftp.commands


async def test_running_patch_is_recognised(make):
    st = await make(fw="1.2.1s2p23").status()
    assert st["running"] == "1.2.1s2p23" and not st["ready"]


async def test_not_while_a_game_is_launching(make):
    with pytest.raises(SoftPatchError, match="game"):
        await make(launching=True).prepare()


def test_only_finished_checkable_releases():
    assert pick_release([release(30, prerelease=True), release(31, draft=True), release(5)])["version"] == "1.2.1s2p5"
    no_digest = release(9)
    no_digest["assets"][2]["digest"] = None
    elsewhere = release(10)
    elsewhere["assets"][2]["browser_download_url"] = "https://example.com/Prkl_SoftPatch_1.2.1s2p10.ue2"
    assert pick_release([no_digest, elsewhere, {"tag_name": "v1.3.0s2p1", "assets": []}]) is None


def test_api_needs_confirmation(app_client):
    with app_client() as c:
        assert "simulation" in c.get("/api/softpatch").json()["reason"]
        assert c.post("/api/softpatch/copy", json={}).status_code == 400
        assert c.post("/api/softpatch/copy", json={"confirm": True}).status_code == 409
