"""Weekly content pack: one sermon in, a week of posts out.

From the sermon's transcript, one Claude call picks five posts:

1. Reel 1    a 30-90 second vertical clip (rendered like "Clip this")
2. Quote     one line from the sermon, made into a 4:5 image
3. Carousel  a title slide, one slide per main point and a closing slide (4:5 images)
4. Reel 2    a second, different moment
5. Long clip the single best 4-8 minute passage, 16:9, for YouTube on Friday

plus a post caption for each. Every pick is a suggestion until it is approved on the
review screen. Export copies the approved posts into one folder, named in posting
order, with a posting plan.

The reels and the long clip are stored as clips (kinds "pack_reel" and "pack_long"),
so they get the same trim, title, cover and approve controls as other clips. The
quote, the carousel and the captions are kept in the video's `pack` field.
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
from pathlib import Path
from typing import List

from pydantic import BaseModel, Field

from . import config, db
from .ai import ask_structured, mode as ai_mode
from .selection import transcript_lines
from .util import StudioError, fmt_time, read_json, slugify, write_json

ASSETS = ("reel_1", "quote", "carousel", "reel_2", "long")
LABELS = {"reel_1": "Reel", "quote": "Quote graphic", "carousel": "Carousel", "reel_2": "Reel",
          "long": "YouTube long clip"}
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAY_NAMES = dict(zip(DAYS, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")))

DEFAULT_SETTINGS = {
    "days": {"reel_1": "Mon", "quote": "Tue", "carousel": "Wed", "reel_2": "Thu", "long": "Fri"},
    "church": "Christ Fellowship Church",
    "invite": "Join us this Sunday",
    "times": "9:15 & 11 AM",
    "web": "christfellowshipga.org",
    # The design a new pack starts with: the last one picked on the review screen.
    "quote_design": "navy",
    "carousel_design": "navy",
}

QUOTE_MAX_WORDS = 30
POINTS_MIN, POINTS_MAX = 3, 5


# --- what Claude returns ------------------------------------------------------------

class PackReel(BaseModel):
    start_sentence: int = Field(description="Number of the first sentence of the reel")
    end_sentence: int = Field(description="Number of the last sentence of the reel (inclusive)")
    hook_title: str = Field(description="Title shown on screen at the start, under 8 words")
    emphasis_words: List[str] = Field(description="2 to 6 words or short phrases said in it, to show in the accent color")
    reason: str = Field(description="One line on why it works on its own")


class PackQuote(BaseModel):
    sentence: int = Field(description="Number of the sentence the quote comes from (or starts in)")
    text: str = Field(description=f"The line, in the preacher's own words, at most {QUOTE_MAX_WORDS} words")


class PackPoint(BaseModel):
    heading: str = Field(description="The main point, 2 to 7 words")
    one_line: str = Field(description="One sentence that explains or applies it, under 25 words")


class PackCarousel(BaseModel):
    title: str = Field(description="Title slide: the sermon's big idea, 2 to 7 words")
    points: List[PackPoint] = Field(description=f"The sermon's {POINTS_MIN} to {POINTS_MAX} main points, in order")


class PackLong(BaseModel):
    start_sentence: int = Field(description="Number of the first sentence of the passage")
    end_sentence: int = Field(description="Number of the last sentence of the passage (inclusive)")
    title: str = Field(description="YouTube title, under 10 words, also shown on screen at the start")
    emphasis_words: List[str] = Field(default_factory=list, description="2 to 6 words or short phrases said in it")
    reason: str = Field(description="One line on why it is the strongest passage")


class PackCaptions(BaseModel):
    reel_1: str = Field(description="Instagram/TikTok caption for reel 1")
    reel_2: str = Field(description="Instagram/TikTok caption for reel 2")
    quote: str = Field(description="Caption for the quote graphic")
    carousel: str = Field(description="Caption for the carousel")
    long: str = Field(description="YouTube description for the long clip")


class WeeklyPack(BaseModel):
    reels: List[PackReel] = Field(description="Exactly 2 reels, from different parts of the sermon")
    quote: PackQuote
    carousel: PackCarousel
    long_clip: PackLong
    captions: PackCaptions


SYSTEM = f"""You are the social media editor for Christ Fellowship Church (CFC). From \
one Sunday sermon you plan a week of posts for Instagram, Facebook, TikTok and \
YouTube, for people who mostly do not know the church yet.

