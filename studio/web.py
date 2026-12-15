"""The web app's API (FastAPI). The pages themselves are static files in web/."""

from __future__ import annotations

import re
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai, brand, config, db, ideas, jobs, pack, update
from .util import StudioError, fmt_time, read_json, slugify

WEB_DIR = config.ROOT / "web"
MODES = {"clip", "sermon", "highlights", "pack"}  # "captions" comes later in Phase 4
WIDE = ("highlight", "pack_long")
TRIM_MIN, TRIM_MAX = 5.0, 180.0           # short clips
HL_TRIM_MIN, HL_TRIM_MAX = 60.0, 720.0    # highlights
WINDOW = 45.0  # seconds of transcript shown either side of a clip for trimming



@asynccontextmanager
async def _lifespan(_app):
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    jobs.start()
    yield


app = FastAPI(title="CFC Clipping Studio", lifespan=_lifespan)


@app.middleware("http")
async def _no_stale_pages(request, call_next):
    """After an update, the browser must pick up the new screens, not a cached copy."""
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _video_or_404(vid: int) -> dict:
    v = db.get_video(vid)
    if not v:
        raise HTTPException(404, "That video is not in the library.")
    return v


def _clip_or_404(cid: int) -> dict:
    c = db.get_clip(cid)
    if not c:
        raise HTTPException(404, "That clip no longer exists.")
    return c


def _transcript(v: dict) -> dict:
    if not v.get("folder"):
        raise HTTPException(409, "This video has no transcript yet.")
    path = config.MEDIA_DIR / v["folder"] / "transcript.json"
    if not path.exists():
        raise HTTPException(409, "This video has no transcript yet.")
    return read_json(path)


def _window(transcript: dict, start: float, end: float) -> dict:
    words = transcript["words"]
    music = transcript["music"]
    out = []
    for i, w in enumerate(words):
        if w["e"] < start or w["s"] > end:
            continue
        in_music = any(w["s"] < me and w["e"] > ms for ms, me in music)
        out.append({"i": i, "w": w["w"], "s": w["s"], "e": w["e"], "music": in_music})
    return {"from": start, "to": end, "words": out,
            "music": [m for m in music if m[1] > start and m[0] < end]}


# --- app info --------------------------------------------------------------------

BOOT = str(time.time())  # changes on every restart, so open pages know to load the new screens


@app.get("/api/info")
def info() -> dict:
    return {"ai_mode": ai.mode(), "model": config.CLAUDE_MODEL, "media_dir": str(config.MEDIA_DIR),
            "chat": ai.chat(), "chats": ai.CHATS,
            "clip_min": config.CLIP_MIN_SECONDS, "clip_max": config.CLIP_MAX_SECONDS,
            "hl_min": config.HIGHLIGHT_MIN_SECONDS, "hl_max": config.HIGHLIGHT_MAX_SECONDS,
            "hl_count": config.HIGHLIGHT_COUNT, "boot": BOOT, "version": config.VERSION}


@app.get("/api/update")
def update_status(force: bool = False) -> dict:
    return update.status(force)


class UpdateGo(BaseModel):
    go: bool  # a JSON body, so another website can't start an update from the browser


@app.post("/api/update")
def update_start(body: UpdateGo) -> dict:
    if not body.go:
        return {"ok": False}
    try:
        update.start()
    except (OSError, RuntimeError) as e:
        raise HTTPException(502, f"Couldn't start the update: {e}") from e
    return {"ok": True}


class ChatChoice(BaseModel):
    app: str


@app.put("/api/chat")
def set_chat(body: ChatChoice) -> dict:
    """Which AI chat the paste step uses (Claude, ChatGPT, Gemini or another)."""
    try:
        ai.set_chat(body.app)
    except StudioError as e:
        raise HTTPException(400, str(e))
    return {"chat": ai.chat()}


# --- videos ----------------------------------------------------------------------

