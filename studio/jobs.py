"""Background work for the web app.

Two worker threads:
- the pipeline worker takes one video at a time through download, transcription,
  Claude's choice, cutting and rendering;
- the render worker re-renders a single clip or the full sermon after a trim, so
  edits don't wait behind a long transcription.

Everything a stage prints goes into that video's log, and its last line is shown
as the progress detail on screen.

In paste mode the pipeline worker pauses at "waiting": the page shows the prompt,
the volunteer pastes Claude's reply, and `submit_reply` hands it back.
"""

from __future__ import annotations

import io
import queue
import re
import shutil
import sys
import threading
import traceback
from pathlib import Path

from . import ai, config, db, progress
from .util import StudioError, read_json, slugify

ACTIVE = {"queued", "downloading", "transcribing", "selecting", "waiting", "cutting", "rendering"}

_pipeline_q: "queue.Queue[int]" = queue.Queue()
_render_q: "queue.Queue[tuple[str, int]]" = queue.Queue()
# Covers and thumbnails waiting in _render_q. Saving again while one waits doesn't queue a
# second make: the one waiting reads the newest settings when its turn comes.
_waiting: set[tuple[str, int]] = set()
_waiting_lock = threading.Lock()
# What the person chooses on a cover; a change to any of these while one is being made
# means it must be made again.
CHOICES = ("lines", "label", "at", "theme", "use_series")
_local = threading.local()          # .video_id for the job this thread is on
_replies: dict[int, "queue.Queue[str | None]"] = {}
_started = False


# --- log capture ---------------------------------------------------------------

class _Router(io.TextIOBase):
    """Stands in for stdout: lines printed on a worker thread go to that job's log."""

    def __init__(self, real):
        self.real = real
        self.buf: dict[int, str] = {}

    def write(self, s: str) -> int:
        try:
            self.real.write(s)
        except Exception:
            pass
        vid = getattr(_local, "video_id", None)
        if vid is not None:
            text = self.buf.get(vid, "") + s.replace("\r", "\n")
            *lines, rest = text.split("\n")
            self.buf[vid] = rest
            for line in lines:
                if line.strip():
                    db.append_log(vid, line.rstrip())
        return len(s)

    def flush(self) -> None:
        try:
            self.real.flush()
        except Exception:
            pass

    @property
    def encoding(self):
        return getattr(self.real, "encoding", "utf-8")


def _set_stage(vid: int, status: str, detail: str | None = None) -> None:
    db.update_video(vid, status=status, progress=None, **({"detail": detail} if detail else {}))


def _progress_hook(vid: int):
    last = {"p": -1.0}

    def hook(p: float) -> None:
        if abs(p - last["p"]) >= 0.01 or p >= 1:
            last["p"] = p
            db.update_video(vid, progress=round(p, 3))
    return hook


# --- the paste step, through the web page -----------------------------------------

def _web_reply_source(vid: int):
    def ask(prompt: str, first: bool) -> str:
        q = _replies.setdefault(vid, queue.Queue())
        while not q.empty():
            q.get_nowait()
        before = db.get_video(vid)["status"]
        db.update_video(vid, status="waiting", progress=None, ask={"prompt": prompt, "first": first},
                        detail="Waiting for Claude's reply to be pasted in")
        text = q.get()
        db.update_video(vid, status=before, ask=None)
        if text is None:
            raise StudioError("Cancelled.")
        return text
    return ask


def submit_reply(vid: int, text: str) -> str | None:
    """Hand a pasted reply to the waiting job. Returns a problem to show, or None."""
    v = db.get_video(vid)
    if not v or v["status"] != "waiting" or not v["ask"]:
        return "This video isn't waiting for a reply."
    problem = ai.reply_problem(text, v["ask"]["prompt"])
    if problem:
        return problem
    _replies.setdefault(vid, queue.Queue()).put(text)
    return None


def cancel(vid: int) -> bool:
    v = db.get_video(vid)
    if not v:
        return False
    if v["status"] == "waiting":
        _replies.setdefault(vid, queue.Queue()).put(None)
        return True
    if v["status"] == "queued":
        db.update_video(vid, status="failed", error="Cancelled.", progress=None)
        return True
    return False


# --- pipeline --------------------------------------------------------------------

def _video_obj(v: dict, need_file: bool = False):
    """The video's details; with need_file, a deleted YouTube download is fetched again."""
    from .ingest import Video, ensure_source
    video = Video(**read_json(config.MEDIA_DIR / v["folder"] / "video.json"))
    return ensure_source(video) if need_file else video


