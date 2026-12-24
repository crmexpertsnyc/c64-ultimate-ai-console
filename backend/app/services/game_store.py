"""🛍 Game store: Commodore 64 games on sale from publishers and developers around the world.

Prices, covers and stock come from each shop's public product list (Big Cartel and WooCommerce product APIs, itch.io's
store feed, and two shops' category pages). The console never sells or takes payment: "Buy" opens the shop's own page.
The last good list of each shop is kept in ``<data>/game_store.json``, so one shop being down doesn't empty the store.

Newly found physical releases also appear in 🆕 What's new (source ``store:<shop>``). Shops whose robots.txt refuses
automated readers, or that block them, are only linked (``LINKS``).
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

log = logging.getLogger("c64.store")

GAP = 1.0            # seconds between pages of one shop
MAX_PAGES = 12
UA = {"User-Agent": "C64UltimateAIConsole/1.0 (+game store)"}

SHOPS: list[dict[str, Any]] = [
    {"key": "itch", "name": "itch.io developers", "country": "Worldwide", "kind": "itch",
     "home": "https://itch.io/games/store/tag-commodore-64", "url": "https://itch.io/games/store/tag-commodore-64.xml",
     "top": "https://itch.io/games/top-sellers/store/tag-commodore-64.xml"},
    {"key": "psytronik", "name": "Psytronik Software", "country": "United Kingdom", "kind": "bigcartel", "currency": "GBP",
     "home": "https://psytronik.bigcartel.com", "url": "https://psytronik.bigcartel.com/products.json"},
    {"key": "bitmapsoft", "name": "Bitmap Soft", "country": "United Kingdom", "kind": "woo",
     "home": "https://www.bitmapsoft.co.uk", "url": "https://www.bitmapsoft.co.uk/wp-json/wc/store/v1/products"},
    {"key": "thalamus", "name": "Thalamus Digital", "country": "United Kingdom", "kind": "bigcartel", "currency": "GBP",
     "home": "https://www.thalamus.shop", "url": "https://www.thalamus.shop/products.json"},
    {"key": "rgcd", "name": "RGCD", "country": "United Kingdom", "kind": "bigcartel", "currency": "GBP",
     "home": "https://rgcd.bigcartel.com", "url": "https://rgcd.bigcartel.com/products.json"},
    {"key": "tfw8b", "name": "The Future Was 8 Bit", "country": "United Kingdom", "kind": "woo", "games": True,
     "home": "https://www.tfw8b.com", "url": "https://www.tfw8b.com/wp-json/wc/store/v1/products"},
    {"key": "protovision", "name": "Protovision", "country": "Germany", "kind": "protovision", "currency": "EUR",
     "home": "https://www.protovision.games/shop/index.php?cPath=22&language=en",
     "url": "https://www.protovision.games/shop/index.php?cPath={cat}&language=en"},
    {"key": "polyplay", "name": "poly.play", "country": "Germany", "kind": "polyplay", "currency": "EUR",
     "home": "https://polyplay.xyz/Commodore-64", "url": "https://polyplay.xyz/Commodore-64"},
    {"key": "doublesided", "name": "Double Sided Games", "country": "Canada", "kind": "woo",
     "home": "https://doublesidedgames.com/shop/", "url": "https://doublesidedgames.com/wp-json/wc/store/v1/products"},
]
# Shops the console doesn't read (they refuse or block automated readers, or have no product list): links only.
LINKS = [
    {"name": "Knights of Bytes (Sam's Journey)", "country": "Germany", "url": "https://www.knightsofbytes.games/samsjourney/c64"},
    {"name": "Cronosoft", "country": "United Kingdom", "url": "https://cronosoft.fwscart.com"},
    {"name": "K&A Plus", "country": "Poland", "url": "https://ka-plus.pl"},
    {"name": "EveryGameGoing", "country": "United Kingdom", "url": "https://www.everygamegoing.com"},
]
LABELS = {f"store:{s['key']}": s["name"] for s in SHOPS}

_C64 = re.compile(r"\b(?:c-?64|commodore\s*-?64|thec64)", re.I)
_NOT_GAME = re.compile(r"\b(?:tee|t-?shirts?|hoodie|mugs?|posters?|prints?|stickers?|badges?|soundtrack|ost|vinyl|records?|"
                       r"audio cd|packaging|upgrade pack|books?|magazines?|fanzine|artbook|volume \d+|"
                       r"cables?|adapters?|pcbs?|(?:cartridge|tape|disk) cases?|"
                       r"gift (?:card|voucher)|sd2iec|deadtest|destestmax|scart|keyring|mouse ?mat|joysticks?|switcher)\b", re.I)
_FORMATS = (("Cartridge", r"cartridges?|modul\b|carts?\b"), ("Disk", r"disks?|diskette|floppy|5[.,]25|3[.,]5"),
            ("Tape", r"tapes?|cassettes?|kassette"), ("USB", r"usb"), ("Digital", r"digital|downloads?"))


def _plain(fragment: str | None, limit: int = 300) -> str:
    # Descriptions can be HTML inside HTML-escaped text: unescape after removing the tags.
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _https(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    url = "https:" + url if url.startswith("//") else url
    return url if urlparse(url).scheme == "https" and urlparse(url).hostname else None


def _number(text: Any) -> float | None:
    m = re.search(r"\d[\d.,]*", str(text or ""))
    if not m:
        return None
    n = m.group(0).rstrip(".,")
    if re.search(r",\d{1,2}$", n):                       # 1.234,50
        n = n.replace(".", "").replace(",", ".")
    try:
        return float(n.replace(",", ""))
    except ValueError:
        return None


def _iso(value: str | None) -> str | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    return (d if d.tzinfo else d.replace(tzinfo=UTC)).astimezone(UTC).isoformat()


def _item(shop: dict[str, Any], *, title: str, url: str, price: float | None, currency: str | None, image: str | None,
          images: list[str] | None = None, tags: str = "", full: float | None = None, stock: str = "in", text: str = "",
          released: str | None = None, maker: str | None = None, digital: bool = False) -> dict[str, Any] | None:
    title, url = _plain(title, 200), html.unescape(url or "")
    if not title or not _https(url):
        return None
    if re.search(r"pre-?order|vorbestell|coming soon", title, re.I) and stock == "in":
        stock = "preorder"
    formats = [name for name, words in _FORMATS if re.search(rf"\b(?:{words})", f"{title} {tags}", re.I)]
    if digital and "Digital" not in formats:
        formats.append("Digital")
    pics = [p for p in dict.fromkeys(_https(html.unescape(i or "")) for i in [image, *(images or [])]) if p]
    return {"id": hashlib.sha1(url.encode()).hexdigest()[:12], "shop": shop["key"], "maker": maker or shop["name"],
            "title": title, "url": url, "price": price or None, "fullPrice": full if full and price and full > price else None,
            "currency": currency, "image": pics[0] if pics else None, "images": pics[:6], "formats": formats, "stock": stock,
            "text": _plain(text), "released": released}


def parse_bigcartel(shop: dict[str, Any], body: str) -> list[dict[str, Any] | None]:
    out = []
    for p in json.loads(body):
        tags = " · ".join(str(c.get("name")) for c in p.get("categories") or [])
        name = str(p.get("name") or "")
        if not _C64.search(name) and not re.search(r"(?:^|· )c-?64(?: disks| cartridges| tapes)?(?: ·|$)", tags, re.I):
            continue
        if _NOT_GAME.search(name) or re.search(r"vinyl|books|magazine|merch|clothing", tags, re.I):
            continue
        pics = [i.get("url") for i in p.get("images") or []]
        out.append(_item(shop, title=name, url=urljoin(shop["home"], p.get("url") or ""), price=_number(p.get("price")),
                         currency=shop["currency"], full=_number(p.get("default_price")) if p.get("on_sale") else None,
                         image=pics[0] if pics else None, images=pics, text=p.get("description") or "",
                         stock={"active": "in", "coming-soon": "preorder"}.get(p.get("status"), "out"),
                         released=_iso(p.get("created_at"))))
    return out


def parse_woo(shop: dict[str, Any], body: str) -> list[dict[str, Any] | None]:
    out = []
    for p in json.loads(body):
        cats = [html.unescape(str(c.get("name"))) for c in p.get("categories") or []]
        tags, name = " · ".join(cats), html.unescape(str(p.get("name") or ""))
        if not _C64.search(f"{name} {tags}") or _NOT_GAME.search(name) or (shop.get("games") and "Games" not in cats):
            continue
        pr = p.get("prices") or {}
        unit = 10 ** int(pr.get("currency_minor_unit", 2))
        low = (pr.get("price_range") or {}).get("min_amount") or pr.get("price")
        pics = [i.get("src") for i in p.get("images") or []]
        out.append(_item(shop, title=name, url=p.get("permalink") or "", price=int(low) / unit if low else None,
                         currency=pr.get("currency_code"),
                         full=int(pr["regular_price"]) / unit if pr.get("regular_price") else None,
                         image=pics[0] if pics else None, images=pics, stock="in" if p.get("is_in_stock", True) else "out",
                         text=p.get("short_description") or p.get("description") or ""))
    return out


def parse_itch(shop: dict[str, Any], body: str) -> list[dict[str, Any] | None]:
    out = []
    for it in ET.fromstring(body.encode()).iter("item"):
        def tag(name: str, it: ET.Element = it) -> str:
            return (it.findtext(name) or "").strip()
        price = _number(tag("price"))
        if not price:                                    # free games are in What's new, not in the store
            continue
        link = tag("link")
        maker = (urlparse(link).hostname or "").split(".")[0].replace("-", " ").title()
        out.append(_item(shop, title=tag("plainTitle") or tag("title"), url=link, price=price, currency=tag("currency") or "USD",
                         full=_number(tag("fullPrice")), image=tag("imageurl"), text=tag("description"), digital=True,
                         released=_iso(tag("pubDate")), maker=maker))
    return out


def parse_protovision(shop: dict[str, Any], body: str, digital: bool = False) -> list[dict[str, Any] | None]:
    out = []
    for row in re.findall(r'class="productPreviewImage">(.*?)(?=class="productPreviewImage">|\Z)', body, re.S):
        head = re.search(r'<h2><a href="([^"]+)">(.*?)</a></h2>', row, re.S)
        if not head or _NOT_GAME.search(head.group(2)):
            continue
        price = re.search(r'<p class="price">(.*?)</p>', row, re.S)
        amounts = [_number(a) for a in re.findall(r"\d[\d.,]*(?=\s*EUR)", price.group(1))] if price else []
        img = re.search(r'<img src="([^"]+)"', row)
        pic = img.group(1).replace("/thumbnail_images/", "/info_images/") if img else None
        # sale: "Our previous price 5,00 EUR … Now only 3,00 EUR … you save"
        full, now = (amounts[0], amounts[1]) if len(amounts) > 1 else (None, next(iter(amounts), None))
        out.append(_item(shop, title=head.group(2), url=head.group(1), price=now, full=full,
                         currency=shop["currency"], image=pic, digital=digital))
    return out


def parse_polyplay(shop: dict[str, Any], body: str) -> list[dict[str, Any] | None]:
    out = []
    for m in re.finditer(r'itemprop="name">\s*<a href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=itemprop="name">\s*<a |\Z)', body, re.S):
        price = re.search(r'itemprop="price" content="([\d.]+)"', m.group(3))
        if not price or _NOT_GAME.search(_plain(m.group(2))) or re.search(r"memories of", m.group(2), re.I):
            continue
        before = body[max(0, m.start() - 6000):m.start()]
        img = re.findall(r'itemprop="image" content="([^"]+)"', before)
        ribbon = re.findall(r'productbox-ribbon">\s*([^<]*?)\s*<', before)
        out.append(_item(shop, title=m.group(2), url=m.group(1), price=float(price.group(1)), currency=shop["currency"],
                         image=img[-1] if img else None,
                         stock="out" if ribbon and re.search(r"ausverkauft|sold out", ribbon[-1], re.I) else "in"))
    return out


class GameStore:
    def __init__(self, data_path, news=None, http=None, gap: float = GAP):  # noqa: ANN001
        self.data_path, self.news, self._http, self.gap = data_path, news, http, gap
        self._lock = asyncio.Lock()
        self._data: dict[str, Any] | None = None

    @property
    def _file(self) -> Path:
        return Path(self.data_path()) / "game_store.json"

    @property
    def data(self) -> dict[str, Any]:
        if self._data is None:
            try:
                self._data = json.loads(self._file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._data = {"items": [], "shops": {}}
        return self._data

    def _save(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._file)

    # ------------------------------------------------------------ reading the shops
    async def _get(self, client: httpx.AsyncClient, url: str) -> str:
        r = await client.get(url)
        r.raise_for_status()
        return r.content[:8_000_000].decode(r.charset_encoding or "utf-8", "replace")

    async def _read(self, client: httpx.AsyncClient, shop: dict[str, Any]) -> list[dict[str, Any]]:
        kind, out = shop["kind"], []
        if kind == "bigcartel":
            out = parse_bigcartel(shop, await self._get(client, shop["url"]))
        elif kind == "protovision":
            for cat, digital in ((22, False), (23, True)):
                for page in range(1, MAX_PAGES + 1):
                    body = await self._get(client, shop["url"].format(cat=cat) + (f"&page={page}" if page > 1 else ""))
                    out += parse_protovision(shop, body, digital)
                    if f"page={page + 1}" not in body:
                        break
                    await asyncio.sleep(self.gap)
        else:
            for page in range(1, MAX_PAGES + 1):
                if kind == "polyplay":
                    body = await self._get(client, shop["url"] + (f"_s{page}" if page > 1 else ""))
                    out += parse_polyplay(shop, body)
                    more = f"_s{page + 1}" in body
                elif kind == "woo":
                    body = await self._get(client, f"{shop['url']}?per_page=100&page={page}")
                    out += parse_woo(shop, body)
                    more = len(json.loads(body)) == 100
                else:
                    body = await self._get(client, shop["url"] + (f"?page={page}" if page > 1 else ""))
                    out += parse_itch(shop, body)
                    more = body.count("<item>") >= 30
                if not more:
                    break
                await asyncio.sleep(self.gap)
        items = list({i["id"]: i for i in out if i}.values())
        if shop.get("top"):
            top = [i["id"] for i in parse_itch(shop, await self._get(client, shop["top"])) if i]
            for i in items:
                i["rank"] = top.index(i["id"]) + 1 if i["id"] in top else None
        return items

    async def refresh(self) -> dict[str, Any]:
        """Read every shop now (shops side by side, one page at a time each)."""
        async with self._lock:
            now = datetime.now(UTC)
            async with (self._http or (lambda: httpx.AsyncClient(timeout=30, follow_redirects=True, headers=UA)))() as client:
                results = await asyncio.gather(*(self._read(client, s) for s in SHOPS), return_exceptions=True)
            old = {i["id"]: i for i in self.data["items"]}
            items, shops, fresh = [], {}, []
            for shop, got in zip(SHOPS, results, strict=True):
                before = self.data["shops"].get(shop["key"]) or {}
                error = f"{type(got).__name__}: {str(got)[:120]}" if isinstance(got, BaseException) else None
                if error is None and not got and before.get("count"):
                    error = "the shop's page changed: no games found"
                if error:                                  # keep what we knew
                    log.info("store %s failed: %s", shop["name"], error)
                    kept = [i for i in old.values() if i["shop"] == shop["key"]]
                    items += kept
                    shops[shop["key"]] = {**before, "count": len(kept), "error": error}
                    continue
                for i in got:
                    prev = old.get(i["id"])
                    # the first look at a shop is its existing range, not news
                    i["seen"] = prev["seen"] if prev else now.isoformat() if before.get("checkedAt") else None
                    if not prev and (i["seen"] or i["released"]):
                        fresh.append(i)
                items += got
                shops[shop["key"]] = {"count": len(got), "checkedAt": now.isoformat(), "error": None}
            self._data = {"items": items, "shops": shops}
            await asyncio.to_thread(self._save)
            added = self._announce(fresh, now)
            return {"items": len(items), "new": added, "errors": {k: v["error"] for k, v in shops.items() if v.get("error")}}

    def _announce(self, fresh: list[dict[str, Any]], now: datetime) -> int:
        """Physical and publisher releases → 🆕 What's new. (itch.io has its own feed there.)"""
        if self.news is None:
            return 0
        rows = []
        for i in fresh:
            when = datetime.fromisoformat(i["released"] or i["seen"])
            if i["shop"] == "itch" or when < now - timedelta(days=60):
                continue
            price = f"{i['price']:.2f} {i['currency']}" if i["price"] else ""
            rows.append({"guid": i["url"], "source": f"store:{i['shop']}", "kind": "release", "category": "game",
                         "title": i["title"], "url": i["url"], "image": i["image"], "summary": i["text"], "author": i["maker"],
                         "release_type": " · ".join(x for x in (price, "/".join(i["formats"])) if x)[:60] or None,
                         "published_at": when})
        return len(self.news.store_items(rows)) if rows else 0

    # ------------------------------------------------------------ for the page
    def catalog(self) -> dict[str, Any]:
        d = self.data
        shops = [{k: s[k] for k in ("key", "name", "country", "home")} | {"count": 0, "checkedAt": None, "error": None}
                 | (d["shops"].get(s["key"]) or {}) for s in SHOPS]
        return {"items": sorted(d["items"], key=lambda i: i["released"] or i["seen"] or "", reverse=True),
                "shops": shops, "links": LINKS, "loading": self._lock.locked()}


def attach(container) -> GameStore:  # noqa: ANN001
    return GameStore(lambda: container.config.settings.data_path, container.news)
