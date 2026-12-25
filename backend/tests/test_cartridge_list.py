"""The list of a TeensyROM: read only, and only after a person agreed that the C64 may be reset. Pretend cartridge only."""

import httpx
import pytest
from test_places import _titles
from test_stick import _match, _put, _run
from test_storage import PRG, FakeTeensy, _game, _volume

MCP = {"X-C64-Source": "mcp"}


class Cart(FakeTeensy):
    """With folders in folders, like the real service. Notes every read that could have reset the C64."""

    def __init__(self, files):
        super().__init__()
        self.files, self.away, self.busy = dict(files), False, False

    @property
    def reads(self):
        return [p for _, p, _ in self.requests if p.endswith(("/directories", "/content"))]

    def __call__(self, req):
        if self.away:
            return httpx.Response(503)
        p, q = req.url.path, req.url.params
        if p.endswith("/directories"):
            self.requests.append((req.method, p, dict(q)))
            if self.busy:
                return httpx.Response(409, json={"title": "The device is busy indexing."})
            at = q["path"].rstrip("/") + "/"
            below = [f[len(at):] for f in self.files if f.startswith(at)]
            if not below and at != "/":
                return httpx.Response(404, json="The directory was not found.")
            return httpx.Response(200, json={"storageItem": {"path": at, "directories": [
                {"name": d, "path": at + d} for d in sorted({b.split("/")[0] for b in below if "/" in b})],
                "files": [{"name": b, "size": len(self.files[at + b])} for b in below if "/" not in b]}})
        return super().__call__(req)


def _plug(c, files):
    fake = Cart(files)
    c.app.state.container.platform.teensy_transport = httpx.MockTransport(fake)
    c.post("/api/machines/refresh")
    return fake, _volume(c, "teensyrom", "SD")["id"]


def _read(c, vol, what="read"):
    return _run(c, vol, what, allowInterrupt=True)


@pytest.fixture
def client(app_client):
    with app_client(TEENSYROM_URL="http://localhost:10213") as c:
        yield c


def test_a_cartridge_is_listed_matched_compared_and_added(client, tmp_path):
    c = client
    same, other = _game(c, tmp_path, "Alpha.prg", PRG, "Alpha"), _game(c, tmp_path, "Bravo.prg", PRG + b"1", "Bravo")
    version = _game(c, tmp_path, "Charlie.prg", PRG + b"22", "Charlie")
    fake, vol = _plug(c, {"/Games/Alpha.prg": PRG, "/Games/A-F/BRAVO.PRG": PRG + b"9", "/Games/Charlie.crt": b"c" * 90,
                          "/Games/Delta.prg": PRG + b"delta", "/Music/tune.sid": b"x"})
    before = dict(fake.files)
    st = _read(c, vol)
    mine = next(v for v in st["volumes"] if v["id"] == vol)
    assert st["teensyrom"] and st["job"]["error"] is None and mine["place"] == "teensyrom"
    assert (mine["list"]["files"], mine["list"]["music"], mine["list"]["unread"]) == (4, 1, 0)
    assert _match(c) == {"Alpha": "likely", "Bravo": "likely", "Charlie": "version", "Delta": "new"}
    # it counts for the TeensyROM, never for the C64
    assert _titles(c, "teensyrom") == ["Alpha", "Bravo", "Charlie"] and _titles(c, "c64") == [] == _titles(c, "only-app")
    assert [(p["place"], p.get("match")) for p in c.get(f"/api/games/{version}").json()["places"]] == [
        ("app", None), ("teensyrom", "version")]
    got = c.get("/api/library/places").json()
    assert got["counts"]["teensyrom"] == 3 and got["counts"]["c64"] == 0
    assert [(v["place"], v["notInApp"]) for v in got["volumes"]] == [("teensyrom", 1)]
    _read(c, vol, "compare")
    assert _match(c)["Alpha"] == "same" and _match(c)["Bravo"] == "version"
    assert [x["kind"] for x in c.get(f"/api/games/{same}/locations").json()["locations"]] == ["teensyrom"]
    assert c.get(f"/api/games/{other}/locations").json()["locations"] == []
    new = next(t for t in c.get("/api/stick/titles").json()["items"] if t["title"] == "Delta")
    assert new["place"] == "teensyrom"
    gid = c.post(f"/api/stick/titles/{new['id']}/add", json={"allowInterrupt": True}).json()["gameId"]
    assert _match(c)["Delta"] == "same"
    assert [p["place"] for p in c.get(f"/api/games/{gid}").json()["places"]] == ["app", "teensyrom"]
    assert fake.files == before and {m for m, _, _ in fake.requests} == {"GET"}       # nothing written, copied or started


