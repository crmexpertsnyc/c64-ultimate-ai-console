"""Knowledge shared between people: results as a file, own reviews, and challenges on this console.

A shared file holds results and nothing else: the file's fingerprint, the title, whether it worked, product, firmware and
month. No name, path, address, picture or game. What someone else says is kept apart from what was tried here, waits for a
yes, can be taken back as a whole, and never becomes a setting: recommendations read only text from it.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app.library.titles import title_key
from app.models.community import Challenge, ChallengeScore, Review, SharedBatch
from app.models.compat import CompatEntry
from app.models.db import Game, Profile, Rating
from app.profiles import profile_id

from .compat import rule_for

FORMAT, VERSION = "retropilot-results", 1
MOST, MOST_BYTES, MOST_WAITING = 500, 1_000_000, 20
FEW = 5  # below this many results the numbers say little
PER_HOUR = 10  # files one sender may leave at the exchange point
FIELDS = {"id", "sha256", "title", "worked", "product", "firmware", "method", "format", "kind", "month", "needs", "note"}
METHODS = {
    "run_prg", "load_prg", "run_crt", "sid", "mod", "t64_extract", "p00_extract", "mount_and_load", "mount_only", "dma_first_prg",
}  # fmt: skip
# Anything in free text that can point at a person, a computer or a place on it.
PRIVATE = re.compile(
    r"(?i)(?:[a-z]:[\\/]\S*|\\\\\S+|(?<!\w)/(?:home|users|mnt|media|volumes|usb|root)\S*|https?://\S+|\S+@\S+\.\S+"
    r"|\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b|\b(?:[0-9a-f]{0,4}:){3,}[0-9a-f]{0,4}\b|\b\S+\.(?:local|lan|home)\b"
    r"|\b(?:sk|pk|ghp|key|token)[-_]\S{8,}|\b(?:pass(?:word|wort)?|token|key)\s*[:=]\s*\S+)"
)


class CommunityError(ValueError):
    pass


def plain(text: Any, most: int) -> str:
    """One line of printable text without anything private; people's text is data, never markup."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(text or ""))
    return re.sub(r"\s+", " ", PRIVATE.sub("…", text)).strip()[:most]


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _digest(results: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(sorted(r["id"] for r in results)).encode()).hexdigest()


def check_file(doc: Any) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """The usable results of a file, and how many were left out for what reason. The file is never trusted."""
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise CommunityError("This is not a file with shared results.")
    if doc.get("version") != VERSION:
        raise CommunityError("This file was made by another version of the app, so it can't be read here.")
    rows = doc.get("results")
    if not isinstance(rows, list) or len(rows) > MOST:
        raise CommunityError(f"A file can hold up to {MOST} results.")
    out, left, seen, about = [], Counter(), set(), set()
    for r in rows:
        ok = (
            isinstance(r, dict)
            and re.fullmatch(r"[0-9a-f]{64}", str(r.get("sha256")))
            and re.fullmatch(r"[0-9a-f]{16}", str(r.get("id")))
            and isinstance(r.get("worked"), bool)
            and r.get("kind") in ("hardware", "simulator")
            and re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", str(r.get("month")))
            and plain(r.get("title"), 120)
        )
        if not ok:
            left["unreadable"] += 1
            continue
        clean = {
            "id": r["id"],
            "sha256": r["sha256"],
            "title": plain(r["title"], 120),
            "worked": r["worked"],
            "kind": r["kind"],
            "month": r["month"],
            "product": plain(r.get("product"), 60) or None,
            "firmware": plain(r.get("firmware"), 20) or None,
            "method": r.get("method") if r.get("method") in METHODS else None,
            "format": plain(r.get("format"), 6).lower() or None,
            "needs": [plain(x, 100) for x in r["needs"][:8]] if isinstance(r.get("needs"), list) else [],
            "note": plain(r.get("note"), 300) or None,
        }
        # One sender counts once per file, product, firmware and outcome, however often the line is repeated.
        same = (clean["sha256"], clean["worked"], clean["product"], clean["firmware"])
        if clean["id"] in seen or same in about:
            left["double"] += 1
            continue
        seen.add(clean["id"])
        about.add(same)
        out.append(clean)
    if not out:
        raise CommunityError("There is no usable result in this file.")
    return out, dict(left)