You pick five things:

1. Two reels: different moments of {config.CLIP_MIN_SECONDS}-{config.CLIP_MAX_SECONDS} \
seconds each for vertical video. Each makes sense to someone who never heard the rest \
of the sermon (no "as I said earlier", no unexplained "this" or "he"), opens on a line \
that stops the scroll (a question, a bold claim, a story beat, a direct "you" \
statement, never a greeting or transition) and lands on a complete thought. The two \
must not overlap and should make different points.

2. One quote: the single line someone would screenshot or send to a friend, that \
makes sense to someone who has never been to the church. It is the preacher's own \
words, at most {QUOTE_MAX_WORDS} words; you may drop filler words (um, you know) or a \
leading "and" or "so", but never change the meaning or add words.

3. A carousel: a short title (the sermon's big idea) and the sermon's \
{POINTS_MIN}-{POINTS_MAX} main points in order, each a heading of 2-7 words and one \
plain sentence that explains or applies it. Use the preacher's own structure when \
there is one (for example "three gifts of Easter").

4. One long clip: the single best passage of \
{config.HIGHLIGHT_MIN_SECONDS // 60}-{config.HIGHLIGHT_MAX_SECONDS // 60} minutes for \
YouTube: one complete teaching point that sets up the idea, works it through and lands \
the application, and makes sense on its own.

5. A post caption for each: warm, plain and short (1-3 sentences for the reels, quote \
and carousel, with a question or invitation where it fits; 2-3 sentences for the \
YouTube description). No hashtags in the middle of sentences; at most 3 hashtags at \
the end. Mention the scripture passage where it helps.

Rules: never choose sentences marked [MUSIC]; never include song lyrics, prayers led \
over music, announcements, offering talk or housekeeping. Titles, quotes, points and \
captions must be faithful to what is actually said, never clickbait. Write in \
sentence case."""


# --- checks -----------------------------------------------------------------------

def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower().replace("’", "'"))


def _range_problems(label: str, a: int, b: int, sentences: list[dict], lo: float, hi: float,
                    allowed: tuple[int, int], minutes: bool = False) -> list[str]:
    if not (allowed[0] <= a <= b <= allowed[1]):
        return [f"{label}: sentence numbers {a}-{b} must be inside the sermon ({allowed[0]}-{allowed[1]})."]
    errs = []
    dur = sentences[b]["e"] - sentences[a]["s"]
    if not (lo - 3 <= dur <= hi + (10 if minutes else 3)):
        errs.append(f"{label} runs {dur / 60:.1f} minutes; it must be {lo // 60}-{hi // 60} minutes." if minutes
                    else f"{label} runs {dur:.0f}s; it must be {lo}-{hi}s.")
    if any(s["music"] for s in sentences[a: b + 1]):
        errs.append(f"{label} includes sentences marked [MUSIC].")
    return errs


def _reel_problems(label: str, r: PackReel, sentences, allowed) -> list[str]:
    errs = _range_problems(label, r.start_sentence, r.end_sentence, sentences,
                           config.CLIP_MIN_SECONDS, config.CLIP_MAX_SECONDS, allowed)
    if len(r.hook_title.split()) >= 8:
        errs.append(f"{label}: the hook title must be under 8 words.")
    if not 2 <= len(r.emphasis_words) <= 6:
        errs.append(f"{label}: give 2-6 emphasis words.")
    return errs


def _quote_problems(q: PackQuote, sentences, allowed) -> list[str]:
    if not allowed[0] <= q.sentence <= allowed[1]:
        return [f"Quote: sentence {q.sentence} is not inside the sermon ({allowed[0]}-{allowed[1]})."]
    errs = []
    words = _words(q.text)
    if not words:
        return ["Quote: the text is empty."]
    if len(words) > QUOTE_MAX_WORDS:
        errs.append(f"Quote: {len(words)} words; use at most {QUOTE_MAX_WORDS}.")
    said = set(_words(" ".join(s["text"] for s in sentences[max(0, q.sentence - 1): q.sentence + 3])))
    missing = [w for w in words if w not in said]
    if len(missing) > max(1, len(words) // 6):
        errs.append(f"Quote: it must be the preacher's own words from sentence {q.sentence} on; "
                    f"these words aren't said there: {', '.join(missing[:8])}.")
    if sentences[q.sentence]["music"]:
        errs.append("Quote: that sentence is marked [MUSIC].")
    return errs


def _carousel_problems(c: PackCarousel) -> list[str]:
    errs = []
    if not POINTS_MIN <= len(c.points) <= POINTS_MAX:
        errs.append(f"Carousel: give {POINTS_MIN}-{POINTS_MAX} points.")
    if len(c.title.split()) > 8:
        errs.append("Carousel: the title must be at most 7 words.")
    for k, p in enumerate(c.points, 1):
        if len(p.heading.split()) > 8:
            errs.append(f"Carousel point {k}: the heading must be at most 7 words.")
        if len(p.one_line.split()) > 30:
            errs.append(f"Carousel point {k}: keep the sentence under 25 words.")
    return errs


def _long_problems(lc: PackLong, sentences, allowed) -> list[str]:
    errs = _range_problems("The long clip", lc.start_sentence, lc.end_sentence, sentences,
                           config.HIGHLIGHT_MIN_SECONDS, config.HIGHLIGHT_MAX_SECONDS, allowed, minutes=True)
    if len(lc.title.split()) >= 10:
        errs.append("The long clip: the title must be under 10 words.")
    return errs


def _problems(p: WeeklyPack, sentences, allowed) -> list[str]:
    errs = []
    if len(p.reels) != 2:
        errs.append(f"Give exactly 2 reels (you gave {len(p.reels)}).")
    for k, r in enumerate(p.reels[:2], 1):
        errs += _reel_problems(f"Reel {k}", r, sentences, allowed)
    if len(p.reels) >= 2:
        a, b = p.reels[0], p.reels[1]
        if a.start_sentence <= b.end_sentence and b.start_sentence <= a.end_sentence:
            errs.append("The two reels overlap; pick two different moments.")
    errs += _quote_problems(p.quote, sentences, allowed)
    errs += _carousel_problems(p.carousel)
    errs += _long_problems(p.long_clip, sentences, allowed)
    return errs


# --- asking Claude --------------------------------------------------------------------

def sermon_range(v: dict, video, transcript: dict) -> tuple[int, int]:
    """The sentences of the sermon itself: the full-sermon cut when there is one, the
    whole transcript for a sermon-only video, or Claude's sermon pick for a full service."""
    sentences = transcript["sentences"]
    bounds = v.get("sermon")
    if not bounds and (video.workdir / "sermon.json").exists():
        bounds = read_json(video.workdir / "sermon.json")
    if not bounds and video.duration >= config.FULL_SERVICE_MINUTES * 60:
        from .sermon import find_sermon
        print("  This is a full service: finding the sermon first")
        bounds = find_sermon(video, transcript)
    if bounds:
        return bounds["start_sentence"], bounds["end_sentence"]
    return 0, len(sentences) - 1


def _intro(v: dict, video, passage: str) -> str:
    return (f"Sermon: \"{passage or video.title}\" ({video.date}).\n\n"
            "Transcript of the sermon, one sentence per line as [number] (start-end) text:\n\n")


def ask_pack(v: dict, video, transcript: dict, passage: str) -> dict:
    sentences = transcript["sentences"]
    a, b = sermon_range(v, video, transcript)
    msg = (_intro(v, video, passage) + transcript_lines(sentences[a: b + 1])
           + "\n\nPlan the week: 2 reels, 1 quote, 1 carousel, 1 long clip and a caption for each.")
    result, errs = ask_structured("pack", SYSTEM, msg, WeeklyPack, video.workdir,
                                  check=lambda r: _problems(r, sentences, (a, b)), what="the weekly pack")
    for e in errs:
        print(f"  Note: {e}")
    data = result.model_dump()
    write_json(video.workdir / "pack.json", {"via": ai_mode(), "model": config.CLAUDE_MODEL, "range": [a, b], **data})
    return data


ONE = {
    "reel_1": ("one new reel", PackReel), "reel_2": ("one new reel", PackReel),
    "quote": ("one new quote", PackQuote), "carousel": ("a new carousel", PackCarousel),
    "long": ("one new long clip", PackLong),
}


def ask_one(asset: str, v: dict, video, transcript: dict, passage: str, current: dict) -> tuple[dict, str]:
    """A fresh pick for one post of the pack, different from what it has now."""
    what, model = ONE[asset]

    class Reply(BaseModel):
        pick: model  # type: ignore[valid-type]
        caption: str = Field(description="The post caption for it, following the same caption rules")

    sentences = transcript["sentences"]
    a, b = sermon_range(v, video, transcript)

    def check(r: Reply) -> list[str]:
        p = r.pick
        if asset.startswith("reel"):
            errs = _reel_problems("The reel", p, sentences, (a, b))
            for o in current.get("avoid", []):
                if p.start_sentence <= o[1] and o[0] <= p.end_sentence:
                    errs.append(f"The reel overlaps a post already chosen (sentences {o[0]}-{o[1]}); pick a different moment.")
            return errs
        if asset == "quote":
            return _quote_problems(p, sentences, (a, b))
        if asset == "carousel":
            return _carousel_problems(p)
        return _long_problems(p, sentences, (a, b))

    msg = (_intro(v, video, passage) + transcript_lines(sentences[a: b + 1])
           + f"\n\nThe weekly pack already has these picks; the person wants {what} instead of the current one, "
           f"different from it:\n{current.get('describe', '')}\n\nReply with {what} and its post caption.")
    result, errs = ask_structured(f"pack-{asset}", SYSTEM, msg, Reply, video.workdir, check=check, what=what)
    for e in errs:
        print(f"  Note: {e}")
    return result.pick.model_dump(), result.caption


# --- settings ----------------------------------------------------------------------

def settings() -> dict:
    saved = db.get_setting("pack") or {}
    out = {**DEFAULT_SETTINGS, **{k: v for k, v in saved.items() if k in DEFAULT_SETTINGS}}
    out["days"] = {**DEFAULT_SETTINGS["days"], **{k: d for k, d in (saved.get("days") or {}).items()
                                                  if k in ASSETS and d in DAYS}}
    return out


def save_settings(new: dict) -> dict:
    cur = settings()
    for k in ("church", "invite", "times", "web"):
        if isinstance(new.get(k), str):
            cur[k] = new[k].strip()[:120]
    from .graphics import THEMES
    for k in ("quote_design", "carousel_design"):
        if new.get(k) is not None:
            if new[k] not in THEMES:
                raise ValueError("Pick one of the designs in the list.")
            cur[k] = new[k]
    for k, d in (new.get("days") or {}).items():
        if k in ASSETS:
            if d not in DAYS:
                raise ValueError("Pick a day from Monday to Sunday.")
            cur["days"][k] = d
    db.set_setting("pack", cur)
    return cur


def posting_order(days: dict) -> list[str]:
    """The five posts in the order they go out: by day, then the default order."""
    return sorted(ASSETS, key=lambda k: (DAYS.index(days[k]), ASSETS.index(k)))


def post_date(sermon_date: str | None, day: str) -> dt.date | None:
    """The date of `day` in the week after the sermon (Monday after a Sunday sermon)."""
    try:
        d = dt.date.fromisoformat(sermon_date or "")
    except ValueError:
        return None
    monday = d + dt.timedelta(days=7 - d.weekday())
    return monday + dt.timedelta(days=DAYS.index(day))


# --- export ------------------------------------------------------------------------

EXPORT_DIR = config.MEDIA_DIR / "weekly-packs"


def export(v: dict, clips: list[dict]) -> dict:
    """Copy the approved posts into media/weekly-packs/<date>_<passage>/, in posting order."""
    pack = v.get("pack") or {}
    sett = settings()
    days = sett["days"]
    workdir = config.MEDIA_DIR / v["folder"]
    by_asset = {f"reel_{c['n']}": c for c in clips if c["kind"] == "pack_reel"}
    by_asset.update({"long": c for c in clips if c["kind"] == "pack_long"})
    name = v.get("name") or v.get("title") or v["folder"]
    folder = EXPORT_DIR / f"{v.get('date') or 'undated'}_{slugify(name, 40)}"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)

    def status(asset: str) -> str:
        if asset in by_asset:
            return by_asset[asset]["status"]
        return (pack.get(asset) or {}).get("status", "pending")

    order = posting_order(days)
    plan, files, left_out = [], [], []
    n = 0
    for asset in order:
        if status(asset) != "approved":
            left_out.append(asset)
            continue
        n += 1
        day = days[asset]
        when = post_date(v.get("date"), day)
        made: list[str] = []
        if asset in by_asset:
            c = by_asset[asset]
            src = workdir / "clips" / (c.get("file") or "")
            if c.get("render") != "ready" or not src.is_file():
                raise StudioError(f"The {LABELS[asset].lower()} isn't rendered yet. Wait for it, then export again.")
            kind = "youtube_long" if asset == "long" else "reel"
            stem = f"{n}_{kind}_{slugify(c['hook_title'], 40)}"
            shutil.copy2(src, folder / f"{stem}.mp4")
            made.append(f"{stem}.mp4")
            cov = c.get("cover") or {}
            if cov.get("state") == "ready" and cov.get("file") and (workdir / "thumbnails" / cov["file"]).is_file():
                cname = f"{stem}_{'thumbnail' if asset == 'long' else 'cover'}.jpg"
                shutil.copy2(workdir / "thumbnails" / cov["file"], folder / cname)
                made.append(cname)
            title = c["hook_title"]
        else:
            g = pack[asset]
            if g.get("state") != "ready":
                raise StudioError(f"The {LABELS[asset].lower()} isn't made yet. Wait for it, then export again.")
            srcs = [g["file"]] if asset == "quote" else g.get("files", [])
            for k, f in enumerate(srcs, 1):
                dest = f"{n}_quote.png" if asset == "quote" else f"{n}_carousel_{k:02d}.png"
                shutil.copy2(workdir / "pack" / f, folder / dest)
                made.append(dest)
            title = g.get("text") if asset == "quote" else g.get("title")
        files += made
        caption = ((pack.get("captions") or {}).get(asset) or "").strip()
        plan.append(f"{n}. {DAY_NAMES[day]}{when and when.strftime(' %d %B').replace(' 0', ' ') or ''}: "
                    f"{LABELS[asset]}\n   {title}\n   Files: {', '.join(made)}\n\n   Caption:\n"
                    + "\n".join(f"   {line}" for line in (caption or "(no caption yet)").splitlines()) + "\n")
    if not n:
        shutil.rmtree(folder, ignore_errors=True)
        raise StudioError("Approve at least one post before exporting.")
    head = (f"Weekly content pack: {name}\nSermon from {v.get('date') or 'an unknown date'}.\n"
            f"Posts in order. Each file starts with its number in the posting order.\n\n")
    tail = ("\nLeft out (not approved): " + ", ".join(LABELS[a] + (" 1" if a == "reel_1" else " 2" if a == "reel_2" else "")
                                                     for a in left_out) + "\n") if left_out else ""
    (folder / "posting-plan.txt").write_text(head + "\n".join(plan) + tail, encoding="utf-8")
    files.append("posting-plan.txt")
    return {"folder": str(folder), "name": folder.name, "files": files, "left_out": left_out,
            "at": dt.datetime.now().isoformat(timespec="seconds")}


def describe(asset: str, v: dict, clips: list[dict]) -> str:
    """What a post is now, for asking Claude for a different one."""
    pack = v.get("pack") or {}
    if asset.startswith("reel") or asset == "long":
        kind, n = ("pack_long", 1) if asset == "long" else ("pack_reel", int(asset[-1]))
        c = next((c for c in clips if c["kind"] == kind and c["n"] == n), None)
        return f"\"{c['hook_title']}\" ({fmt_time(c['start'])}-{fmt_time(c['end'])})" if c else "(none)"
    if asset == "quote":
        return f"\"{(pack.get('quote') or {}).get('text', '')}\""
    car = pack.get("carousel") or {}
    return f"\"{car.get('title', '')}\": " + "; ".join(p.get("heading", "") for p in car.get("points", []))


def stem(v: dict) -> str:
    return f"{v.get('date') or 'undated'}_{slugify(v.get('name') or v.get('title') or 'sermon', 40)}"
