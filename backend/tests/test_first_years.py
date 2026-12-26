"""Original release years: suggested from the earliest release, and never changed without a yes."""

import time

import pytest
from test_stick import _put, _run
from test_storage import PRG, _game, _volume

from app.models.db import Game
from app.services.assembly64 import Assembly64Error
from app.services.years import first_year, names_for, spellings


def _r(name, year, n=0):
    return {"id": f"{name}{year}{n}", "category": 0, "name": name, "year": year}


SHELF = [_r("Moss Garden", 1986), _r("Moss Garden +3", 1986, 1), _r("Moss Garden", 2024), _r("Moss Garden [preview]", 1985),
         _r("Moss Garden II", 1983), _r("Rust Harbor", 1984), _r("Rust Harbor", 1991), _r("The Zinc Alley II", 1988),
         _r("The Zinc Alley II +2", 1988, 1), _r("Iron Vale", 1987), _r("Iron Vale +", 1986), _r("Iron Vale", 1987, 1)]


class Shelf:
    """The catalog finds names by how they start, like the real one."""
    down = False
    asked: list[str] = []

    async def search(self, text, kind=None, count=40):
        self.asked.append(text)
        if self.down:
            raise Assembly64Error("catalog unreachable")
        return [r for r in SHELF if r["name"].lower().startswith(text.lower())]


@pytest.fixture
def c(app_client, monkeypatch):
    monkeypatch.setattr("app.services.years.PAUSE", 0)
    with app_client(ASSEMBLY64_CLIENT_ID="test") as client:
        client.box = client.app.state.container
        client.shelf = Shelf()
        client.shelf.asked = []
        monkeypatch.setattr(client.box.catalog, "client", lambda: client.shelf)
        yield client


def _add(c, tmp_path, title, year):
    game = _game(c, tmp_path, f"{title}.prg", PRG + title.encode())
    with c.box.sf() as s:
        s.get(Game, game).year = year
        s.commit()
    return game


def _look(c):
    r = c.post("/api/years/look-up")
    assert r.status_code == 200, r.text
    end = time.monotonic() + 10
    while (st := c.get("/api/years").json())["job"]["running"]:
        assert time.monotonic() < end
        time.sleep(0.02)
    return st


def _answer(c, *keys, accept=True):
    return c.post("/api/years/answer", json={"keys": list(keys), "accept": accept}).json()


def test_names():
    assert names_for("GEOS V2.0 REU") == ["GEOS V2.0 REU", "GEOS V2.0"]
    assert names_for("Moss Garden II: The Return +5") == ["Moss Garden II: The Return", "Moss Garden II"]
    assert names_for("International Karate +") == [], "could be a game of its own or a trainer: no telling"
    assert spellings("Zinc Alley 2") == ["Zinc Alley 2", "Zinc Alley II"]


def test_the_earliest_release_of_exactly_this_title():
    assert first_year("Moss Garden", SHELF) == (1986, 3, 2), "no previews, and part two is another game"
    assert first_year("Iron Vale", SHELF) == (1987, 2, 2), "a bare + is left out"
    assert first_year("Nobody", SHELF) is None
    assert first_year("X", [_r("X", 1901), _r("X", 2999), _r("X", None)]) is None


def test_a_suggestion_changes_nothing_until_it_is_accepted(c, tmp_path):
    late = _add(c, tmp_path, "Moss Garden", 2024)
    none = _add(c, tmp_path, "Rust Harbor", None)
    right = _add(c, tmp_path, "Iron Vale", 1987)
    two = _add(c, tmp_path, "Zinc Alley 2", None)
    st = _look(c)
    got = {s["title"]: (s["year"], s["first"], s["sure"]) for s in st["suggestions"]}
    assert got == {"Moss Garden": (2024, 1986, True), "Rust Harbor": (None, 1984, False), "Zinc Alley 2": (None, 1988, True)}
    assert st["toLookUp"] == 0 and c.get(f"/api/games/{late}").json()["year"] == 2024
    keys = {s["title"]: s["key"] for s in st["suggestions"]}
    assert _answer(c, keys["Moss Garden"], "something else")["changed"] == 1
    game = c.get(f"/api/games/{late}").json()
    assert (game["year"], game["releaseYear"]) == (1986, 2024)
    left = _answer(c, keys["Rust Harbor"], accept=False)["suggestions"]
    assert [s["title"] for s in left] == ["Zinc Alley 2"] and c.get(f"/api/games/{none}").json()["year"] is None
    asked = len(c.shelf.asked)
    assert [s["title"] for s in _look(c)["suggestions"]] == ["Zinc Alley 2"] and len(c.shelf.asked) == asked, "not asked again"
    assert c.get(f"/api/games/{right}").json()["year"] == 1987 and c.get(f"/api/games/{two}").json()["year"] is None