class Community:
    def __init__(self, container):  # noqa: ANN001
        self.c = container
        self.sf = container.sf
        self._sent: dict[str, list[float]] = defaultdict(list)
        container.achievements.on_values.append(self._score)

    # ------------------------------------------------------------ sharing
    def share(self, notes: bool = False, game_id: int | None = None) -> dict[str, Any]:
        """Exactly what the file holds. Showing it and saving it are the same thing; nothing is sent."""
        sha = self._sha(game_id) if game_id is not None else None
        with self.sf() as s:
            q = select(CompatEntry).where(
                CompatEntry.source == "you",
                CompatEntry.withdrawn.is_(False),
                CompatEntry.sha256.is_not(None),
                CompatEntry.worked.is_not(None),
                CompatEntry.kind.in_(("hardware", "simulator")),
            )
            if game_id is not None:
                q = q.where(CompatEntry.sha256 == sha)
            rows, seen = [], set()
            for r in s.scalars(q.order_by(CompatEntry.at.desc(), CompatEntry.id.desc())):
                same = (r.sha256, r.worked, r.product, r.firmware)
                if same in seen or len(rows) >= MOST:
                    continue
                seen.add(same)
                at = _aware(r.at)
                line = {
                    # The same result keeps its number, so sending it twice counts once. It can't be turned back into a time.
                    "id": hashlib.sha256(f"{r.sha256}|{r.worked}|{r.firmware}|{at.isoformat()}".encode()).hexdigest()[:16],
                    "sha256": r.sha256,
                    "title": plain(r.title, 120),
                    "worked": r.worked,
                    "kind": r.kind,
                    "month": f"{at:%Y-%m}",
                    "product": plain(r.product, 60) or None,
                    "firmware": plain(r.firmware, 20) or None,
                    "method": r.method if r.method in METHODS else None,
                    "format": r.format,
                    "needs": [
                        f"{i}: {plain(v, 40)}" for c, x in (r.settings or {}).items() for i, v in x.items() if rule_for(c, i)
                    ],
                    "note": (plain(r.note, 300) or None) if notes else None,
                }
                rows.append({k: v for k, v in line.items() if v not in (None, [])})
        return {"format": FORMAT, "version": VERSION, "results": rows}

    def _sha(self, game_id: int) -> str | None:
        """The file a start uses: results are kept for exactly that one."""
        return self.c.compat._facts(game_id)["sha"]

    def bring_in(self, doc: Any, name: str = "", via: str = "file") -> dict[str, Any]:
        results, left = check_file(doc)
        digest = _digest(results)
        receipt = secrets.token_urlsafe(18)
        with self.sf() as s:
            if old := s.scalars(select(SharedBatch).where(SharedBatch.digest == digest)).first():
                if old.state != "undone" or via == "point":
                    return {**self._batch(old), "already": True}
                old.state = "waiting"  # taken back earlier, brought in again on purpose
                s.commit()
                return self._batch(old)
            if s.scalar(select(func.count(SharedBatch.id)).where(SharedBatch.state == "waiting")) >= MOST_WAITING:
                raise CommunityError("Many files are waiting for an answer already. Answer those first.")
            mine = {
                i
                for b in s.scalars(select(SharedBatch).where(SharedBatch.state.in_(("waiting", "used"))))
                for i in (r["id"] for r in b.results)
            } | {r["id"] for r in self.share()["results"]}
            fresh = [r for r in results if r["id"] not in mine]
            if len(fresh) < len(results):
                left["known"] = len(results) - len(fresh)
            if not fresh:
                raise CommunityError("Everything in this file is here already.")
            row = SharedBatch(
                digest=digest,
                receipt=hashlib.sha256(receipt.encode()).hexdigest() if via == "point" else "",
                name=plain(name, 80),
                via=via,
                results=fresh,
                left_out=left,
            )
            s.add(row)
            s.commit()
            out = self._batch(row)
        self.c.hub.publish("shared", {"waiting": self.waiting()})
        return {**out, "receipt": receipt} if via == "point" else out

    def waiting(self) -> int:
        with self.sf() as s:
            return s.scalar(select(func.count(SharedBatch.id)).where(SharedBatch.state == "waiting")) or 0

    @staticmethod
    def _batch(b: SharedBatch) -> dict[str, Any]:
        return {
            "id": b.id,
            "name": b.name,
            "via": b.via,
            "state": b.state,
            "count": len(b.results),
            "leftOut": b.left_out,
            "at": _aware(b.at).isoformat(),
            "results": b.results,
        }

    def batches(self) -> list[dict[str, Any]]:
        with self.sf() as s:
            return [self._batch(b) for b in s.scalars(select(SharedBatch).order_by(SharedBatch.id.desc()).limit(100))]

    def answer(self, batch_id: int, use: bool) -> dict[str, Any]:
        """Yes: the results count as reported by others. No: they are kept out."""
        with self.sf() as s:
            b = s.get(SharedBatch, batch_id)
            if b is None:
                raise LookupError("There is no such file here.")
            if b.state != "waiting":
                raise CommunityError("This file was answered already.")
            b.state = "used" if use else "refused"
            for r in b.results if use else ():
                note = "; ".join(
                    x for x in (f"Settings they used: {', '.join(r['needs'])}" if r["needs"] else "", r["note"]) if x
                )
                s.add(
                    CompatEntry(
                        sha256=r["sha256"],
                        title=r["title"],
                        title_key=title_key(r["title"])[:255],
                        kind="community",
                        worked=r["worked"],
                        product=r["product"],
                        firmware=r["firmware"],
                        method=r["method"],
                        format=r["format"],
                        settings={},  # words only: what others share never becomes a setting
                        note=(("Tried on the simulator. " if r["kind"] == "simulator" else "") + note)[:500] or None,
                        source=f"Shared results {b.id}",
                        at=datetime.strptime(r["month"], "%Y-%m").replace(tzinfo=UTC),
                    )
                )
            s.commit()
            out = self._batch(b)
        self.c.hub.publish("shared", {"waiting": self.waiting()})
        return out

    def undo(self, batch_id: int, receipt: str | None = None) -> dict[str, Any]:
        """Takes a whole file back. With a receipt: by whoever sent it."""
        with self.sf() as s:
            b = s.get(SharedBatch, batch_id)
            wrong = receipt is not None and (
                b is None or not b.receipt or not secrets.compare_digest(b.receipt, hashlib.sha256(receipt.encode()).hexdigest())
            )
            if b is None or wrong:
                raise LookupError("There is no such file here.")
            for r in s.scalars(select(CompatEntry).where(CompatEntry.source == f"Shared results {b.id}")):
                r.withdrawn = True
            b.state = "undone"
            s.commit()
            return self._batch(b)

    def allowed(self, sender: str) -> bool:
        """At most ten files an hour from one sender at the exchange point."""
        now = time.monotonic()
        self._sent = defaultdict(list, {k: v for k, v in self._sent.items() if v[-1] > now - 3600})
        times = [t for t in self._sent[sender] if t > now - 3600]
        if len(times) >= PER_HOUR:
            return False
        self._sent[sender] = [*times, now]
        return True

    def published(self) -> dict[str, Any]:
        """What the exchange point hands out: results a person here said yes to, without who sent them."""
        with self.sf() as s:
            rows = [r for b in s.scalars(select(SharedBatch).where(SharedBatch.state == "used")) for r in b.results]
        return {"format": FORMAT, "version": VERSION, "results": rows[-MOST:]}

    # ------------------------------------------------------------ numbers
    def numbers(self, game_id: int) -> dict[str, Any]:
        """How often this exact game worked, apart per kind of evidence and always with how many results there are."""
        sha = self._sha(game_id)
        with self.sf() as s:
            rows = list(
                s.scalars(
                    select(CompatEntry).where(
                        CompatEntry.sha256 == sha, CompatEntry.withdrawn.is_(False), CompatEntry.worked.is_not(None)
                    )
                )
            )
        out = {}
        for key, kind in (("here", "hardware"), ("simulator", "simulator"), ("others", "community")):
            some = [r for r in rows if r.kind == kind]
            out[key] = {"worked": sum(bool(r.worked) for r in some), "of": len(some), "files": len({r.source for r in some})}
        words = []
        names = {"here": "On this console", "simulator": "On the simulator", "others": "Reported by others"}
        for key, x in out.items():
            if x["of"]:
                src = f", from {x['files']} shared {'file' if x['files'] == 1 else 'files'}" if key == "others" else ""
                words.append(
                    f"{names[key]}: worked {x['worked']} of {x['of']} times{src}{' (few results)' if x['of'] < FEW else ''}."
                )
        return {**out, "text": " ".join(words) or "Nobody has reported how this game runs yet.", "few": FEW}

    # ------------------------------------------------------------ reviews
    def review(self, game_id: int, text: str) -> dict[str, Any]:
        text = "".join(ch for ch in text if ch.isprintable() or ch == "\n").strip()[:2000]
        with self.sf() as s:
            g = s.get(Game, game_id)
            if g is None:
                raise LookupError("This game is not in the library any more.")
            key = title_key(g.title)[:255]
            row = s.scalars(select(Review).where(Review.profile_id == profile_id(), Review.title_key == key)).first()
            if row and not text:
                s.delete(row)
            elif row:
                row.text, row.at = text, datetime.now(UTC)
            elif text:
                s.add(Review(profile_id=profile_id(), title_key=key, title=g.title[:255], text=text))
            s.commit()
        return self.reviews(game_id)

    def reviews(self, game_id: int) -> dict[str, Any]:
        with self.sf() as s:
            g = s.get(Game, game_id)
            if g is None:
                raise LookupError("This game is not in the library any more.")
            key, people = title_key(g.title)[:255], {p.id: p for p in s.scalars(select(Profile))}
            thumbs = {
                r.profile_id: r.value for r in s.scalars(select(Rating).where(Rating.title_key == key)) if r.profile_id in people
            }
            items = [
                {
                    "mine": r.profile_id == profile_id(),
                    "name": people[r.profile_id].name,
                    "emoji": people[r.profile_id].emoji,
                    "text": r.text,
                    "thumb": thumbs.get(r.profile_id, 0),
                    "at": _aware(r.at).isoformat(),
                }
                for r in s.scalars(select(Review).where(Review.title_key == key).order_by(Review.at.desc()))
                if r.profile_id in people
            ]
        return {"items": items, "up": sum(v > 0 for v in thumbs.values()), "down": sum(v < 0 for v in thumbs.values())}

    # ------------------------------------------------------------ challenges
    def begin(self, game_id: int, metric: str, days: int, title: str = "") -> dict[str, Any]:
        with self.sf() as s:
            g = s.get(Game, game_id)
            if g is None:
                raise LookupError("This game is not in the library any more.")
            now = datetime.now(UTC)
            running = s.scalar(
                select(func.count(Challenge.id)).where(
                    Challenge.game_id == game_id, Challenge.metric == metric, Challenge.ends_at > now
                )
            )
            if running:
                raise CommunityError("There is already a challenge like this for this game.")
            what = "Highest score" if metric == "score" else "Furthest level"
            row = Challenge(
                game_id=game_id,
                profile_id=profile_id(),
                metric=metric,
                title=plain(title, 80) or f"{what} in {g.title}"[:80],
                starts_at=now,
                ends_at=now + timedelta(days=days),
            )
            s.add(row)
            s.commit()
            return self._challenge(s, row)

    def end(self, challenge_id: int, delete: bool = False) -> None:
        """Ends it now; the result stays. ``delete``: also removes it. Only for the person who set it."""
        with self.sf() as s:
            row = s.get(Challenge, challenge_id)
            if row is None or row.profile_id != profile_id():
                raise LookupError("There is no such challenge of yours.")
            if delete:
                for x in s.scalars(select(ChallengeScore).where(ChallengeScore.challenge_id == row.id)):
                    s.delete(x)
                s.delete(row)
            elif _aware(row.ends_at) > datetime.now(UTC):
                row.ends_at = datetime.now(UTC)
            s.commit()

    def _score(self, game_id: int, pid: int, values: dict[str, int], source: str) -> None:
        """Called with each value read twice from the screen of a game that is being played."""
        with self.sf() as s:
            now, changed = datetime.now(UTC), False
            for ch in s.scalars(select(Challenge).where(Challenge.game_id == game_id, Challenge.ends_at > now)):
                value = values.get(ch.metric)
                if not value:
                    continue
                row = s.scalars(
                    select(ChallengeScore).where(ChallengeScore.challenge_id == ch.id, ChallengeScore.profile_id == pid)
                ).first()
                if row is None:
                    s.add(ChallengeScore(challenge_id=ch.id, profile_id=pid, value=value, source=source))
                elif value > row.value:
                    row.value, row.source, row.at = value, source, now
                else:
                    continue
                changed = True
            if changed:
                s.commit()

    def _challenge(self, s, ch: Challenge) -> dict[str, Any]:  # noqa: ANN001
        people = {p.id: p for p in s.scalars(select(Profile))}
        rows = sorted(
            s.scalars(select(ChallengeScore).where(ChallengeScore.challenge_id == ch.id)), key=lambda r: (-r.value, _aware(r.at))
        )
        board = [
            {"name": people[r.profile_id].name, "emoji": people[r.profile_id].emoji, "value": r.value, "source": r.source,
             "at": _aware(r.at).isoformat(), "me": r.profile_id == profile_id()}
            for r in rows if r.profile_id in people
        ]  # fmt: skip
        over = _aware(ch.ends_at) <= datetime.now(UTC)
        g = s.get(Game, ch.game_id)
        return {
            "id": ch.id,
            "gameId": ch.game_id if g else None,
            "game": g.title if g else "A game that was removed",
            "title": ch.title,
            "metric": ch.metric,
            "endsAt": _aware(ch.ends_at).isoformat(),
            "over": over,
            "mine": ch.profile_id == profile_id(),
            "board": board,
            "winner": board[0]["name"] if over and board else None,
        }

    def challenges(self, game_id: int | None = None) -> list[dict[str, Any]]:
        with self.sf() as s:
            q = select(Challenge).order_by(Challenge.ends_at.desc()).limit(50)
            if game_id is not None:
                q = q.where(Challenge.game_id == game_id)
            return [self._challenge(s, ch) for ch in s.scalars(q)]


def attach(container) -> Community:  # noqa: ANN001
    return Community(container)
