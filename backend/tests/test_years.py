"""Release years in the lists of games: shown where they are known, and sorted by with the unknown ones last."""

import pytest
from test_stick import _put, _run
from test_storage import PRG, _game, _volume

from app.library.years import in_order, year_in
from app.models.db import Game


@pytest.fixture
def c(app_client):
    with app_client() as client:
        client.box = client.app.state.container
        yield client


def _years(rows):
    return [(r["title"], r["year"]) for r in rows]


@pytest.mark.parametrize(("path", "year"), [
    ("Games/Out Run (1987)(US Gold).d64", 1987), ("Out Run (1987)/disk1.d64", 1987), ("C:\\g\\Paperboy (1986).prg", 1986),
    ("Summer 1984.prg", None), ("1942 (Elite).d64", None), ("Old (1985)/x/y/z.prg", None), ("", None)])
def test_a_year_is_read_from_the_name_but_never_guessed(path, year):
    assert year_in(path) == year


def test_order_keeps_titles_together_and_the_unknown_last():
    rows = [("A", 1990), ("B", None), ("C", 1984), ("D", 1990)]
    assert [r[0] for r in in_order(rows, "title", lambda r: r[1])] == list("ABCD")
    assert [r[0] for r in in_order(rows, "year", lambda r: r[1])] == list("CADB")
    assert [r[0] for r in in_order(rows, "year_desc", lambda r: r[1])] == list("ADCB")


def _set_year(c, game_id, year):
    with c.box.sf() as s:
        s.get(Game, game_id).year = year
        s.commit()


def test_the_library_is_sorted_by_year_across_pages(c, tmp_path):
    for title, year in (("Alpha", 1990), ("Beta", None), ("Gamma", 1984), ("Delta", 1987)):
        _set_year(c, _game(c, tmp_path, f"{title}.prg", PRG + title.encode()), year)

    def get(**q):
        return [g["title"] for g in c.get("/api/library", params=q).json()["items"]]
    assert get() == ["Alpha", "Beta", "Delta", "Gamma"]
    assert get(sort="year") == ["Gamma", "Delta", "Alpha", "Beta"]
    assert get(sort="year_desc") == ["Alpha", "Delta", "Gamma", "Beta"]
    assert get(sort="year", limit=2, offset=2) == ["Alpha", "Beta"]
    assert get(sort="added") == ["Delta", "Gamma", "Beta", "Alpha"], "the last one added comes first"
    assert get(sort="added", limit=2, offset=2) == ["Beta", "Alpha"]
    assert all(g["addedAt"].endswith("+00:00") for g in c.get("/api/library").json()["items"])
    assert c.get("/api/library", params={"sort": "size"}).status_code == 422


def test_the_stick_shows_years_from_names_and_from_the_library(c, tmp_path):
    game = _game(c, tmp_path, "Moss Garden.prg")
    _set_year(c, game, 1985)
    _put(c, {"/Usb0/Games/Moss Garden (1999).prg": PRG, "/Usb0/Games/Rust Harbor (1988).prg": PRG + b"r",
             "/Usb0/Games/Zinc Alley (1983)/zinc alley.prg": PRG + b"z", "/Usb0/Games/Amber Road.prg": PRG + b"a"})
    vol = _volume(c)["id"]
    _run(c, vol)

    def get(**q):
        return _years(c.get("/api/stick/titles", params=q).json()["items"])
    assert dict(get()) == {"Moss Garden": 1985, "Rust Harbor": 1988, "Zinc Alley": 1983, "Amber Road": None}, \
        "the year in the library, which a person can correct, comes before the one in a file name"
    assert [t for t, _ in get(sort="year")] == ["Zinc Alley", "Moss Garden", "Rust Harbor", "Amber Road"]
    assert [t for t, _ in get(sort="year_desc", offset=1, limit=2)] == ["Moss Garden", "Zinc Alley"]
    files = {e["name"]: e["year"] for e in c.get("/api/files", params={"volumeId": vol, "path": "Games"}).json()["entries"]}
    assert files["Rust Harbor (1988).prg"] == 1988 and files["Amber Road.prg"] is None


def test_the_tidy_report_is_sorted_by_year(c, tmp_path):
    from app.services import tidy
    for name in ("Alpha (1990)(X).prg", "Beta.prg", "Gamma (1984)(Y).prg"):
        (tmp_path / name).write_bytes(PRG + name.encode())
    files = tidy.read_files(tidy.list_files([str(tmp_path)], {}, lambda: False), {}, lambda: False, lambda n: None)
    c.box.tidy._report = tidy.report(files, None, set())

    def get(sort):
        return _years(c.box.tidy.games("all", "", 0, 50, sort)["items"])
    assert get("title") == [("Alpha", 1990), ("Beta", None), ("Gamma", 1984)]
    assert [t for t, _ in get("year")] == ["Gamma", "Alpha", "Beta"]
    assert [t for t, _ in get("year_desc")] == ["Alpha", "Gamma", "Beta"]
    assert c.box.tidy.csv().splitlines()[0].endswith("Year")