def _frames_from(v: dict, video, start: float, end: float) -> tuple[str, float]:
    """The file to take still frames from for [start, end], and how far into the service
    that file starts. The original video when it's still here; once it has been deleted,
    the full sermon video if the range is inside the sermon (thumbnails, covers and the
    pack photos all are), so nothing has to be downloaded again; else download it again."""
    if Path(video.path).exists():
        return str(Path(video.path).resolve()), 0.0
    s = v.get("sermon") or {}
    f = video.workdir / "sermon" / (s.get("file") or "_none")
    if (f.is_file() and s.get("render") not in ("queued", "rendering")
            and s["start"] - 0.05 <= start and end <= s["end"] + 0.05):
        return str(f.resolve()), s["start"]
    from .ingest import ensure_source
    return str(Path(ensure_source(video).path).resolve()), 0.0


def _busy(v: dict) -> bool:
    """Is anything for this video still waiting to be made from the video file?"""
    making = ("queued", "making", "rendering")
    if v["status"] in ACTIVE:
        return True
    if (v.get("sermon") or {}).get("render") in making or (v.get("thumb") or {}).get("state") in making:
        return True
    if any(((v.get("pack") or {}).get(a) or {}).get("state") in making for a in ("quote", "carousel")):
        return True
    return any(c["render"] in making or (c.get("cover") or {}).get("state") in making
               for c in db.clips_for(v["id"]))


def _tidy(vid: int) -> None:
    """Once everything for a video is made, delete its YouTube download to save space."""
    from .ingest import Video, drop_source
    v = db.get_video(vid)
    if not v or not v.get("folder") or v["status"] != "ready" or _busy(v):
        return
    meta = config.MEDIA_DIR / v["folder"] / "video.json"
    if meta.exists():
        drop_source(Video(**read_json(meta)))


def _process(vid: int) -> None:
    from .cut import clean_cuts
    from .ingest import ingest
    from .transcribe import transcribe

    v = db.get_video(vid)
    if not v or v["status"] not in ACTIVE:
        return  # cancelled or deleted while queued
    db.update_video(vid, error=None, ask=None)

    _set_stage(vid, "downloading", "Getting the video")
    video = ingest(v["source"], v["title"])
    db.update_video(vid, folder=video.video_id, title=video.title, date=video.date, duration=video.duration)
    _cleanup_upload(v["source"], video)

    _set_stage(vid, "transcribing", "Transcribing")
    transcript = transcribe(video)

    if v["mode"] == "sermon":
        _sermon(vid, v, video, transcript)
        return
    if v["mode"] == "pack":
        _pack(vid, v, video, transcript)
        return

    wide = v["mode"] == "highlights"
    kind = "highlight" if wide else "short"
    from .selection import select_highlights, select_moments
    if wide:
        _set_stage(vid, "selecting", "Choosing highlights")
        moments = select_highlights(video, transcript, force=bool(v["reselect"]))
    else:
        _set_stage(vid, "selecting", "Choosing moments")
        moments = select_moments(video, transcript, force=bool(v["reselect"]))

    _set_stage(vid, "cutting", "Cleaning up the cuts")
    existing = db.clips_for(vid, kind)
    if v["reselect"] or not existing:
        if wide:
            clips = clean_cuts(moments, transcript, config.HIGHLIGHT_MIN_SECONDS, config.HIGHLIGHT_MAX_SECONDS)
            clips = clips[:config.HIGHLIGHT_COUNT]
        else:
            clips = clean_cuts(moments, transcript)
        if not clips:
            raise StudioError("No usable highlights were found. Try Run again > Find new highlights." if wide
                              else "No usable clips were found. Try Re-run > Find new clips.")
        for c in clips:
            c.update(status="pending", render="queued", file=None, version=0, kind=kind)
        _remove_clip_files(video, existing)
        db.replace_clips(vid, clips, kind)
        db.update_video(vid, reselect=0)

    todo = [c for c in db.clips_for(vid, kind)
            if c["render"] != "ready" or not c["file"] or not (video.workdir / "clips" / c["file"]).exists()]
    _set_stage(vid, "rendering", f"Rendering {len(todo)} {'highlights' if wide else 'clips'}")
    for k, c in enumerate(todo):
        progress.update(k / max(1, len(todo)))
        _render_one(video, transcript, c, total=len(todo))
    _set_stage(vid, "ready", "Ready for review")


def _sermon(vid: int, v: dict, video, transcript: dict) -> None:
    from .sermon import find_sermon
    _set_stage(vid, "selecting", "Finding the sermon")
    bounds = find_sermon(video, transcript, force=bool(v["reselect"]))
    db.update_video(vid, reselect=0)
    _cut_sermon(vid, v.get("sermon") or {}, video, transcript, bounds)
    _set_stage(vid, "ready", "Ready for review")