class NewVideo(BaseModel):
    source: str
    mode: str = "clip"
    title: str | None = None
    series_id: int | None = None


def _series_for_new(series_id: int | None) -> int | None:
    if series_id is not None and not db.get_series(series_id):
        raise HTTPException(400, "That sermon series no longer exists.")
    return series_id


@app.get("/api/videos")
def list_videos() -> list[dict]:
    return db.list_videos()


@app.post("/api/videos")
def add_video(body: NewVideo) -> dict:
    source = body.source.strip()
    if body.mode not in MODES:
        raise HTTPException(400, "That mode isn't available yet.")
    if not re.match(r"^(https?://|www\.|youtube\.com|youtu\.be)", source):
        raise HTTPException(400, "Paste a YouTube link (it starts with https://).")
    vid = db.add_video(source, body.mode, (body.title or "").strip() or None,
                       series_id=_series_for_new(body.series_id))
    jobs.enqueue(vid)
    return {"id": vid}


@app.post("/api/videos/upload")
def upload_video(file: UploadFile = File(...), mode: str = Form("clip"), title: str = Form(""),
                 series_id: str = Form("")) -> dict:
    if mode not in MODES:
        raise HTTPException(400, "That mode isn't available yet.")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"):
        raise HTTPException(400, "Upload a video file (.mp4, .mov, .m4v, .mkv or .webm).")
    uploads = config.MEDIA_DIR / "_uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    dest = uploads / f"{slugify(Path(file.filename).stem, 60)}{suffix}"
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out, length=16 * 1024 * 1024)
    vid = db.add_video(str(dest.resolve()), mode, title.strip() or Path(file.filename).stem,
                       series_id=_series_for_new(int(series_id) if series_id.strip() else None))
    jobs.enqueue(vid)
    return {"id": vid}


@app.get("/api/videos/{vid}")
def get_video(vid: int) -> dict:
    v = _video_or_404(vid)
    v["clips"] = db.clips_for(vid)
    v["source_file"] = None
    if v["folder"]:
        meta = config.MEDIA_DIR / v["folder"] / "video.json"
        if meta.exists() and Path(read_json(meta)["path"]).exists():  # gone once a YouTube download is tidied
            v["source_file"] = Path(read_json(meta)["path"]).name
    v["series"] = db.get_series(v["series_id"]) if v.get("series_id") else None
    workdir = config.MEDIA_DIR / (v["folder"] or "_none")
    for c in v["clips"]:
        c["cover"] = jobs.cover_settings(v, c)
        c["cover"]["suggest"] = ideas.cover_ideas(c, workdir, c["cover"]["lines"])
    v["thumb"] = jobs.thumb_settings(v) if v.get("sermon") else None
    if v.get("pack"):
        from .graphics import CAROUSEL_DESIGNS, QUOTE_DESIGNS
        v["pack"]["designs"] = {"quote": QUOTE_DESIGNS, "carousel": CAROUSEL_DESIGNS}
        for a in ("quote", "carousel"):
            if v["pack"].get(a) is not None:
                v["pack"][a].setdefault("design", "navy")
        v["pack"]["order"] = pack.assets(v, v["clips"])
    if v["thumb"]:
        v["thumb"]["suggest"] = ideas.thumb_ideas(v, v["clips"], workdir, v["thumb"]["lines"])
    return v


class VideoEdit(BaseModel):
    series_id: int | None = None
    name: str | None = None  # "" goes back to the name found in the video's title


@app.patch("/api/videos/{vid}")
def edit_video(vid: int, body: VideoEdit) -> dict:
    v = _video_or_404(vid)
    sent = body.model_fields_set
    if "series_id" in sent:
        sid = _series_for_new(body.series_id)
        if sid != v.get("series_id"):
            db.update_video(vid, series_id=sid)
            _remake_series_art(vid)
    if "name" in sent:
        name = " ".join((body.name or "").split())
        if len(name) > 80:
            raise HTTPException(400, "Keep the name under 80 letters.")
        if name != (v.get("custom_name") or ""):
            db.update_video(vid, custom_name=name or None)
            _rename_pack_files(vid)
    return get_video(vid)


