"""The brand kit: the fonts, colours, caption style, hook title and logo applied to
every clip, so each one looks like CFC without styling it by hand.

The kit is saved once (in the app's database) and read at render time. Fonts and
logos come from two places: the files that ship with Clipping Studio (`fonts/`,
`brand/`) and files uploaded on the Brand kit screen (`media/brand/`).
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from . import config, db

SHIPPED_FONTS = config.ROOT / "fonts"
SHIPPED_LOGOS = config.ROOT / "brand"
UPLOAD_DIR = config.MEDIA_DIR / "brand"
RENDER_FONTS = UPLOAD_DIR / "_render-fonts"  # .ttf/.otf copies the subtitle renderer can read

FONT_TYPES = (".ttf", ".otf", ".woff", ".woff2")
LOGO_TYPES = (".png",)
POSITIONS = ("top-left", "top-center", "top-right", "bottom-left", "bottom-right")

DEFAULTS: dict = {
    # captions
    "caption_font": "CircularStd-Medium.otf",
    "caption_size": 78,             # pixels, on a 1080x1920 frame
    "caption_color": "#FFFFFF",
    "highlight_color": "#AED2D3",   # the word being spoken
    "emphasis_color": "#F2B8B3",    # Claude's emphasis words
    "caption_box": True,            # a dark pill behind each line
    "box_color": "#013440",
    "box_opacity": 80,              # percent
    "words_per_line": 3,            # 2-4
    "caption_position": 27,         # percent of the height, up from the bottom
    "uppercase": False,
    # hook title
    "hook_on": True,
    "hook_font": "QuincyCF-Bold.woff",
    "hook_size": 92,
    "hook_color": "#FFFFFF",
    "hook_box_color": "#013440",
    "hook_seconds": 2.5,
    "hook_position": 52,            # percent of the height, down from the top (over the chest, clear of the face)
    # logo
    "logo_on": True,
    "logo_file": "CFC-Logo_OneColor-White.png",
    "logo_width": 30,               # percent of the width
    "logo_opacity": 90,             # percent
    "logo_position": "top-center",
    "logo_when": "end",             # "end": an end card over the last seconds; "always": in a corner throughout
    "logo_end_seconds": 3.0,
}
LOGO_WHEN = ("end", "always")

LIMITS = {
    "caption_size": (48, 130), "box_opacity": (0, 100), "words_per_line": (2, 4),
    "caption_position": (12, 45), "hook_size": (56, 150), "hook_seconds": (0.5, 5.0),
    "hook_position": (8, 70), "logo_width": (8, 60), "logo_opacity": (10, 100),
    "logo_end_seconds": (1.5, 6.0),
}
COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


# --- the saved kit ------------------------------------------------------------------

def load() -> dict:
    saved = db.get_setting("brand") or {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def validate(kit: dict) -> dict:
    """Return a complete, checked kit, or raise ValueError with a message for the page."""
    out = {**DEFAULTS}
    for k, v in kit.items():
        if k not in DEFAULTS:
            continue
        d = DEFAULTS[k]
        if isinstance(d, bool):
            out[k] = bool(v)
        elif isinstance(d, (int, float)):
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{k.replace('_', ' ').capitalize()} must be a number.")
            lo, hi = LIMITS[k]
            v = min(hi, max(lo, v))
            out[k] = int(round(v)) if isinstance(d, int) else round(v, 2)
        elif k.endswith("_color"):
            if not COLOR.match(str(v)):
                raise ValueError(f"{k.replace('_', ' ').capitalize()} must be a colour like #013440.")
            out[k] = str(v).upper()
        elif k == "logo_position":
            if v not in POSITIONS:
                raise ValueError("Pick a logo position from the list.")
            out[k] = v
        elif k == "logo_when":
            if v not in LOGO_WHEN:
                raise ValueError("Pick when the logo shows.")
            out[k] = v
        elif k in ("caption_font", "hook_font"):
            if not any(f["file"] == v for f in fonts()):
                raise ValueError("That font isn't installed. Upload it first.")
            out[k] = v
        elif k == "logo_file":
            if not any(lg["file"] == v for lg in logos()):
                raise ValueError("That logo isn't there any more. Upload it again.")
            out[k] = v
    return out


def save(kit: dict) -> dict:
    kit = validate(kit)
    db.set_setting("brand", kit)
    return kit


def reset() -> dict:
    db.set_setting("brand", {})
    return load()


# --- fonts ------------------------------------------------------------------------

def _font_path(name: str) -> Path | None:
    for folder in (UPLOAD_DIR / "fonts", SHIPPED_FONTS):
        p = folder / name
        if p.is_file():
            return p
    return None


def _font_info(path: Path) -> dict | None:
    from PIL import ImageFont
    try:
        family, style = ImageFont.truetype(str(path), 20).getname()
    except OSError:
        return None
    return {"file": path.name, "family": family, "style": style or "Regular",
            "bold": "bold" in (style or "").lower(), "label": f"{family} {style}".replace(" Regular", ""),
            "uploaded": path.parent == UPLOAD_DIR / "fonts"}


def fonts() -> list[dict]:
    out, seen = [], set()
    for folder in (UPLOAD_DIR / "fonts", SHIPPED_FONTS):
        if not folder.is_dir():
            continue
        for p in sorted(folder.iterdir()):
            if p.suffix.lower() in FONT_TYPES and p.name not in seen:
                info = _font_info(p)
                if info:
                    seen.add(p.name)
                    out.append(info)
    return out


def font(name: str) -> dict:
    """The font to use for a kit setting; falls back to Arial when the file is missing
    (for example on a computer the CFC fonts haven't been copied to)."""
    p = _font_path(name)
    info = _font_info(p) if p else None
    return info or {"file": None, "family": "Arial", "style": "Bold", "bold": True, "label": "Arial Bold"}


def render_font_dir() -> Path:
    """A folder of every font as .ttf/.otf, for the subtitle renderer (it can't read .woff)."""
    RENDER_FONTS.mkdir(parents=True, exist_ok=True)
    wanted = set()
    for f in fonts():
        src = _font_path(f["file"])
        if src.suffix.lower() in (".woff", ".woff2"):
            dest = RENDER_FONTS / (src.stem + ".ttf")
            if not dest.exists() or dest.stat().st_mtime < src.stat().st_mtime:
                from fontTools.ttLib import TTFont
                tt = TTFont(str(src))
                tt.flavor = None
                tt.save(str(dest))
        else:
            dest = RENDER_FONTS / src.name
            if not dest.exists() or dest.stat().st_mtime < src.stat().st_mtime:
                shutil.copy2(src, dest)
        wanted.add(dest.name)
    for p in RENDER_FONTS.iterdir():
        if p.name not in wanted:
            p.unlink(missing_ok=True)
    return RENDER_FONTS


# --- logos ------------------------------------------------------------------------

_LOGO_LABELS = {
    "CFC-Logo_OneColor-White.png": "Full logo, white",
    "CFC-Logo_FullColor-Dark.png": "Full logo, colour",
    "CFC-Cross_OneColor-White.png": "Cross, white",
    "CFC-Cross_FullColor-Dark.png": "Cross, colour",
}


def logos() -> list[dict]:
    out, seen = [], set()
    for folder, uploaded in ((UPLOAD_DIR / "logos", True), (SHIPPED_LOGOS, False)):
        if not folder.is_dir():
            continue
        for p in sorted(folder.iterdir()):
            if p.suffix.lower() in LOGO_TYPES and p.name not in seen:
                seen.add(p.name)
                label = _LOGO_LABELS.get(p.name, p.stem.replace("_", " ").replace("-", " "))
                out.append({"file": p.name, "label": label, "uploaded": uploaded,
                            "url": f"/api/brand/logos/{p.name}"})
    return out


def logo_path(name: str) -> Path | None:
    for folder in (UPLOAD_DIR / "logos", SHIPPED_LOGOS):
        p = folder / name
        if p.is_file():
            return p
    return None


# --- uploads ----------------------------------------------------------------------

def _safe_name(filename: str, allowed: tuple[str, ...]) -> str:
    p = Path(filename or "")
    suffix = p.suffix.lower()
    if suffix not in allowed:
        raise ValueError(f"Upload a {' or '.join(allowed)} file.")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", p.stem).strip("-") or "upload"
    return f"{stem[:60]}{suffix}"


def add_font(filename: str, data_file) -> dict:
    name = _safe_name(filename, FONT_TYPES)
    folder = UPLOAD_DIR / "fonts"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / name
    with dest.open("wb") as out:
        shutil.copyfileobj(data_file, out)
    info = _font_info(dest)
    if not info:
        dest.unlink(missing_ok=True)
        raise ValueError("That file isn't a font we can read.")
    return info


def add_logo(filename: str, data_file) -> dict:
    from PIL import Image, UnidentifiedImageError
    name = _safe_name(filename, LOGO_TYPES)
    folder = UPLOAD_DIR / "logos"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / name
    with dest.open("wb") as out:
        shutil.copyfileobj(data_file, out)
    try:
        with Image.open(dest) as im:
            has_alpha = im.mode in ("RGBA", "LA") or "transparency" in im.info
    except (UnidentifiedImageError, OSError):
        dest.unlink(missing_ok=True)
        raise ValueError("That file isn't a PNG we can read.")
    if not has_alpha:
        dest.unlink(missing_ok=True)
        raise ValueError("Use a PNG with a transparent background, so only the logo shows.")
    return next(lg for lg in logos() if lg["file"] == name)


# --- turning the kit into subtitle styles --------------------------------------------

def ass_color(hex_color: str, opacity: int = 100) -> str:
    """#RRGGBB (and opacity in percent) as an ASS colour, &HAABBGGRR."""
    r, g, b = hex_color[1:3], hex_color[3:5], hex_color[5:7]
    alpha = round(255 * (1 - opacity / 100))
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def inline_color(hex_color: str) -> str:
    """#RRGGBB as an inline ASS colour override value, &HBBGGRR&."""
    return f"&H{hex_color[5:7]}{hex_color[3:5]}{hex_color[1:3]}&".upper()


# --- live preview -------------------------------------------------------------------

def _sample():
    """A recent clip to preview the kit on: (source video, time, words, hook, emphasis),
    or None when no clip has been made yet."""
    from .cut import word_span
    from .util import read_json
    with db._lock:
        row = db.conn().execute("""
            SELECT c.*, v.folder FROM clips c JOIN videos v ON v.id = c.video_id
            WHERE v.folder IS NOT NULL ORDER BY c.status = 'approved' DESC, v.id DESC, c.n LIMIT 1""").fetchone()
    if not row:
        return None
    folder = config.MEDIA_DIR / row["folder"]
    meta, tpath = folder / "video.json", folder / "transcript.json"
    if not meta.exists() or not tpath.exists():
        return None
    src = Path(read_json(meta)["path"])
    if not src.is_absolute():
        src = config.ROOT / src
    words = read_json(tpath)["words"]
    span = word_span(words, row["start"], row["start"] + 12)
    if not src.exists() or span is None:
        return None
    import json as _json
    return (src, row["start"], words[span[0]: span[1] + 1], row["hook_title"],
            _json.loads(row["emphasis_words"] or "[]"), row["id"])


def _sample_frame(src: Path, t: float, key: str) -> Path:
    """One frame of the clip, cropped to 9:16 around the speaker's face; cached."""
    out = UPLOAD_DIR / "_preview" / f"frame-{key}.png"
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    from .thumbnails import _grab
    img = _grab(str(src), t)
    cx = img.width / 2
    try:
        import cv2
        import numpy as np
        g = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2GRAY)
        det = cv2.CascadeClassifier(str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_alt2.xml"))
        faces = det.detectMultiScale(g, 1.1, 5, minSize=(40, 40))
        if len(faces):
            x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
            cx = x + w / 2
    except Exception:
        pass
    cw = int(img.height * config.VERTICAL_W / config.VERTICAL_H)
    left = int(min(max(0, cx - cw / 2), img.width - cw))
    img.crop((left, 0, left + cw, img.height)).resize((config.VERTICAL_W, config.VERTICAL_H)).save(out)
    return out


def preview(kit: dict) -> bytes:
    """A still of a clip with this kit applied, as PNG bytes. Uses the real caption and
    logo code, so it matches what a render will look like."""
    import subprocess
    import tempfile
    from PIL import Image
    from .render import brand_filters, write_ass
    sample = _sample()
    tmp = Path(tempfile.mkdtemp(prefix="brand-", dir=UPLOAD_DIR if UPLOAD_DIR.exists() else None))
    try:
        if sample:
            src, start, words, hook, emphasis, cid = sample
            frame = _sample_frame(src, start + 1.2, str(cid))
        else:
            frame = tmp / "blank.png"
            Image.new("RGB", (config.VERTICAL_W, config.VERTICAL_H), (40, 60, 70)).save(frame)
            words = [{"w": w, "s": 0.2 + i * 0.4, "e": 0.5 + i * 0.4}
                     for i, w in enumerate("Advent begins in the dark".split())]
            hook, emphasis = "Your hook title goes here", ["dark", "hook"]
        # Show the first line with its second word being spoken, and the hook title.
        target = (words[1]["s"] if len(words) > 1 else words[0]["s"]) + 0.02
        write_ass(tmp / "p.ass", words, target - 0.6, target + 30, hook, emphasis, kit)
        extra, graph = brand_filters(kit, "null", "p.ass", render_font_dir())
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", "1", "-i", str(frame.resolve()),
                        *extra, "-filter_complex", graph, "-map", "[v]", "-ss", "0.6",
                        "-frames:v", "1", "-update", "1", "out.png"],
                       cwd=tmp, check=True, capture_output=True)
        im = Image.open(tmp / "out.png")
        im = im.resize((im.width // 2, im.height // 2), Image.LANCZOS)
        import io
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