def _cut_sermon(vid: int, old: dict, video, transcript: dict, bounds: dict) -> None:
    """Render the full sermon (unless the same cut is already rendered) and queue its thumbnail."""
    from .sermon import render_sermon
    out_dir = video.workdir / "sermon"
    same = (old.get("file") and (out_dir / old["file"]).exists()
            and abs(old.get("start", -1) - bounds["start"]) < 0.01 and abs(old.get("end", -1) - bounds["end"]) < 0.01)
    if not same:
        _set_stage(vid, "rendering", "Rendering the full sermon")
        out = render_sermon(video, transcript, bounds)
        bounds = {**bounds, "file": out.name, "version": old.get("version", 0) + 1}
    else:
        bounds = {**old, **bounds}
    bounds["music_warning"] = _music_warning(bounds, transcript)
    db.update_video(vid, sermon=bounds)
    if not (db.get_video(vid).get("thumb") or {}).get("file"):
        enqueue_thumb(vid)


# --- weekly content pack ------------------------------------------------------------

PACK_KINDS = ("pack_reel", "pack_long")


def _passage(v: dict) -> str:
    name = v.get("passage_name") or v.get("name") or ""
    return name if _PASSAGE.match(name) else ""


def _pack(vid: int, v: dict, video, transcript: dict) -> None:
    from . import pack as P
    pk = v.get("pack") or {}
    regen = pk.get("regen")
    bounds = None
    if regen:
        _set_stage(vid, "selecting", f"Choosing a new {P.label(regen).lower()}")
        _pack_regen(vid, v, video, transcript, regen)
    elif v["reselect"] or not pk.get("quote"):
        if not v.get("sermon"):
            _set_stage(vid, "selecting", "Finding the sermon")
            bounds = P.sermon_bounds(v, video, transcript)
        _set_stage(vid, "selecting", "Choosing the posts")
        data = P.ask_pack(v, video, transcript, _passage(v))
        _set_stage(vid, "cutting", "Cleaning up the cuts")
        _pack_store(vid, v, video, transcript, data)
        if bounds is not None and bounds.get("whole"):
            # A sermon-only recording: its YouTube title and description come with the pack.
            from .util import write_json
            bounds.update({k: data["sermon"][k] for k in ("title", "description", "thumbnail_words")})
            write_json(video.workdir / "sermon.json", bounds)
    db.update_video(vid, reselect=0)

    # The full sermon is part of the pack. It is cut once; a trim on the review screen re-renders it.
    if not regen and not (db.get_video(vid).get("sermon") or {}).get("file"):
        _cut_sermon(vid, v.get("sermon") or {}, video, transcript, bounds or P.sermon_bounds(v, video, transcript))

    todo = [c for c in db.clips_for(vid) if c["kind"] in PACK_KINDS and c["status"] != "rejected"
            and (c["render"] != "ready" or not c["file"] or not (video.workdir / "clips" / c["file"]).exists())]
    if todo:
        _set_stage(vid, "rendering", f"Rendering {len(todo)} video{'s' if len(todo) > 1 else ''}")
        for k, c in enumerate(todo):
            progress.update(k / len(todo))
            _render_one(video, transcript, c, total=len(todo))
    if any(((db.get_video(vid).get("pack") or {}).get(a) or {}).get("state") != "ready" for a in ("quote", "carousel")):
        enqueue_pack_gfx(vid)
    _set_stage(vid, "ready", "Ready for review")


def _cleaned(moment: dict, transcript: dict, wide: bool) -> dict | None:
    from .cut import clean_cuts
    lo, hi = ((config.HIGHLIGHT_MIN_SECONDS, config.HIGHLIGHT_MAX_SECONDS) if wide
              else (config.CLIP_MIN_SECONDS, config.CLIP_MAX_SECONDS))
    out = clean_cuts([{**moment, "score": 10}], transcript, lo, hi)
    return out[0] if out else None


def _moment(pick: dict) -> dict:
    return {"start_sentence": pick["start_sentence"], "end_sentence": pick["end_sentence"],
            "hook_title": (pick.get("hook_title") or pick.get("title") or "").strip(),
            "emphasis_words": pick.get("emphasis_words") or [], "reason": (pick.get("reason") or "").strip()}


def _clip_row(c: dict, kind: str, n: int) -> dict:
    return {**{k: c[k] for k in ("start", "end", "hook_title", "emphasis_words", "reason") if k in c},
            "n": n, "kind": kind, "score": None, "status": "pending", "render": "queued", "file": None, "version": 0}


def _graphic(asset: str, pick: dict, old: dict, transcript: dict) -> dict:
    from . import pack as P
    base = {"status": "pending", "state": "queued", "error": None, "version": old.get("version", 0),
            "file": old.get("file"), "files": old.get("files", []),
            "design": old.get("design") or P.settings()[f"{asset}_design"]}
    if asset == "quote":
        i = pick["sentence"]
        return {**base, "text": pick["text"].strip().strip('"“”'), "sentence": i,
                "at": transcript["sentences"][i]["s"]}
    return {**base, "title": pick["title"].strip(), "points": [
        {"heading": p["heading"].strip(), "one_line": p["one_line"].strip()} for p in pick["points"]]}


