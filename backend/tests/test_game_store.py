# ruff: noqa: E501  (samples are kept as the shops send them)
"""🛍 Game store: reading the shops, keeping the last good list, and new releases in What's new."""
import json
from datetime import UTC, datetime, timedelta

import httpx

from app.services.game_store import SHOPS, GameStore, parse_bigcartel, parse_itch, parse_polyplay, parse_protovision, parse_woo

BY = {s["key"]: s for s in SHOPS}
NEW = (datetime.now(UTC) - timedelta(days=3)).isoformat()
CARTEL = json.dumps([
    {"name": "VAN HELSING (C64 Cartridge) PRE-ORDER", "url": "/product/vh", "status": "active", "price": 49.99, "default_price": 49.99, "on_sale": False,
     "created_at": NEW, "description": "Hunt &lt;b&gt;vampires&lt;/b&gt;", "images": [{"url": "https://a.example/1.jpg"}, {"url": "https://a.example/2.gif"}], "categories": [{"name": "C64"}]},
    {"name": "Eye Of The Gods (C64)", "url": "/product/eye", "status": "sold-out", "price": 6, "default_price": 8.99, "on_sale": True, "created_at": "2021-01-01T00:00:00Z", "images": [], "categories": []},
    {"name": "C64 Logo Tee", "url": "/product/tee", "status": "active", "price": 15, "images": [], "categories": [{"name": "C64"}]},
    {"name": "Sub Hunter (Amstrad CPC)", "url": "/product/sub", "status": "active", "price": 9, "images": [], "categories": [{"name": "Amstrad CPC"}]}])
WOO = json.dumps([
    {"name": "Lost Souls &#8211; C64", "permalink": "https://www.bitmapsoft.co.uk/product/lost/", "is_in_stock": True, "categories": [{"name": "C64"}], "images": [{"src": "https://b.example/l.png"}],
     "short_description": "<p>System: C64</p>", "prices": {"price": "4000", "regular_price": "5000", "currency_code": "GBP", "currency_minor_unit": 2}},
    {"name": "Arlo", "permalink": "https://www.bitmapsoft.co.uk/product/arlo/", "categories": [{"name": "Spectrum 48k/128k"}], "prices": {"price": "1000"}}])
ITCH = """<?xml version="1.0"?><rss><channel>
<item><plainTitle>Millie and Molly (C64)</plainTitle><title>x</title><imageurl>https://i.example/m.png</imageurl><price>$0.99</price><currency>USD</currency><fullPrice>$1.99</fullPrice><link>https://thalamusdigital.itch.io/millie-and-molly</link><description>Two sisters</description><pubDate>Tue, 04 Feb 2020 09:02:47 GMT</pubDate></item>
<item><plainTitle>Free game</plainTitle><price>$0.00</price><link>https://x.itch.io/free</link></item></channel></rss>"""
PTV = """<table><tr><td class="productPreviewImage"><a href="x"><img src="https://www.protovision.games/shop/images/product_images/thumbnail_images/9_0.png" /></a></td><td><h2><a href="https://www.protovision.games/shop/product_info.php?products_id=9">Steel Ranger 2</a></h2><p class="price"><small>Our previous price </small>1.050,00 EUR Now only 45,00 EUR you save 10 %</p></td></tr>
<tr><td class="productPreviewImage"><a href="x"><img src="https://www.protovision.games/a.png" /></a></td><td><h2><a href="https://www.protovision.games/shop/product_info.php?products_id=10">SCART cable</a></h2><p class="price">3,00 EUR</p></td></tr></table>"""
POLY = """<div class="ribbon productbox-ribbon"> Auf Lager </div><meta itemprop="image" content="https://p.example/a.jpg"><div itemprop="name"> <a href="https://polyplay.xyz/Boom" class="x"> Boom - Special Edition (Modul) </a><meta itemprop="price" content="42.00">
<div class="ribbon productbox-ribbon"> Ausverkauft </div><meta itemprop="image" content="https://p.example/b.jpg"><div itemprop="name"> <a href="https://polyplay.xyz/Trap" class="x"> Trap Them </a><meta itemprop="price" content="15.00">"""


def test_each_shop_is_understood():
    a, b = [i for i in parse_bigcartel(BY["psytronik"], CARTEL) if i]              # no T-shirts, no other computers
    assert (a["price"], a["currency"], a["stock"], a["formats"], a["url"]) == (49.99, "GBP", "preorder", ["Cartridge"], "https://psytronik.bigcartel.com/product/vh")
    assert len(a["images"]) == 2 and b["stock"] == "out" and (b["price"], b["fullPrice"]) == (6, 8.99)
    [w] = parse_woo(BY["bitmapsoft"], WOO)
    assert (w["title"], w["price"], w["fullPrice"], w["text"]) == ("Lost Souls – C64", 40, 50, "System: C64")
    [i] = parse_itch(BY["itch"], ITCH)                                             # free games aren't for sale
    assert (i["price"], i["fullPrice"], i["maker"], i["formats"]) == (0.99, 1.99, "Thalamusdigital", ["Digital"])
    [p] = parse_protovision(BY["protovision"], PTV)
    assert (p["price"], p["fullPrice"]) == (45, 1050) and "/info_images/" in p["image"]
    x, y = parse_polyplay(BY["polyplay"], POLY)
    assert (x["price"], x["stock"], x["image"], x["formats"]) == (42, "in", "https://p.example/a.jpg", ["Cartridge"]) and y["stock"] == "out"


def test_only_secure_links_are_offered():
    bad = json.dumps([{"name": "Trick (C64)", "url": "javascript:alert(1)", "status": "active", "price": 5, "images": [{"url": "http://a.example/x.png"}]}])
    assert parse_bigcartel(BY["psytronik"], bad) == [None]


def _http(down=()):
    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if any(d in u for d in down):
            return httpx.Response(503)
        for part, body in (("psytronik", CARTEL), ("bigcartel", "[]"), ("thalamus.shop", "[]"), ("bitmapsoft", WOO), ("wp-json", "[]"), ("itch.io", ITCH), ("protovision", PTV), ("polyplay", POLY)):
            if part in u:
                return httpx.Response(200, text=body)
        return httpx.Response(404)
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_store_keeps_what_it_knew_and_tells_whats_new(app_client):
    with app_client() as c:
        store: GameStore = c.app.state.container.game_store
        store.gap = 0
        assert c.get("/api/store").json()["items"] == []
        store._http = _http()
        r = c.post("/api/store/refresh").json()
        assert r["items"] == 7 and r["errors"] == {} and r["new"] == 1              # only the release from this week is news
        rel = c.get("/api/news", params={"kind": "release"}).json()["items"]
        assert [(n["sourceLabel"], n["releaseType"]) for n in rel] == [("Psytronik Software", "49.99 GBP · Cartridge")]
        assert c.post("/api/store/refresh").json()["new"] == 0
        store._http = _http(down=("psytronik",))                                   # one shop down: its games stay
        r = c.post("/api/store/refresh").json()
        assert r["items"] == 7 and list(r["errors"]) == ["psytronik"]
        d = c.get("/api/store").json()
        shop = next(s for s in d["shops"] if s["key"] == "psytronik")
        assert shop["count"] == 2 and shop["error"] and shop["country"] == "United Kingdom"
        assert next(i for i in d["items"] if i["shop"] == "itch")["rank"] == 1 and d["links"]
        assert len(GameStore(store.data_path).catalog()["items"]) == 7              # saved to disk