def test_a_year_that_a_person_typed_stays(c, tmp_path):
    game = _add(c, tmp_path, "Moss Garden", 2024)
    assert c.patch(f"/api/games/{game}", json={"year": 2020}).status_code == 200
    assert _look(c)["suggestions"] == [] and not c.shelf.asked
    other = _add(c, tmp_path, "Rust Harbor", None)
    key = _look(c)["suggestions"][0]["key"]
    c.patch(f"/api/games/{other}", json={"year": 1999})           # typed after the look-up
    assert _answer(c, key)["changed"] == 0 and c.get(f"/api/games/{other}").json()["year"] == 1999


def test_games_on_the_stick_get_years_too(c):
    _put(c, {"/Usb0/Games/Moss Garden (2024).prg": PRG, "/Usb0/Games/Rust Harbor.prg": PRG + b"r"})
    vol = _volume(c)["id"]
    _run(c, vol)
    st = _look(c)
    assert {(s["title"], s["where"], s["year"]) for s in st["suggestions"]} == {("Moss Garden", "stick", 2024),
                                                                             ("Rust Harbor", "stick", None)}
    _answer(c, *(s["key"] for s in st["suggestions"]))
    assert {t["title"]: t["year"] for t in c.get("/api/stick/titles").json()["items"]} == {
        "Moss Garden": 1986, "Rust Harbor": 1984}
    files = c.get("/api/files", params={"volumeId": vol, "path": "Games"}).json()["entries"]
    assert sorted(f["year"] for f in files) == [1984, 1986]
    _run(c, vol)                                                    # reading the stick again keeps them
    assert {t["year"] for t in c.get("/api/stick/titles").json()["items"]} == {1986, 1984}


def test_a_catalog_that_is_down_is_said_and_what_was_found_stays(c, tmp_path, monkeypatch):
    for t in ("Moss Garden", "Rust Harbor", "Iron Vale", "Amber Road"):
        _add(c, tmp_path, t, None)
    c.shelf.down = True
    st = _look(c)
    assert "doesn't answer" in st["job"]["error"] and st["toLookUp"] == 4
    c.shelf.down = False
    st = _look(c)
    assert st["job"]["error"] is None and len(st["suggestions"]) == 3 and st["unknown"] == 1
    assert c.post("/api/years/look-up", headers={"X-C64-Source": "mcp"}).status_code == 403
    monkeypatch.setattr(type(c.box.catalog), "configured", property(lambda self: False))
    assert c.post("/api/years/look-up").status_code == 400


def test_every_table_is_made_at_the_start(tmp_path):
    """In a fresh process, where no service has loaded its table yet: the first start after an update."""
    import pathlib
    import re
    import sqlite3
    import subprocess
    import sys
    db = tmp_path / "old.db"
    code = f"from app.models.db import init_db; init_db('sqlite:///{db.as_posix()}')"
    subprocess.run([sys.executable, "-c", code], check=True, cwd=pathlib.Path(__file__).parents[1])
    con = sqlite3.connect(db)
    have = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    con.close()
    models = pathlib.Path(__file__).parents[1] / "app" / "models"
    want = {t for f in models.glob("*.py") for t in re.findall(r'__tablename__ = "(\w+)"', f.read_text(encoding="utf-8"))}
    assert want - have == set()