def _pack_store(vid: int, v: dict, video, transcript: dict, data: dict) -> None:
    from . import pack as P
    reels, captions = [], {}
    for k, r in enumerate(data["reels"][:P.REELS_MAX], 1):
        c = _cleaned(_moment(r), transcript, wide=False)
        if c:
            reels.append(_clip_row(c, "pack_reel", len(reels) + 1))
            captions[f"reel_{len(reels)}"] = (r.get("caption") or "").strip()
        else:
            print(f"  Reel {k} couldn't be used once cleaned up; it's left out.")
    long = _cleaned(_moment(data["long_clip"]), transcript, wide=True)
    if not long:
        print("  The long clip couldn't be used once cleaned up. Use Regenerate on the review screen.")
    _remove_clip_files(video, [c for c in db.clips_for(vid) if c["kind"] in PACK_KINDS])
    db.replace_clips(vid, reels, "pack_reel")
    db.replace_clips(vid, [_clip_row(long, "pack_long", 1)] if long else [], "pack_long")
    old = v.get("pack") or {}
    db.update_video(vid, pack={
        "sermon": {"status": (old.get("sermon") or {}).get("status", "pending")},
        "quote": _graphic("quote", data["quote"], old.get("quote") or {}, transcript),
        "carousel": _graphic("carousel", data["carousel"], old.get("carousel") or {}, transcript),
        "captions": {**captions, **data["captions"]}, "regen": None, "export": None})


def _pack_regen(vid: int, v: dict, video, transcript: dict, asset: str) -> None:
    from . import pack as P
    clips = [c for c in db.clips_for(vid) if c["kind"] in PACK_KINDS]
    sentences = transcript["sentences"]

    def sentence_range(c: dict) -> tuple[int, int]:
        inside = [x["i"] for x in sentences if x["e"] > c["start"] + 0.2 and x["s"] < c["end"] - 0.2]
        return (inside[0], inside[-1]) if inside else (-1, -1)

    kind, n = (("pack_long", 1) if asset == "long" else ("pack_reel", P.reel_number(asset)) if asset.startswith("reel_")
               else (None, 0))
    avoid = [sentence_range(c) for c in clips if c["kind"] == "pack_reel" and not (c["kind"] == kind and c["n"] == n)]
    pick, caption = P.ask_one(asset, v, video, transcript, _passage(v),
                              {"describe": P.describe(asset, v, clips), "avoid": avoid})
    pk = {**(db.get_video(vid).get("pack") or {})}
    pk["captions"] = {**(pk.get("captions") or {}), asset: caption}
    if kind:
        c = _cleaned(_moment(pick), transcript, wide=kind == "pack_long")
        if not c:
            raise StudioError("The new pick ran into music or was too short once cleaned up. Try Regenerate again.")
        row = _clip_row(c, kind, n)
        mine = next((x for x in clips if x["kind"] == kind and x["n"] == n), None)
        if mine:
            _remove_clip_files(video, [mine])
            db.update_clip(mine["id"], **{k: row[k] for k in ("start", "end", "hook_title", "emphasis_words", "reason",
                                                              "status", "render", "file", "version")},
                           cover=None, error=None)
        else:
            others = [x for x in clips if x["kind"] == kind]
            db.replace_clips(vid, others + [row], kind)
    else:
        pk[asset] = _graphic(asset, pick, pk.get(asset) or {}, transcript)
    pk["regen"] = None
    db.update_video(vid, pack=pk)


def _make_pack_gfx(vid: int) -> None:
    """Make the quote image and the carousel slides that are waiting to be made."""
    from . import graphics, pack as P
    for asset in ("quote", "carousel"):
        v = db.get_video(vid)
        if not v or not v.get("pack"):
            return
        g = (v["pack"].get(asset) or {})
        if not g or g.get("state") not in ("queued", "making", None):
            continue
        used = {**g}
        pk = {**v["pack"], asset: {**g, "state": "making", "error": None}}
        db.update_video(vid, pack=pk)
        video = _video_obj(v)
        out_dir = video.workdir / "pack"
        stem = P.stem(v)
        result: dict
        try:
            design = g.get("design") or "navy"
            photo = _pack_photo(v, video, asset, g, out_dir, stem) if design == "photo" else None
            if asset == "quote":
                print("  Making the quote graphic")
                f = graphics.make_quote(g["text"], _passage(v), out_dir / f"{stem}_quote.png", design, photo)
                result = {"state": "ready", "file": f.name, "error": None}
            else:
                print(f"  Making the carousel ({len(g['points']) + 2} slides)")
                files = graphics.make_carousel(g["title"], g["points"], _passage(v), P.settings(), out_dir,
                                               f"{stem}_carousel", design, photo)
                names = [f.name for f in files]
                for old in g.get("files") or []:
                    if old not in names:
                        (out_dir / old).unlink(missing_ok=True)
                result = {"state": "ready", "files": names, "error": None}
        except Exception as e:
            print(f"  The {asset} failed: {e}")
            result = {"state": "failed", "error": f"Couldn't make it: {e}"}
        now_pk = {**(db.get_video(vid).get("pack") or {})}
        now = {**(now_pk.get(asset) or {})}
        same = all(now.get(k) == used.get(k) for k in ("text", "title", "points", "design"))
        if "file" in result or "files" in result:
            now.update({k: result[k] for k in ("file", "files") if k in result}, version=now.get("version", 0) + 1)
        if same:
            now.update(result)
        now_pk[asset] = now
        db.update_video(vid, pack=now_pk)