def _rename_pack_files(vid: int) -> None:
    """Weekly pack clip files carry the video's name; keep them in step with a rename."""
    v = db.get_video(vid)
    for c in db.clips_for(vid):
        if c.get("kind") in jobs.PACK_KINDS and c.get("file") and c.get("render") == "ready":
            new = jobs.rename_clip_files(v, c, c.get("hook_title") or "")
            if new != c["file"]:
                db.update_clip(c["id"], file=new)


def _remake_series_art(vid: int) -> None:
    """The series changed: covers and the thumbnail that use its artwork are made again,
    and a label still showing the old series name gets the new one."""
    v = db.get_video(vid)
    new_label = jobs._default_label(v)
    for c in db.clips_for(vid):
        cov = c.get("cover")
        if not cov or not cov.get("file"):
            continue
        if not cov.get("label_set"):
            db.update_clip(c["id"], cover={**cov, "label": new_label})
        if cov.get("use_series", False):
            jobs.enqueue_cover(c["id"])
    th = v.get("thumb")
    if th and th.get("file"):
        if not th.get("label_set"):
            db.update_video(vid, thumb={**th, "label": jobs.thumb_settings({**v, "thumb": None})["label"]})
        if th.get("use_series", False):
            jobs.enqueue_thumb(vid)


class CoverEdit(BaseModel):
    lines: list[str] | None = None
    label: str | None = None
    at: float | None = None          # a time in the source video, or null to let the app choose
    theme: str | None = None
    use_series: bool | None = None


def _apply_cover_edit(cur: dict, body: CoverEdit, lo: float, hi: float) -> dict:
    sent = body.model_fields_set
    new = dict(cur)
    if "lines" in sent and body.lines is not None:
        lines = [x.strip() for x in body.lines if x.strip()][:5]
        if not lines:
            raise HTTPException(400, "Type the words for the cover (one line per row).")
        if any(len(x) > 40 for x in lines):
            raise HTTPException(400, "Keep each line under 40 letters so it stays big enough to read.")
        new["lines"] = lines
    if "label" in sent and body.label is not None and body.label.strip()[:60] != cur.get("label"):
        new["label"] = body.label.strip()[:60]
        new["label_set"] = True  # typed by hand: a series change no longer replaces it
    if "at" in sent:
        if body.at is not None and not (lo - 0.5 <= body.at <= hi + 0.5):
            raise HTTPException(400, "That frame is outside this video.")
        new["at"] = body.at
    if "theme" in sent and body.theme is not None:
        from .thumbnails import THEMES
        if body.theme not in THEMES:
            raise HTTPException(400, "Pick one of the designs in the list.")
        new["theme"] = body.theme
    if "use_series" in sent and body.use_series is not None:
        new["use_series"] = body.use_series
    return new


@app.patch("/api/clips/{cid}/cover")
def edit_cover(cid: int, body: CoverEdit) -> dict:
    c = _clip_or_404(cid)
    v = db.get_video(c["video_id"])
    cov = _apply_cover_edit(jobs.cover_settings(v, c), body, c["start"], c["end"])
    db.update_clip(cid, cover=cov)
    jobs.enqueue_cover(cid)
    c = db.get_clip(cid)
    c["cover"] = jobs.cover_settings(v, c)
    return c


@app.patch("/api/videos/{vid}/thumb")
def edit_thumb(vid: int, body: CoverEdit) -> dict:
    v = _video_or_404(vid)
    if not v.get("sermon"):
        raise HTTPException(409, "This video has no full sermon yet.")
    th = _apply_cover_edit(jobs.thumb_settings(v), body, v["sermon"]["start"], v["sermon"]["end"])
    db.update_video(vid, thumb=th)
    jobs.enqueue_thumb(vid)
    return jobs.thumb_settings(db.get_video(vid))