def test_both_kinds_of_storage_keep_their_own_games(client, tmp_path):
    c = client
    _game(c, tmp_path, "Alpha.prg", PRG, "Alpha")
    _game(c, tmp_path, "Bravo.prg", PRG + b"1", "Bravo")
    _put(c, {"/Usb0/Alpha.prg": PRG})
    _, vol = _plug(c, {"/Bravo.prg": PRG + b"1"})
    _run(c, _volume(c)["id"])
    _read(c, vol)
    assert (_titles(c, "c64"), _titles(c, "teensyrom")) == (["Alpha"], ["Bravo"])
    assert (_titles(c, "only-c64"), _titles(c, "nowhere")) == ([], [])


def test_nothing_is_read_before_a_person_agrees(client, tmp_path):
    c = client
    gid = _game(c, tmp_path, "Alpha.prg", PRG, "Alpha")
    fake, vol = _plug(c, {"/Alpha.prg": PRG, "/Zulu.prg": PRG + b"z"})
    ref = {"volumeId": vol, "path": "Zulu.prg"}
    usb = _volume(c)["id"]
    asks = [("/api/stick/read", {"volumeId": vol}), ("/api/stick/compare", {"volumeId": vol}), ("/api/files/import", ref),
            ("/api/transfers/plan", {"volumeId": vol, "gameIds": [gid]}), ("/api/transfers", {"volumeId": vol, "gameIds": [gid]}),
            ("/api/transfers/plan", {"volumeId": usb, "files": [ref]}),
            ("/api/sync/plan", {"volumeId": vol, "selection": "all"})]
    for url, body in asks:
        r = c.post(url, json=body)
        assert (r.status_code, r.json()["kind"]) == (400, "resets"), url
    assert c.get("/api/files", params={"volumeId": vol}).json()["kind"] == "resets"
    # an agent can't agree, neither directly nor by asking for a copy
    assert c.get("/api/files", params={"volumeId": vol, "allowInterrupt": True}, headers=MCP).status_code == 403
    for url, body in asks:
        assert c.post(url, json={**body, "allowInterrupt": True}, headers=MCP).status_code == 403, url
    ask = {"kind": "copy", "params": {"volumeId": vol, "gameIds": [gid]}}
    assert "person has to agree" in c.post("/api/agent/requests", json=ask, headers=MCP).json()["detail"]
    assert fake.reads == []
    assert len(c.get("/api/files", params={"volumeId": vol, "allowInterrupt": True}).json()["entries"]) == 2
    assert c.post("/api/files/import", json={**ref, "allowInterrupt": True}).status_code == 200
    _read(c, vol)
    n, title = len(fake.reads), c.get("/api/stick/titles").json()["items"][0]["id"]
    assert c.post(f"/api/stick/titles/{title}/add").json()["kind"] == "resets" and len(fake.reads) == n   # each time anew


def test_a_game_in_progress_a_busy_and_a_missing_cartridge(client, tmp_path):
    c = client
    gid = _game(c, tmp_path, "Alpha.prg", PRG, "Alpha")
    fake, vol = _plug(c, {"/Games/Alpha.prg": PRG})
    session = c.app.state.container.launcher.session
    session.game_id = gid
    r = c.post("/api/stick/read", json={"volumeId": vol, "allowInterrupt": True})
    assert r.status_code == 400 and fake.reads == []
    session.game_id = None
    _read(c, vol)
    fake.busy = True
    c.app.state.container.stick.PAUSE = 0
    st = _read(c, vol)
    assert "busy indexing" in st["job"]["error"] and _titles(c, "teensyrom") == ["Alpha"]
    fake.away = True
    c.post("/api/machines/refresh")
    st = c.get("/api/stick").json()
    assert [v["connected"] for v in st["volumes"] if v["id"] == vol] == [False]
    assert [p["connected"] for p in c.get(f"/api/games/{gid}").json()["places"]] == [True, False]
    assert c.post("/api/stick/read", json={"volumeId": vol, "allowInterrupt": True}).status_code == 400


def test_the_favorites_question_skips_the_cartridge_and_says_so(app_client, tmp_path):
    with app_client(HARDWARE_WRITES=True, TEENSYROM_URL="http://localhost:10213") as c:
        c.patch(f"/api/games/{_game(c, tmp_path, 'Alpha.prg', PRG, 'Alpha')}", json={"favorite": True})
        fake, _ = _plug(c, {"/Alpha.prg": PRG})
        got = c.portal.call(c.app.state.container.router.storage._favorites)["message"]
        assert "1 to copy" in got and "SD: not looked at" in got and fake.reads == []