def _pack_photo(v: dict, video, asset: str, g: dict, out_dir: Path, stem: str) -> Path | None:
    """The speaker photo behind the "photo" designs: for the quote, from the moment the
    quote is said; for the carousel, from the long clip (or the quote)."""
    from .thumbnails import speaker_photo
    if asset == "quote" and g.get("at") is not None:
        start, end = g["at"] - 1, g["at"] + 8
    else:
        long = next((c for c in db.clips_for(v["id"]) if c["kind"] == "pack_long"), None)
        q = (v.get("pack") or {}).get("quote") or {}
        if long:
            start, end = long["start"], long["end"]
        elif q.get("at") is not None:
            start, end = q["at"] - 1, q["at"] + 8
        else:
            return None
    out = out_dir / f"{stem}_{asset}_photo_{int(start)}.jpg"
    if out.exists():
        return out
    for old in out_dir.glob(f"{stem}_{asset}_photo_*.jpg"):
        old.unlink(missing_ok=True)
    try:
        src, off = _frames_from(v, video, start, end)
        return speaker_photo(src, start - off, end - off, out)
    except Exception as e:
        print(f"  No speaker photo for the {asset} ({e}); using the plain background.")
        return None


def _music_warning(bounds: dict, transcript: dict) -> list:
    from .cut import music_overlap
    return music_overlap(bounds["start"], bounds["end"], transcript["music"], tolerance=3)


def _render_one(video, transcript: dict, c: dict, total: int | None = None) -> None:
    """Render one clip row and record the result on it."""
    from .cut import word_span
    from .render import render_clip
    words = transcript["words"]
    span = word_span(words, c["start"], c["end"])
    if span is None:
        db.update_clip(c["id"], render="failed", error="No speech in this range.")
        return
    db.update_clip(c["id"], render="rendering", error=None)
    clip = {**c, "words": words[span[0]: span[1] + 1]}
    if c.get("kind") in PACK_KINDS:
        clip["name_title"] = (db.get_video(c["video_id"]) or {}).get("name")
    old_file = c.get("file")
    try:
        render_clip(video, clip, total=total)
    except StudioError as e:
        db.update_clip(c["id"], render="failed", error=str(e))
        raise
    if old_file and old_file != clip["file"]:
        _remove_clip_files(video, [{"file": old_file}])
    db.update_clip(c["id"], render="ready", file=clip["file"], version=c["version"] + 1)
    if not (c.get("cover") or {}).get("file"):
        enqueue_cover(c["id"])


# --- covers and the sermon thumbnail ---------------------------------------------------

def _series_art(v: dict) -> tuple[dict | None, Path | None]:
    s = db.get_series(v["series_id"]) if v.get("series_id") else None
    art = config.MEDIA_DIR / "series" / s["cover"] if s and s.get("cover") else None
    return s, (art if art and art.exists() else None)


def _default_label(v: dict) -> str:
    s, _ = _series_art(v)
    return s["name"] if s else "Christ Fellowship"


def cover_settings(v: dict, c: dict) -> dict:
    """A clip's cover settings, with first guesses filled in for anything not set yet."""
    from .thumbnails import split_title
    base = {"lines": split_title(c.get("hook_title") or ""), "label": _default_label(v), "at": None,
            "theme": "dark", "use_series": False, "state": None, "file": None, "version": 0, "error": None}
    return {**base, **(c.get("cover") or {})}


# A scripture reference such as "Genesis 48-49", "Acts 8:26-40" or "1 Peter 2".
_PASSAGE = re.compile(r"^(?:[1-3]\s)?[A-Z][a-z]+(?:\s(?:of\s)?[A-Z][a-z]+)?\s\d+(?::\d+)?(?:[-–]\d+(?::\d+)?)?$")