@app.post("/api/videos/{vid}/rerender")
def rerender_all(vid: int) -> dict:
    """Render every clip again, for example after a brand kit change."""
    v = _video_or_404(vid)
    if v["status"] in jobs.ACTIVE:
        raise HTTPException(409, "This video is still being processed. Wait for it to finish.")
    clips = [c for c in db.clips_for(vid) if c["status"] != "rejected"]
    for c in clips:
        jobs.enqueue_clip_render(c["id"])
    return {"queued": len(clips)}


# --- sermon series ---------------------------------------------------------------

SERIES_DIR = config.MEDIA_DIR / "series"
COVER_TYPES = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}


def _series_or_404(sid: int) -> dict:
    s = db.get_series(sid)
    if not s:
        raise HTTPException(404, "That sermon series no longer exists.")
    return s


def _save_cover(sid: int, name: str, file: UploadFile) -> str:
    """Check the upload really is an image, save it under a new name (so browsers
    don't show the old one) and remove the image it replaces."""
    from PIL import Image, UnidentifiedImageError
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in COVER_TYPES:
        raise HTTPException(400, "Upload the series cover as a .jpg, .png or .webp image.")
    SERIES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SERIES_DIR / f"_upload-{sid}{suffix}"
    with tmp.open("wb") as out:
        shutil.copyfileobj(file.file, out, length=8 * 1024 * 1024)
    try:
        with Image.open(tmp) as im:
            im.verify()
        with Image.open(tmp) as im:
            w, h = im.size
    except (UnidentifiedImageError, OSError):
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, "That file isn't an image we can read.")
    if w < 640 or h < 360:
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, f"That image is only {w}×{h}. Use the full-size series art.")
    old = (db.get_series(sid) or {}).get("cover")
    dest = f"{slugify(name, 50) or 'series'}-{sid}-{db.now().replace(':', '').replace('-', '')}{suffix}"
    tmp.replace(SERIES_DIR / dest)
    if old and old != dest:
        (SERIES_DIR / old).unlink(missing_ok=True)
    return dest


@app.get("/api/series")
def list_series() -> dict:
    return {"series": db.list_series(), "current": db.current_series_id()}


@app.post("/api/series")
def add_series(name: str = Form(...), file: UploadFile = File(...)) -> dict:
    name = name.strip()
    if not name:
        raise HTTPException(400, "Give the series a name.")
    sid = db.add_series(name)
    try:
        db.update_series(sid, cover=_save_cover(sid, name, file))
    except HTTPException:
        with db._lock:
            db.conn().execute("DELETE FROM series WHERE id = ?", (sid,))
        raise
    return db.get_series(sid)


@app.put("/api/series/{sid}/cover")
def replace_cover(sid: int, file: UploadFile = File(...)) -> dict:
    s = _series_or_404(sid)
    db.update_series(sid, cover=_save_cover(sid, s["name"], file))
    return db.get_series(sid)


class SeriesEdit(BaseModel):
    name: str


@app.patch("/api/series/{sid}")
def rename_series(sid: int, body: SeriesEdit) -> dict:
    _series_or_404(sid)
    if not body.name.strip():
        raise HTTPException(400, "Give the series a name.")
    db.update_series(sid, name=body.name.strip())
    return db.get_series(sid)


class Reply(BaseModel):
    text: str


@app.post("/api/videos/{vid}/reply")
def reply(vid: int, body: Reply) -> dict:
    problem = jobs.submit_reply(vid, body.text)
    if problem:
        raise HTTPException(400, problem)
    return {"ok": True}


@app.post("/api/videos/{vid}/cancel")
def cancel(vid: int) -> dict:
    if not jobs.cancel(vid):
        raise HTTPException(409, "Only a video that is queued or waiting for the AI's reply can be cancelled.")
    return {"ok": True}


