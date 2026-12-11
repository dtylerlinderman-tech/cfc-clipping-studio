"""Thumbnail covers: a YouTube thumbnail for the full sermon and a cover for each clip.

The look follows the sermon thumbnails big church channels use (Lakepointe was the
reference), in CFC's brand:
- the speaker cut out from the stage, mid-gesture, waist up, on a designed background
  (navy with diagonal bands, or a light version) inside a thin frame;
- a short title stacked to fill the column, with the key words biggest, and a small
  label under it (the scripture, or the speaker's name);
- the CFC cross as a small corner mark.

Sizes: full sermon 1280x720 (YouTube); clips 1080x1920 for Reels/TikTok covers, with
the text inside the 4:5 middle the Instagram profile grid shows.

The speaker is cut out with `rembg` (model u2net_human_seg, downloaded on first use,
about 170 MB). Fonts are CFC's own: Quincy CF Bold for titles (sentence case, as on
the website) and Circular Std Medium for labels, read from clipping-studio/fonts/
(copied from the church's SnapPages site; licensed to CFC, so not kept in git).
Georgia Bold and Arial Bold stand in if those files are missing.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import numpy as np

from . import config

NAVY = (1, 52, 64)
NAVY_2 = (11, 74, 89)
NAVY_3 = (6, 63, 77)
MID = (122, 147, 151)
LIGHT = (174, 210, 211)
RED = (183, 55, 47)
PAPER = (238, 243, 242)
PAPER_2 = (222, 233, 233)
BRAND_DIR = config.ROOT / "brand"  # official CFC logo files (full logo and cross, colour and white)

THEMES = {
    "dark": {"bg": NAVY, "bands": [NAVY_3, NAVY_2], "big": (255, 255, 255), "small": LIGHT,
             "frame": LIGHT + (90,), "label_bg": (255, 255, 255), "label_fg": NAVY, "mark": (255, 255, 255),
             "cross": "CFC-Cross_OneColor-White.png"},
    "light": {"bg": PAPER, "bands": [PAPER_2, (210, 226, 226)], "big": NAVY, "small": RED,
              "frame": NAVY + (60,), "label_bg": NAVY, "label_fg": (255, 255, 255), "mark": NAVY,
             "cross": "CFC-Cross_FullColor-Dark.png"},
}

FONT_DIR = config.ROOT / "fonts"
_FONTS = {
    # CFC's own fonts (as on christfellowshipga.org), with stand-ins if the files are missing.
    "display": [(str(FONT_DIR / "QuincyCF-Bold.woff"), None), ("georgiab.ttf", None),
                ("/System/Library/Fonts/Supplemental/Georgia Bold.ttf", None)],
    "label": [(str(FONT_DIR / "CircularStd-Medium.otf"), None), ("arialbd.ttf", None),
              ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", None)],
}


def _font(kind: str, size: int):
    from PIL import ImageFont
    for name, variation in _FONTS[kind]:
        try:
            f = ImageFont.truetype(name, size)
        except OSError:
            continue
        if variation:
            try:
                f.set_variation_by_name(variation)
            except (OSError, ValueError):
                pass
        return f
    return ImageFont.load_default(size)


# --- finding the frame ------------------------------------------------------------

def _grab(video: str, t: float):
    from PIL import Image
    out = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1",
                          "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, check=True).stdout
    return Image.open(io.BytesIO(out)).convert("RGB")


def best_frame(video: str, start: float, end: float, step: float = 2.0):
    """The frame between start and end with the biggest, sharpest face.

    Returns (time, PIL image, face box (x, y, w, h) in full-size pixels) or None.
    """
    import cv2
    det = cv2.CascadeClassifier(str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_alt2.xml"))
    w, h = 960, 540
    dur = max(step, end - start)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.2f}", "-i", video, "-t", f"{dur:.2f}",
                          "-vf", f"fps=1/{step},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    n = len(raw) // (w * h)
    frames = np.frombuffer(raw[: n * w * h], dtype=np.uint8).reshape(n, h, w)
    best = None
    for k, g in enumerate(frames):
        faces = det.detectMultiScale(g, 1.1, 6, minSize=(36, 36))
        if len(faces) == 0:
            continue
        x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])
        sharp = cv2.Laplacian(g[y:y + fh, x:x + fw], cv2.CV_64F).var()
        score = fw * fh * min(sharp, 300)
        if best is None or score > best[0]:
            best = (score, start + k * step, (x, y, fw, fh))
    if best is None:
        return None
    _, t, (x, y, fw, fh) = best
    img = _grab(video, t)
    s = img.width / w
    return t, img, (int(x * s), int(y * s), int(fw * s), int(fh * s))


# --- cutting the speaker out ----------------------------------------------------------

_session = None


def cutout(img, face):
    """The speaker from the waist up, background removed (RGBA, cropped tight)."""
    global _session
    from PIL import Image, ImageFilter
    from rembg import new_session, remove
    import cv2
    if _session is None:
        _session = new_session("u2net_human_seg")
    fx, fy, fw, fh = face
    cx, cy = fx + fw / 2, fy + fh / 2
    # Head to waist: a little above the hair down to about 3 face-heights below the face.
    box = (int(max(0, cx - fh * 7.0)), int(max(0, fy - fh * 1.1)),
           int(min(img.width, cx + fh * 7.0)), int(min(img.height, cy + fh * 2.7)))
    part = img.crop(box)
    cut = remove(part, session=_session, post_process_mask=True)
    alpha = np.array(cut.getchannel("A"))
    # Keep only the person (the biggest piece), dropping stands, guitars and specks.
    n, labels, stats, _ = cv2.connectedComponentsWithStats((alpha > 128).astype(np.uint8), 8)
    if n > 1:
        keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        alpha = np.where(labels == keep, alpha, 0).astype(np.uint8)
    # Fill holes inside the person (gaps the model left in a sleeve or a hand).
    solid = (alpha > 128).astype(np.uint8)
    flood = solid.copy()
    h_, w_ = flood.shape
    mask = np.zeros((h_ + 2, w_ + 2), np.uint8)
    for sx, sy in ((0, 0), (w_ - 1, 0)):
        if flood[sy, sx] == 0:
            cv2.floodFill(flood, mask, (sx, sy), 2)
    holes = flood == 0
    alpha = np.where(holes, 255, alpha).astype(np.uint8)
    # Pull the edge in a touch and take the stage colour out of the fringe (hair, shoulders).
    alpha = cv2.erode(alpha, np.ones((3, 3), np.uint8), iterations=3)
    alpha = cv2.GaussianBlur(alpha, (3, 3), 0)
    edge = (cv2.dilate((alpha > 0).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=1)
            - cv2.erode((alpha > 250).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=4)) > 0
    rgb = np.array(part.convert("RGB")).astype(np.float32)  # original colours, holes included
    grey = rgb.mean(axis=2, keepdims=True)
    # Purple stage light (red and blue both above green) left in the fringe: pull it toward
    # grey. The blue shirt has red below green, so it is left alone.
    cast = np.clip((np.minimum(rgb[..., 0:1], rgb[..., 2:3]) - rgb[..., 1:2]) / 40.0, 0, 1)
    rgb = np.where(edge[..., None], rgb + (grey - rgb) * cast * 0.8, rgb)
    cut = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).convert("RGBA")
    cut.putalpha(Image.fromarray(alpha))
    ys, xs = np.nonzero(alpha > 20)
    cut = cut.crop((xs.min(), ys.min(), xs.max() + 1, alpha.shape[0]))
    return cut, (cx - box[0] - xs.min()) / cut.width  # image, face centre as a fraction of width


def _place_person(canvas, person, height: int, center_x: int, bottom: int, face_frac: float) -> None:
    from PIL import Image, ImageFilter
    scale = height / person.height
    p = person.resize((int(person.width * scale), height), Image.LANCZOS)
    p = p.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))  # upscaled from video
    x = int(center_x - p.width * face_frac)
    y = bottom - p.height
    pad = 60  # room for the blur, so the shadow has no hard edges
    a = Image.new("L", (p.width + 2 * pad, p.height + 2 * pad), 0)
    a.paste(p.getchannel("A").point(lambda v: int(v * 0.5)), (pad, pad))
    shadow = Image.new("RGBA", a.size, (0, 0, 0, 255))
    shadow.putalpha(a.filter(ImageFilter.GaussianBlur(18)))
    canvas.alpha_composite(shadow, (max(0, x + 10 - pad), max(0, y + 6 - pad)),
                           (max(0, pad - x - 10), max(0, pad - y - 6)))
    canvas.alpha_composite(p, (x, y))


# --- background, frame and mark -------------------------------------------------------

def _background(size, theme: dict):
    from PIL import Image, ImageDraw
    W, H = size
    bg = Image.new("RGBA", size, theme["bg"] + (255,))
    d = ImageDraw.Draw(bg)
    # Two diagonal bands, like light falling across the stage.
    u = max(W, H)
    d.polygon([(W * 0.30, H), (W * 0.30 + u * 0.22, H), (W * 0.30 + u * 0.22 + H * 0.9, 0), (W * 0.30 + H * 0.9, 0)],
              fill=theme["bands"][0] + (255,))
    d.polygon([(W * 0.62, H), (W * 0.62 + u * 0.08, H), (W * 0.62 + u * 0.08 + H * 0.9, 0), (W * 0.62 + H * 0.9, 0)],
              fill=theme["bands"][1] + (255,))
    # A little grain so the flat colour doesn't look like a slide.
    rng = np.random.default_rng(7)
    grain = rng.normal(0, 6, (H, W)).astype(np.int16)
    arr = np.array(bg).astype(np.int16)
    arr[..., :3] = np.clip(arr[..., :3] + grain[..., None], 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def _series_background(path: Path, size, wash: list[tuple[float, int]], axis: str):
    """The sermon series artwork, filling the frame, with a navy wash where the title goes."""
    from PIL import Image, ImageOps
    W, H = size
    art = ImageOps.fit(Image.open(path).convert("RGB"), size, Image.LANCZOS).convert("RGBA")
    length = W if axis == "x" else H
    xs, alphas = zip(*wash)
    a = np.interp(np.linspace(0, 1, length), xs, alphas).astype(np.uint8)
    alpha = np.tile(a, (H, 1)) if axis == "x" else np.tile(a[:, None], (1, W))
    layer = Image.new("RGBA", size, NAVY + (0,))
    layer.putalpha(Image.fromarray(alpha))
    return Image.alpha_composite(art, layer)


def _frame(canvas, theme: dict, inset: int, width: int) -> None:
    from PIL import Image, ImageDraw
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rectangle((inset, inset, canvas.width - inset, canvas.height - inset),
                                    outline=theme["frame"], width=width)
    canvas.alpha_composite(layer)


def _cross(height: int, theme: dict) -> "Image.Image":
    """The official CFC cross mark (white on dark backgrounds, full colour on light)."""
    from PIL import Image
    path = BRAND_DIR / theme["cross"]
    if path.exists():
        im = Image.open(path).convert("RGBA")
        return im.resize((int(im.width * height / im.height), height), Image.LANCZOS)
    return _drawn_cross(height, theme["mark"])


def _drawn_cross(height: int, color) -> "Image.Image":
    """Stand-in if the logo files are missing: a cross with an offset echo, like the logo."""
    from PIL import Image, ImageDraw
    w = int(height * 0.62)
    bar = max(3, int(height * 0.075))
    off = max(2, int(height * 0.09))
    img = Image.new("RGBA", (w + off, height + off), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def cross(x, y, fill):
        cx = x + w // 2
        d.rectangle((cx - bar // 2, y, cx + bar // 2, y + height - 1), fill=fill)
        arm_y = y + int(height * 0.28)
        d.rectangle((x, arm_y - bar // 2, x + w - 1, arm_y + bar // 2), fill=fill)

    cross(off, 0, tuple(MID) + (255,))
    cross(0, off, tuple(color) + (255,))
    return img


# --- title -------------------------------------------------------------------------

def _fill_width(draw, text: str, width: int, max_h: int):
    """Font size at which `text` is exactly `width` wide (capped so it is at most max_h tall)."""
    lo, hi = 10, 1000
    while lo < hi:
        mid = (lo + hi + 1) // 2
        f = _font("display", mid)
        x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=f)
        if x1 - x0 <= width and y1 - y0 <= max_h:
            lo = mid
        else:
            hi = mid - 1
    return _font("display", lo)


def _title(canvas, lines: list[tuple[str, str]], box: tuple[int, int, int, int], theme: dict,
           align: str = "left") -> int:
    """Stack the title lines to fill the box width. Returns the y just below the title.

    lines: [(text, "s" | "l")]; "l" lines are the big key words, "s" lines the smaller lead-in.
    """
    from PIL import ImageDraw
    d = ImageDraw.Draw(canvas)
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    for shrink in np.linspace(1.0, 0.5, 11):
        caps = {"s": height * 0.16 * shrink, "l": height * 0.40 * shrink}
        fonts = []
        for text, kind in lines:
            w = width if kind == "l" else int(width * 0.92)
            fonts.append(_fill_width(d, text, int(w * shrink if kind == "l" else w * min(1, shrink + 0.1)),
                                     int(caps[kind])))
        boxes = [d.textbbox((0, 0), t, font=f) for (t, _), f in zip(lines, fonts)]
        gap = max(6, int(height * 0.025))
        total = sum(b[3] - b[1] for b in boxes) + gap * (len(lines) - 1)
        if total <= height:
            break
    y = y0 + (height - total) // 2
    for (text, kind), f, b in zip(lines, fonts, boxes):
        tw = b[2] - b[0]
        x = x0 if align == "left" else x0 + (width - tw) // 2
        d.text((x - b[0], y - b[1]), text, font=f, fill=theme["big"] if kind == "l" else theme["small"])
        y += (b[3] - b[1]) + gap
    return y - gap


def _label(canvas, text: str, x: int, y: int, size: int, theme: dict, align_center: int | None = None) -> None:
    from PIL import ImageDraw
    d = ImageDraw.Draw(canvas)
    f = _font("label", size)
    b = d.textbbox((0, 0), text, font=f)
    pad_x, pad_y = int(size * 0.6), int(size * 0.32)
    w, h = b[2] - b[0] + 2 * pad_x, b[3] - b[1] + 2 * pad_y
    if align_center is not None:
        x = align_center - w // 2
    d.rectangle((x, y, x + w, y + h), fill=theme["label_bg"])
    d.text((x + pad_x - b[0], y + pad_y - b[1]), text, font=f, fill=theme["label_fg"])


def _frame_and_person(video: str, start: float, end: float, at: float | None, step: float):
    if at is not None:
        # The paused frame itself; if the face isn't clear there, the clearest within a second.
        found = best_frame(video, at, at + 0.5, step=0.5) or best_frame(video, max(0, at - 1.0), at + 1.0, step=0.25)
    else:
        found = best_frame(video, start, end, step=step)
    if not found:
        raise RuntimeError("No clear view of the speaker's face was found.")
    _, img, face = found
    return cutout(img, face)


# --- the two layouts ---------------------------------------------------------------

def sermon_thumbnail(video: str, title_lines: list[tuple[str, str]], label: str, out: Path,
                     start: float = 0, end: float = 0, at: float | None = None, theme: str = "dark",
                     series_art: Path | None = None) -> Path:
    """1280x720 YouTube thumbnail: title stacked on the left, speaker on the right.

    With `series_art` (the sermon series cover image) that artwork is the background,
    darkened behind the title so it stays readable.
    """
    W, H = 1280, 720
    if series_art:
        t = THEMES["dark"]
        canvas = _series_background(series_art, (W, H), [(0, 225), (0.45, 170), (0.7, 60), (1, 40)], "x")
    else:
        t = THEMES[theme]
        canvas = _background((W, H), t)
    person, face_frac = _frame_and_person(video, start, end, at, step=10)
    _place_person(canvas, person, int(H * 0.90), int(W * 0.73), H, face_frac)
    bottom = _title(canvas, title_lines, (78, 120, 640, 560), t)
    _label(canvas, label.upper(), 78, bottom + 26, 28, t)
    _frame(canvas, t, 16, 3)
    mark = _cross(84, t)
    if mark:
        canvas.alpha_composite(mark, (W - mark.width - 40, 36))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, quality=93)
    return out


def clip_cover(video: str, start: float, end: float, title_lines: list[tuple[str, str]], label: str,
               out: Path, at: float | None = None, theme: str = "dark", series_art: Path | None = None) -> Path:
    """1080x1920 cover: title in the upper middle, speaker below it to the bottom edge."""
    W, H = 1080, 1920
    if series_art:
        t = THEMES["dark"]
        canvas = _series_background(series_art, (W, H), [(0, 120), (0.15, 200), (0.45, 200), (0.7, 90), (1, 60)], "y")
    else:
        t = THEMES[theme]
        canvas = _background((W, H), t)
    person, face_frac = _frame_and_person(video, start, end, at, step=1.5)
    _place_person(canvas, person, int(H * 0.56), W // 2, H, face_frac)
    bottom = _title(canvas, title_lines, (100, 330, W - 100, 800), t, align="center")
    _label(canvas, label.upper(), 0, bottom + 30, 34, t, align_center=W // 2)
    _frame(canvas, t, 22, 4)
    mark = _cross(110, t)
    if mark:
        canvas.alpha_composite(mark, ((W - mark.width) // 2, 170))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, quality=93)
    return out


# --- title text ----------------------------------------------------------------------

def split_title(text: str) -> list[str]:
    """A first guess at how to stack a title: a smaller lead-in line, then the last
    words large, a few at a time ("Advent begins in" / "the dark")."""
    words = text.split()
    if not words:
        return []
    if len(words) <= 2:
        return [" ".join(words)]
    big = max(1, round(len(words) * 0.4))
    lead, rest = words[:-big], words[-big:]
    lines, cur = [], ""
    for w in rest:
        if cur and len(cur) + 1 + len(w) > 10:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines.append(cur)
    return [" ".join(lead)] + lines


def title_lines(lines: list[str]) -> list[tuple[str, str]]:
    """Lines as typed on the Review screen: with two or more lines the first is the
    smaller lead-in and the rest are large."""
    lines = [x.strip() for x in lines if x.strip()]
    if len(lines) <= 1:
        return [(x, "l") for x in lines]
    return [(lines[0], "s")] + [(x, "l") for x in lines[1:]]