def thumb_settings(v: dict) -> dict:
    from .thumbnails import split_title
    s = v.get("sermon") or {}
    title = (s.get("title") or v.get("title") or "").split("|")[0].strip()
    label = _default_label(v)
    ideas = [w for w in (s.get("thumbnail_words") or []) if w.strip()]
    if ideas and _PASSAGE.match(title):  # titled by its passage: passage underneath, big idea on top
        label, title = title, ideas[0]
    elif ":" in title:  # "Hope for Advent: Jesus Is Coming Back" -> series label, then the title
        lead, title = (x.strip() for x in title.split(":", 1))
        if not v.get("series_id"):
            label = lead
    base = {"lines": split_title(title), "label": label, "at": None, "theme": "cinema",
            "use_series": False, "state": None, "file": None, "version": 0, "error": None}
    return {**base, **(v.get("thumb") or {})}


def _make_cover(cid: int) -> None:
    from .thumbnails import clip_cover, sermon_thumbnail, title_lines
    c = db.get_clip(cid)
    if not c:
        return
    v = db.get_video(c["video_id"])
    cov = cover_settings(v, c)
    db.update_clip(cid, cover={**cov, "state": "making", "error": None})
    _, art = _series_art(v)
    art = art if cov["use_series"] else None
    try:
        video = _video_obj(v)
        src, off = _frames_from(v, video, c["start"], c["end"])
        at = cov["at"] - off if cov["at"] is not None else None
        if c.get("kind") in ("highlight", "pack_long"):  # a 16:9 YouTube thumbnail, like the full sermon's
            part = "pack-long" if c["kind"] == "pack_long" else f"highlight-{c['n']:02d}"
            name = f"{v['folder']}_{part}_thumbnail.jpg"
            what = "the long clip" if c["kind"] == "pack_long" else f"highlight {c['n']}"
            print(f"  Making the YouTube thumbnail for {what}")
            sermon_thumbnail(src, title_lines(cov["lines"]), cov["label"], video.workdir / "thumbnails" / name,
                             start=c["start"] - off, end=c["end"] - off, at=at, theme=cov["theme"], series_art=art)
        else:
            name = f"{v['folder']}_{'pack-reel-' if c.get('kind') == 'pack_reel' else ''}{c['n']:02d}_cover.jpg"
            print(f"  Making the cover for clip {c['n']}")
            clip_cover(src, c["start"] - off, c["end"] - off, title_lines(cov["lines"]), cov["label"],
                       video.workdir / "thumbnails" / name, at=at, theme=cov["theme"], series_art=art)
    except Exception as e:
        print(f"  Cover for clip {c['n']} failed: {e}")
        _finish_cover(cid, cov, {"state": "failed", "error": _cover_error(e)})
        return
    _finish_cover(cid, cov, {"state": "ready", "file": name, "error": None})


def _finished(used: dict, now: dict, result: dict) -> dict:
    """Settings to save after making a cover with `used`, when `now` is what is saved now.

    If the person changed something while it was being made, their change is kept and
    the cover stays queued (it is made again with the change); the new image still shows.
    """
    changed = any(now.get(k) != used.get(k) for k in CHOICES)
    out = {**now}
    if "file" in result:
        out.update(file=result["file"], version=now.get("version", 0) + 1)
    if not changed:
        out.update(result)
    return out


def _finish_cover(cid: int, used: dict, result: dict) -> None:
    c = db.get_clip(cid)
    if c:
        db.update_clip(cid, cover=_finished(used, cover_settings(db.get_video(c["video_id"]), c), result))


def _make_thumb(vid: int) -> None:
    from .thumbnails import sermon_thumbnail, title_lines
    v = db.get_video(vid)
    if not v or not v.get("sermon"):
        return
    th = thumb_settings(v)
    db.update_video(vid, thumb={**th, "state": "making", "error": None})
    _, art = _series_art(v)
    s = v["sermon"]
    name = f"{v['date']}_{slugify(s.get('title') or v['title'] or v['folder'], 40)}_sermon-thumbnail.jpg"
    print("  Making the sermon's YouTube thumbnail")
    try:
        video = _video_obj(v)
        src, off = _frames_from(v, video, s["start"], s["end"])
        sermon_thumbnail(src, title_lines(th["lines"]), th["label"], video.workdir / "thumbnails" / name,
                         start=s["start"] - off, end=s["end"] - off, at=th["at"] - off if th["at"] is not None else None,
                         theme=th["theme"], series_art=art if th["use_series"] else None)
    except Exception as e:
        print(f"  Sermon thumbnail failed: {e}")
        db.update_video(vid, thumb=_finished(th, thumb_settings(db.get_video(vid)),
                                             {"state": "failed", "error": _cover_error(e)}))
        return
    db.update_video(vid, thumb=_finished(th, thumb_settings(db.get_video(vid)),
                                         {"state": "ready", "file": name, "error": None}))