class Rerun(BaseModel):
    mode: str
    reselect: bool = True


@app.post("/api/videos/{vid}/rerun")
def rerun(vid: int, body: Rerun) -> dict:
    v = _video_or_404(vid)
    if body.mode not in MODES:
        raise HTTPException(400, "That mode isn't available yet.")
    if v["status"] in jobs.ACTIVE:
        raise HTTPException(409, "This video is still being processed.")
    db.update_video(vid, mode=body.mode, status="queued", error=None, progress=None,
                    reselect=1 if body.reselect else 0, detail="Queued")
    jobs.enqueue(vid)
    return {"ok": True}


@app.delete("/api/videos/{vid}")
def delete_video(vid: int) -> dict:
    problem = jobs.delete(vid)
    if problem:
        raise HTTPException(409, problem)
    return {"ok": True}


# --- clips -----------------------------------------------------------------------

class ClipEdit(BaseModel):
    hook_title: str | None = None
    emphasis_words: list[str] | None = None
    status: str | None = None         # pending | approved | rejected
    start: float | None = None        # a new range re-renders the clip
    end: float | None = None


@app.get("/api/clips/{cid}/words")
def clip_words(cid: int) -> dict:
    c = _clip_or_404(cid)
    v = _video_or_404(c["video_id"])
    t = _transcript(v)
    pad = 120.0 if c.get("kind") in WIDE else WINDOW
    return _window(t, max(0.0, c["start"] - pad), min(v["duration"] or 1e9, c["end"] + pad))


@app.patch("/api/clips/{cid}")
def edit_clip(cid: int, body: ClipEdit) -> dict:
    from .cut import music_overlap, pad_into_silence, word_span
    c = _clip_or_404(cid)
    v = _video_or_404(c["video_id"])
    changes: dict = {}
    if body.hook_title is not None:
        title = body.hook_title.strip()
        if not title:
            raise HTTPException(400, "The hook title can't be empty.")
        changes["hook_title"] = title
    if body.emphasis_words is not None:
        changes["emphasis_words"] = [w.strip() for w in body.emphasis_words if w.strip()][:6]
    if body.status is not None:
        if body.status not in ("pending", "approved", "rejected"):
            raise HTTPException(400, "Unknown status.")
        changes["status"] = body.status

    rerender = False
    if body.start is not None or body.end is not None:
        if c["render"] in ("queued", "rendering"):
            raise HTTPException(409, "This clip is still rendering. Try again when it's done.")
        t = _transcript(v)
        span = word_span(t["words"], body.start if body.start is not None else c["start"],
                         body.end if body.end is not None else c["end"])
        if span is None:
            raise HTTPException(400, "There are no words between those points.")
        start, end = pad_into_silence(t["words"], *span)
        if c.get("kind") in WIDE:
            if end - start < HL_TRIM_MIN:
                raise HTTPException(400, f"A highlight must be at least {HL_TRIM_MIN / 60:.0f} minute.")
            if end - start > HL_TRIM_MAX:
                raise HTTPException(400, f"A highlight can be at most {HL_TRIM_MAX / 60:.0f} minutes.")
        elif end - start < TRIM_MIN:
            raise HTTPException(400, f"A clip must be at least {TRIM_MIN:.0f} seconds.")
        elif end - start > TRIM_MAX:
            raise HTTPException(400, f"A clip can be at most {TRIM_MAX:.0f} seconds.")
        hits = music_overlap(start, end, t["music"])
        if hits:
            raise HTTPException(400, "That range runs into music at "
                                + ", ".join(f"{fmt_time(a)}-{fmt_time(b)}" for a, b in hits)
                                + ". Clips must not include worship songs or performed music.")
        if abs(start - c["start"]) > 0.01 or abs(end - c["end"]) > 0.01:
            changes.update(start=start, end=end)
            rerender = True
    if not rerender and changes.get("hook_title", c["hook_title"]) != c["hook_title"] and c["file"]:
        try:  # file names carry the hook title
            changes["file"] = jobs.rename_clip_files(v, c, changes["hook_title"])
        except OSError:
            raise HTTPException(409, "Couldn't rename the clip's file. Pause its video and save again.")

    db.update_clip(cid, **changes)
    if rerender:
        jobs.enqueue_clip_render(cid)
    return db.get_clip(cid)


@app.post("/api/clips/{cid}/render")
def rerender_clip(cid: int) -> dict:
    c = _clip_or_404(cid)
    if c["render"] in ("queued", "rendering"):
        raise HTTPException(409, "This clip is already rendering.")
    jobs.enqueue_clip_render(cid)
    return db.get_clip(cid)


# --- weekly content pack -------------------------------------------------------------

class PackPoint(BaseModel):
    heading: str
    one_line: str


class PackEdit(BaseModel):
    quote_text: str | None = None
    quote_status: str | None = None
    quote_design: str | None = None
    carousel_design: str | None = None
    carousel_title: str | None = None
    carousel_points: list[PackPoint] | None = None
    carousel_status: str | None = None
    sermon_status: str | None = None
    captions: dict[str, str] | None = None


def _pack_or_404(v: dict) -> dict:
    if not v.get("pack"):
        raise HTTPException(404, "This video has no weekly pack yet.")
    return {k: (dict(x) if isinstance(x, dict) else x) for k, x in v["pack"].items()}


@app.patch("/api/videos/{vid}/pack")
def edit_pack(vid: int, body: PackEdit) -> dict:
    v = _video_or_404(vid)
    pk = _pack_or_404(v)
    remake = False
    for asset, st in (("quote", body.quote_status), ("carousel", body.carousel_status),
                      ("sermon", body.sermon_status)):
        if st is not None:
            if st not in ("pending", "approved", "rejected"):
                raise HTTPException(400, "Unknown status.")
            pk[asset] = {**(pk.get(asset) or {}), "status": st}
    for asset, design in (("quote", body.quote_design), ("carousel", body.carousel_design)):
        if design is not None and design != pk[asset].get("design"):
            try:
                pack.save_settings({f"{asset}_design": design})  # the next pack starts with it too
            except ValueError as e:
                raise HTTPException(400, str(e))
            pk[asset].update(design=design, state="queued", error=None)
            remake = True
    if body.quote_text is not None:
        text = " ".join(body.quote_text.split()).strip('"“” ')
        if not text:
            raise HTTPException(400, "The quote can't be empty.")
        if len(text.split()) > 40:
            raise HTTPException(400, "Keep the quote to 40 words or fewer; it has to be read at a glance.")
        if text != pk["quote"].get("text"):
            pk["quote"].update(text=text, state="queued", error=None)
            remake = True
    if body.carousel_title is not None or body.carousel_points is not None:
        car = pk["carousel"]
        title = (body.carousel_title if body.carousel_title is not None else car.get("title", "")).strip()
        points = ([{"heading": p.heading.strip(), "one_line": p.one_line.strip()} for p in body.carousel_points
                   if p.heading.strip()] if body.carousel_points is not None else car.get("points", []))
        if not title:
            raise HTTPException(400, "The carousel needs a title.")
        if not pack.POINTS_MIN - 1 <= len(points) <= pack.POINTS_MAX + 1:
            raise HTTPException(400, f"Give the carousel {pack.POINTS_MIN - 1} to {pack.POINTS_MAX + 1} points.")
        if title != car.get("title") or points != car.get("points"):
            car.update(title=title, points=points, state="queued", error=None)
            remake = True
    if body.captions is not None:
        pk["captions"] = {**(pk.get("captions") or {}),
                          **{k: t.strip() for k, t in body.captions.items() if pack.is_asset(k) and k != "sermon"}}
    db.update_video(vid, pack=pk)
    if remake:
        jobs.enqueue_pack_gfx(vid)
    return get_video(vid)