def _cover_error(e: Exception) -> str:
    msg = str(e)
    if "face" in msg.lower():
        return "No clear view of the speaker's face there. Pause the video where the speaker faces the camera, then use that frame."
    return f"Couldn't make it: {msg}"


def _remove_clip_files(video, clips: list[dict]) -> None:
    for c in clips:
        if not c.get("file"):
            continue
        stem = Path(c["file"]).stem
        for ext in (".mp4", ".ass", ".cmd"):
            (video.workdir / "clips" / f"{stem}{ext}").unlink(missing_ok=True)


def rename_clip_files(v: dict, c: dict, hook_title: str) -> str:
    """Rename a clip's files to match a new hook title; returns the new file name."""
    from .render import clip_filename
    video = _video_obj(v)
    named = {"name_title": v.get("name")} if c.get("kind") in PACK_KINDS else {}
    new = clip_filename(video, {**c, **named, "hook_title": hook_title})
    folder = video.workdir / "clips"
    old_stem, new_stem = Path(c["file"]).stem, Path(new).stem
    if old_stem == new_stem:
        return c["file"]
    for ext in (".mp4", ".ass", ".cmd"):
        src = folder / f"{old_stem}{ext}"
        if src.exists():
            src.replace(folder / f"{new_stem}{ext}")
    return new


def _cleanup_upload(source: str, video) -> None:
    """An uploaded file is copied into the video's folder; drop the upload copy."""
    uploads = (config.MEDIA_DIR / "_uploads").resolve()
    p = Path(source)
    try:
        if p.resolve().parent == uploads and p.exists() and Path(video.path).exists():
            p.unlink()
    except OSError:
        pass


# --- workers ---------------------------------------------------------------------

def _run(vid: int, fn, *args) -> None:
    _local.video_id = vid
    progress.set_hook(_progress_hook(vid))
    ai.set_reply_source(_web_reply_source(vid))
    try:
        fn(*args)
    except StudioError as e:
        print(f"Stopped: {e}")
        db.update_video(vid, status="failed", error=str(e), progress=None, ask=None)
    except Exception as e:  # keep the worker alive whatever happens
        traceback.print_exc()
        db.update_video(vid, status="failed", error=f"Unexpected error: {e}", progress=None, ask=None)
    finally:
        _local.video_id = None
        progress.set_hook(None)
        ai.set_reply_source(None)


def _pipeline_worker() -> None:
    while True:
        vid = _pipeline_q.get()
        _run(vid, _process, vid)
        _put_once(("tidy", vid))  # after the covers and thumbnails queued behind it


def _render_task(kind: str, key: int) -> None:
    from .transcribe import transcribe
    if kind == "clip":
        c = db.get_clip(key)
        if not c:
            return
        v = db.get_video(c["video_id"])
        progress.update(0)
        try:
            video = _video_obj(v, need_file=True)
            _render_one(video, transcribe(video), c)
        except StudioError as e:
            db.update_clip(c["id"], render="failed", error=str(e))
            print(f"Clip {c['n']} failed: {e}")
    elif kind == "cover":
        _make_cover(key)
    elif kind == "thumb":
        _make_thumb(key)
    elif kind == "pack_gfx":
        _make_pack_gfx(key)
    elif kind == "tidy":
        pass  # the worker tidies after every task
    else:  # the full sermon, after a trim
        from .sermon import render_sermon
        v = db.get_video(key)
        bounds = v["sermon"]
        db.update_video(key, sermon={**bounds, "render": "rendering"})
        try:
            video = _video_obj(v, need_file=True)
            out = render_sermon(video, transcribe(video), bounds)
        except StudioError as e:
            db.update_video(key, sermon={**bounds, "render": "failed", "error": str(e)})
            print(f"Sermon render failed: {e}")
            return
        db.update_video(key, sermon={**bounds, "file": out.name, "render": "ready", "error": None,
                                     "version": bounds.get("version", 0) + 1})
        if not (v.get("thumb") or {}).get("file"):
            enqueue_thumb(key)


def _render_worker() -> None:
    while True:
        kind, key = _render_q.get()
        with _waiting_lock:
            _waiting.discard((kind, key))  # a save from now on queues it again
        vid = key if kind in ("sermon", "thumb", "pack_gfx", "tidy") else (db.get_clip(key) or {}).get("video_id")
        if vid is None:
            continue
        _local.video_id = vid
        progress.set_hook(None)
        try:
            _render_task(kind, key)
            _tidy(vid)
        except Exception:
            traceback.print_exc()
        finally:
            _local.video_id = None


def enqueue(vid: int) -> None:
    _pipeline_q.put(vid)


def enqueue_clip_render(cid: int) -> None:
    db.update_clip(cid, render="queued", error=None)
    _render_q.put(("clip", cid))


def enqueue_sermon_render(vid: int) -> None:
    _render_q.put(("sermon", vid))