class PackRegen(BaseModel):
    asset: str


@app.post("/api/videos/{vid}/pack/regenerate")
def regenerate_pack(vid: int, body: PackRegen) -> dict:
    v = _video_or_404(vid)
    pk = _pack_or_404(v)
    if not pack.is_asset(body.asset) or body.asset == "sermon":
        raise HTTPException(400, "Unknown post. (To change the full sermon, adjust its start and end.)")
    if v["status"] in jobs.ACTIVE:
        raise HTTPException(409, "This video is still being processed. Wait for it to finish.")
    rendering = [c for c in db.clips_for(vid) if c["kind"] in jobs.PACK_KINDS and c["render"] in ("queued", "rendering")]
    if rendering:
        raise HTTPException(409, "A video in this pack is still rendering. Try again when it's done.")
    pk["regen"] = body.asset
    db.update_video(vid, pack=pk, mode="pack", status="queued", error=None, progress=None, reselect=0,
                    detail="Queued")
    jobs.enqueue(vid)
    return {"ok": True}


class PackSettings(BaseModel):
    church: str | None = None
    invite: str | None = None
    times: str | None = None
    web: str | None = None


@app.get("/api/pack/settings")
def get_pack_settings() -> dict:
    return pack.settings()


@app.put("/api/pack/settings")
def save_pack_settings(body: PackSettings) -> dict:
    before = pack.settings()
    try:
        after = pack.save_settings(body.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(400, str(e))
    # The closing slide of every carousel shows these; remake the carousels that use them.
    if any(before[k] != after[k] for k in ("church", "invite", "times", "web")):
        for v in db.list_videos():
            car = (v.get("pack") or {}).get("carousel")
            if car and car.get("state") == "ready":
                full = db.get_video(v["id"])
                pk = {**full["pack"], "carousel": {**car, "state": "queued"}}
                db.update_video(v["id"], pack=pk)
                jobs.enqueue_pack_gfx(v["id"])
    return after


@app.post("/api/videos/{vid}/pack/export")
def export_pack(vid: int) -> dict:
    v = _video_or_404(vid)
    pk = _pack_or_404(v)
    try:
        result = pack.export(v, db.clips_for(vid))
    except StudioError as e:
        raise HTTPException(400, str(e))
    pk["export"] = result
    db.update_video(vid, pack=pk)
    return result


@app.get("/api/videos/{vid}/pack/zip")
def pack_zip(vid: int) -> FileResponse:
    v = _video_or_404(vid)
    ex = (v.get("pack") or {}).get("export")
    folder = Path(ex["folder"]) if ex else None
    if not folder or not folder.is_dir():
        raise HTTPException(404, "Export the pack first.")
    zpath = pack.EXPORT_DIR / f"{folder.name}.zip"
    shutil.make_archive(str(zpath.with_suffix("")), "zip", folder)
    return FileResponse(zpath, filename=zpath.name, media_type="application/zip")


# --- full sermon -------------------------------------------------------------------

class SermonEdit(BaseModel):
    title: str | None = None
    description: str | None = None
    start: float | None = None
    end: float | None = None


@app.get("/api/videos/{vid}/sermon/words")
def sermon_words(vid: int) -> dict:
    v = _video_or_404(vid)
    s = v.get("sermon")
    if not s:
        raise HTTPException(404, "This video has no sermon cut yet.")
    t = _transcript(v)
    return {"start": _window(t, max(0.0, s["start"] - 90), s["start"] + 60),
            "end": _window(t, max(0.0, s["end"] - 60), min(v["duration"] or 1e9, s["end"] + 90))}


@app.patch("/api/videos/{vid}/sermon")
def edit_sermon(vid: int, body: SermonEdit) -> dict:
    from .cut import music_overlap
    from .ingest import Video
    from .sermon import set_sermon_range
    v = _video_or_404(vid)
    s = v.get("sermon")
    if not s:
        raise HTTPException(404, "This video has no sermon cut yet.")
    if s.get("render") in ("queued", "rendering"):
        raise HTTPException(409, "The sermon is still rendering. Try again when it's done.")
    s = {**s}
    if body.title is not None:
        s["title"] = body.title.strip()
    if body.description is not None:
        s["description"] = body.description.strip()
    rerender = False
    if body.start is not None or body.end is not None:
        video = Video(**read_json(config.MEDIA_DIR / v["folder"] / "video.json"))
        t = _transcript(v)
        start = body.start if body.start is not None else s["start"]
        end = body.end if body.end is not None else s["end"]
        if end - start < 60:
            raise HTTPException(400, "The sermon must be at least a minute long.")
        try:
            new = set_sermon_range(video, t, s, start, end)
        except Exception as e:
            raise HTTPException(400, str(e))
        if abs(new["start"] - s["start"]) > 0.01 or abs(new["end"] - s["end"]) > 0.01:
            rerender = True
        s = new
        s["music_warning"] = [m for m in music_overlap(s["start"], s["end"], t["music"], tolerance=3)]
    _write_sermon_txt(v, s)
    if rerender:
        s["render"] = "queued"
    db.update_video(vid, sermon=s)
    if rerender:
        jobs.enqueue_sermon_render(vid)
    return db.get_video(vid)["sermon"]


def _write_sermon_txt(v: dict, s: dict) -> None:
    """Keep the .txt beside the sermon video in step with the edited title and description."""
    if not s.get("file"):
        return
    txt = config.MEDIA_DIR / v["folder"] / "sermon" / (Path(s["file"]).stem + ".txt")
    duration = s["end"] - s["start"]
    txt.write_text(f"{s.get('title') or v['title']}\n\n{(s.get('description') or '').strip()}\n\n"
                   f"Sermon from {v['date']}, {fmt_time(duration)}.\n"
                   f"Cut from {fmt_time(s['start'])} to {fmt_time(s['end'])} of the service recording.\n",
                   encoding="utf-8")


# --- brand kit ---------------------------------------------------------------------

def _brand_state() -> dict:
    return {"kit": brand.load(), "defaults": brand.DEFAULTS, "limits": brand.LIMITS,
            "fonts": brand.fonts(), "logos": brand.logos(), "positions": list(brand.POSITIONS)}


@app.get("/api/brand")
def get_brand() -> dict:
    return _brand_state()


@app.put("/api/brand")
def save_brand(kit: dict) -> dict:
    try:
        brand.save(kit)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _brand_state()


@app.post("/api/brand/reset")
def reset_brand() -> dict:
    brand.reset()
    return _brand_state()


@app.post("/api/brand/preview")
def preview_brand(kit: dict) -> Response:
    try:
        png = brand.preview(brand.validate(kit))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/brand/fonts")
def upload_font(file: UploadFile = File(...)) -> dict:
    try:
        brand.add_font(file.filename, file.file)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _brand_state()


@app.post("/api/brand/logos")
def upload_logo(file: UploadFile = File(...)) -> dict:
    try:
        brand.add_logo(file.filename, file.file)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _brand_state()


@app.get("/api/brand/logos/{name}")
def logo_file(name: str) -> FileResponse:
    p = brand.logo_path(Path(name).name)
    if not p:
        raise HTTPException(404, "No such logo.")
    return FileResponse(p)


# --- files -----------------------------------------------------------------------

class _Media(StaticFiles):
    """Serve media files, but not the database or the uploads folder."""

    def lookup_path(self, path: str):
        if path.startswith(("_uploads", "studio.db", "series/_upload", "brand/_")):
            return "", None
        return super().lookup_path(path)


config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/media", _Media(directory=config.MEDIA_DIR), name="media")
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})