def enqueue_cover(cid: int) -> None:
    c = db.get_clip(cid)
    if c:
        v = db.get_video(c["video_id"])
        db.update_clip(cid, cover={**cover_settings(v, c), "state": "queued", "error": None})
        _put_once(("cover", cid))


def enqueue_thumb(vid: int) -> None:
    v = db.get_video(vid)
    if v and v.get("sermon"):
        db.update_video(vid, thumb={**thumb_settings(v), "state": "queued", "error": None})
        _put_once(("thumb", vid))


def enqueue_pack_gfx(vid: int) -> None:
    _put_once(("pack_gfx", vid))


def _put_once(task: tuple[str, int]) -> None:
    with _waiting_lock:
        if task in _waiting:
            return
        _waiting.add(task)
    _render_q.put(task)


def start() -> None:
    """Start the workers and pick up anything left unfinished when the app last stopped."""
    global _started
    if _started:
        return
    _started = True
    sys.stdout = _Router(sys.stdout)
    threading.Thread(target=_pipeline_worker, name="pipeline", daemon=True).start()
    threading.Thread(target=_render_worker, name="render", daemon=True).start()
    import_existing()
    for v in db.list_videos():
        if v["status"] in ACTIVE:
            db.update_video(v["id"], status="queued", ask=None, progress=None)
            enqueue(v["id"])
        if v.get("sermon") and v["sermon"].get("render") in ("queued", "rendering"):
            enqueue_sermon_render(v["id"])
    for c in db.clips_to_render():
        v = db.get_video(c["video_id"])
        if v and v["status"] not in ACTIVE:
            enqueue_clip_render(c["id"])
    # Covers and thumbnails that were waiting or being made when the app stopped.
    for v in db.list_videos():
        if (v.get("thumb") or {}).get("state") in ("queued", "making"):
            enqueue_thumb(v["id"])
        if v["status"] not in ACTIVE and any(((v.get("pack") or {}).get(a) or {}).get("state") in ("queued", "making")
                                             for a in ("quote", "carousel")):
            enqueue_pack_gfx(v["id"])
        for c in db.clips_for(v["id"]):
            if (c.get("cover") or {}).get("state") in ("queued", "making") and c["render"] == "ready":
                enqueue_cover(c["id"])
    # Delete YouTube downloads of videos that are finished, after the work queued above.
    for v in db.list_videos():
        if v["status"] == "ready":
            _put_once(("tidy", v["id"]))


# --- results made with the command line --------------------------------------------

def import_existing() -> None:
    """Add videos processed with clip.py (before the web app existed) to the Library."""
    if not config.MEDIA_DIR.exists():
        return
    for meta in sorted(config.MEDIA_DIR.glob("*/video.json")):
        folder = meta.parent.name
        if db.video_by_folder(folder):
            continue
        info = read_json(meta)
        clips_json = meta.parent / "clips" / "clips.json"
        sermon_json = meta.parent / "sermon.json"
        sermon_files = sorted((meta.parent / "sermon").glob("*.mp4")) if (meta.parent / "sermon").exists() else []
        clips = read_json(clips_json) if clips_json.exists() else []
        sermon = None
        if sermon_json.exists() and sermon_files:
            sermon = {**read_json(sermon_json), "file": sermon_files[0].name, "render": "ready", "version": 1}
            tpath = meta.parent / "transcript.json"
            if tpath.exists():
                sermon["music_warning"] = _music_warning(sermon, read_json(tpath))
        if not clips and not sermon:
            continue  # never finished; leave it for clip.py or a new run
        vid = db.add_video(info["source"], "clip" if clips else "sermon", info["title"], status="ready",
                           folder=folder, date=info["date"], duration=info["duration"],
                           detail="Imported from the command line", sermon=sermon)
        db.replace_clips(vid, [{
            "n": c["n"], "start": c["start"], "end": c["end"], "hook_title": c.get("hook_title", ""),
            "emphasis_words": c.get("emphasis_words", []), "reason": c.get("reason", ""),
            "score": c.get("score"), "status": "pending",
            "render": "ready" if c.get("file") and (meta.parent / "clips" / c["file"]).exists() else "queued",
            "file": c.get("file"), "version": 1,
        } for c in clips])


def delete(vid: int) -> str | None:
    """Remove a video, its clips and its media folder. Returns a problem, or None."""
    v = db.get_video(vid)
    if not v:
        return "Not found."
    if v["status"] in ACTIVE - {"queued", "waiting", "failed"}:
        return "This video is still being processed. Wait for it to finish, then delete it."
    if v["status"] in ("queued", "waiting"):
        cancel(vid)
    db.delete_video(vid)
    if v["folder"]:
        folder = (config.MEDIA_DIR / v["folder"]).resolve()
        if folder.parent == config.MEDIA_DIR.resolve() and folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
    return None
