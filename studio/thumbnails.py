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
CREAM = (246, 241, 230)  # the off-white of CFC's event slides
RUST = (196, 86, 62)     # the rule under titles on CFC's event slides
GOLD = (214, 182, 104)
BRAND_DIR = config.ROOT / "brand"  # official CFC logo files (full logo and cross, colour and white)

THEMES = {
    "dark": {"bg": NAVY, "bands": [NAVY_3, NAVY_2], "big": (255, 255, 255), "small": LIGHT,
             "frame": LIGHT + (90,), "label_bg": (255, 255, 255), "label_fg": NAVY, "mark": (255, 255, 255),
             "cross": "CFC-Cross_OneColor-White.png"},
    "light": {"bg": PAPER, "bands": [PAPER_2, (210, 226, 226)], "big": NAVY, "small": RED,
              "frame": NAVY + (60,), "label_bg": NAVY, "label_fg": (255, 255, 255), "mark": NAVY,
             "cross": "CFC-Cross_FullColor-Dark.png"},
    "red": {"bg": RED, "bands": [(166, 46, 39), (199, 70, 61)], "big": (255, 255, 255), "small": (255, 214, 205),
            "frame": (255, 255, 255, 80), "label_bg": NAVY, "label_fg": (255, 255, 255), "mark": (255, 255, 255),
            "cross": "CFC-Cross_OneColor-White.png"},
    "mono": {"bg": (17, 17, 17), "bands": [(26, 26, 26), (34, 34, 34)], "big": (255, 255, 255), "small": (232, 176, 75),
             "frame": (255, 255, 255, 50), "label_bg": (232, 176, 75), "label_fg": (17, 17, 17), "mark": (255, 255, 255),
             "cross": "CFC-Cross_OneColor-White.png", "gray": True},
    "sand": {"bg": (242, 234, 223), "bands": [(233, 222, 207), (225, 211, 194)], "big": (30, 27, 24),
             "small": (192, 86, 47), "frame": (30, 27, 24, 60), "label_bg": (192, 86, 47), "label_fg": (255, 255, 255),
             "mark": (30, 27, 24), "cross": "CFC-Cross_FullColor-Dark.png"},
    "photo": {"layout": "photo", "big": (255, 255, 255), "small": LIGHT, "frame": (255, 255, 255, 70),
              "label_bg": RED, "label_fg": (255, 255, 255), "mark": (255, 255, 255),
              "cross": "CFC-Cross_OneColor-White.png", "wash": (4, 22, 28)},
    "split": {"layout": "split", "bg": LIGHT, "big": NAVY, "small": RED, "frame": NAVY + (60,),
              "label_bg": NAVY, "label_fg": (255, 255, 255), "mark": (255, 255, 255),
              "cross": "CFC-Cross_OneColor-White.png"},
    "cinema": {"layout": "cinema", "big": (255, 255, 255), "small": (255, 225, 160), "frame": (255, 255, 255, 0),
               "label_bg": (255, 255, 255), "label_fg": (17, 17, 17), "mark": (255, 255, 255),
               "cross": "CFC-Cross_OneColor-White.png", "wash": (0, 0, 0)},
    # From CFC's own event artwork: thin inset frame, cream serif title, a short red rule,
    # then the passage in the sans underneath (no box).
    "cinema_cfc": {"layout": "cinema", "rule": True, "big": CREAM, "small": CREAM, "frame": LIGHT + (150,),
                   "label_fg": CREAM, "rule_color": RUST, "mark": CREAM,
                   "cross": "CFC-Cross_OneColor-White.png", "wash": (2, 22, 28)},
    "tinted": {"layout": "tinted", "rule": True, "big": CREAM, "small": LIGHT, "frame": LIGHT + (120,),
               "label_fg": CREAM, "rule_color": RUST, "mark": CREAM, "cross": "CFC-Cross_OneColor-White.png",
               "wash": NAVY},
    "words": {"layout": "words", "rule": True, "bg": (2, 52, 63), "big": CREAM, "small": LIGHT,
              "frame": (200, 215, 215, 140), "label_fg": CREAM, "rule_color": RUST, "mark": CREAM,
              "cross": "CFC-Cross_OneColor-White.png"},
    # Rows of empty chairs in a dark room (brand/stage-seats.jpg): no speaker, just the
    # sermon title and the passage, in white over the dark wall above the chairs.
    "seats": {"layout": "seats", "rule": True, "big": (255, 255, 255), "small": (225, 225, 225),
              "frame": (255, 255, 255, 0), "label_fg": (235, 235, 235), "rule_color": (255, 255, 255),
              "mark": (255, 255, 255), "cross": "CFC-Cross_OneColor-White.png"},
    "gold": {"bg": (8, 88, 84), "bands": [(6, 80, 77), (12, 97, 92)], "big": GOLD, "small": CREAM, "rule": True,
             "frame": GOLD + (230,), "double_frame": True, "label_fg": CREAM, "rule_color": GOLD,
             "mark": CREAM, "cross": "CFC-Cross_OneColor-White.png"},
}

# Shown in the thumbnail editor's design list, in this order.
THUMB_DESIGNS = [("seats", "Empty seats, title and passage only"), ("cinema", "Cinematic, title along the bottom"), ("dark", "Navy, speaker cut out"), ("light", "Light, speaker cut out"),
                 ("red", "Red, speaker cut out"), ("photo", "Stage photo, title on the left"),
                 ("split", "Light blue panel and photo"),
                 ("mono", "Black and gold, black-and-white speaker"), ("sand", "Warm sand, speaker cut out"),
                 ("cinema_cfc", "Cinematic, CFC slide style"), ("tinted", "Navy-tinted stage, speaker in colour"),
                 ("words", "Navy, words only (like the event slides)"), ("gold", "Teal and gold, speaker cut out")]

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


_cascades = {}


def _cascade(name: str):
    import cv2
    if name not in _cascades:
        _cascades[name] = cv2.CascadeClassifier(str(Path(cv2.data.haarcascades) / name))
    return _cascades[name]


def _size(video: str) -> tuple[int, int]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height", "-of", "csv=p=0", video], capture_output=True, text=True).stdout
    w, h = (int(x) for x in out.strip().split(",")[:2])
    return w, h


def _frames(video: str, start: float, end: float, step: float):
    """Full-size RGB frames between start and end, one at a time, with their times.

    Long stretches (a whole sermon) read only the keyframes, which is about 3 times
    faster; short ones (a clip, or around a paused frame) take one every `step` seconds.
    The frames rated are the frames used, so the thumbnail never drifts to another moment.
    """
    import queue as _queue
    import re
    import threading
    W, H = _size(video)
    long = end - start > 120
    cmd = ["ffmpeg", "-v", "info", "-nostats"]
    if long:
        cmd += ["-skip_frame", "nokey"]
    cmd += ["-ss", f"{start:.2f}", "-i", video, "-t", f"{max(step, end - start):.2f}",
            "-vf", ("showinfo" if long else f"fps=1/{step},showinfo"), "-fps_mode", "passthrough",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    times: "_queue.Queue[float]" = _queue.Queue()

    def read_times():
        for line in proc.stderr:
            m = re.search(rb"pts_time:\s*([-\d.]+)", line)
            if m:
                times.put(float(m.group(1)))
    threading.Thread(target=read_times, daemon=True).start()
    size = W * H * 3
    try:
        k = 0
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            try:
                t = start + times.get(timeout=5)
            except _queue.Empty:
                t = start + k * step
            yield t, np.frombuffer(buf, dtype=np.uint8).reshape(H, W, 3)
            k += 1
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()


def _rate(g, face, eyes_roi=None) -> float:
    """How good a thumbnail this frame makes, judged on the face: big, sharp, both eyes
    open toward the camera (not reading notes), and with room around the head."""
    import cv2
    H, W = g.shape
    x, y, fw, fh = face
    roi = g[y:y + fh, x:x + fw]
    sharp = min(cv2.Laplacian(roi, cv2.CV_64F).var(), 300) / 300
    if eyes_roi is None:
        eyes_roi = roi
    eh, ew = eyes_roi.shape
    # Open eyes toward the camera, in the upper half of the face (eyes looking down at
    # notes mostly aren't found).
    eyes = _cascade("haarcascade_eye.xml").detectMultiScale(
        eyes_roi[int(eh * 0.15): int(eh * 0.55)], 1.08, 5, minSize=(max(8, ew // 8),) * 2, maxSize=(ew // 3,) * 2)
    look = (0.3, 0.7, 1.0)[min(len(eyes), 2)]
    room = 1.0
    if x < fw * 1.2 or x + fw > W - fw * 1.2:  # too near the side: arms get cut off
        room *= 0.6
    if y < fh * 0.4:                            # head touching the top
        room *= 0.6
    return (fw * fh) * (0.25 + 0.75 * sharp) * look * room


def candidate_frames(video: str, start: float, end: float, step: float, keep: int = 3):
    """The `keep` best frames between start and end, at least a few seconds apart.

    Returns [(score, time, PIL image, face box (x, y, w, h) at full size)], best first.
    """
    import cv2
    from PIL import Image
    det = _cascade("haarcascade_frontalface_alt2.xml")
    w, h = 960, 540
    found = []  # (score, time, frame, face at 960x540), only the best few kept in memory
    gap = max(3.0, step * 2)
    for t, rgb in _frames(video, start, end, step):
        g = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (w, h), interpolation=cv2.INTER_AREA)
        faces = det.detectMultiScale(g, 1.1, 6, minSize=(36, 36))
        if len(faces) == 0:
            continue
        face = tuple(int(v) for v in max(faces, key=lambda f: f[2] * f[3]))
        s_ = rgb.shape[1] / w
        fx, fy, fw_, fh_ = (int(v * s_) for v in face)
        full = cv2.cvtColor(rgb[fy:fy + fh_, fx:fx + fw_], cv2.COLOR_RGB2GRAY)
        score = _rate(g, face, cv2.equalizeHist(full))
        near = [f for f in found if abs(f[1] - t) < gap]
        if near and all(score <= f[0] for f in near):
            continue
        found = [f for f in found if abs(f[1] - t) >= gap] + [(score, t, rgb, face)]
        found.sort(key=lambda f: -f[0])
        del found[keep:]
    out = []
    for score, t, rgb, face in found:
        s = rgb.shape[1] / w
        out.append((score, t, Image.fromarray(rgb), tuple(int(v * s) for v in face)))
    return out


def best_frame(video: str, start: float, end: float, step: float = 2.0):
    """The frame between start and end that makes the best thumbnail.

    Returns (time, PIL image, face box (x, y, w, h) in full-size pixels) or None.
    """
    found = candidate_frames(video, start, end, step, keep=1)
    if not found:
        return None
    _, t, img, face = found[0]
    return t, img, face


# --- cutting the speaker out ----------------------------------------------------------

_session = None


def cutout(img, face, with_junk: bool = False):
    """The speaker from the waist up, background removed (RGBA, cropped tight)."""
    global _session
    from PIL import Image, ImageFilter
    from rembg import new_session, remove
    import cv2
    if _session is None:
        _session = new_session("u2net_human_seg")
    fx, fy, fw, fh = face
    cx, cy = fx + fw / 2, fy + fh / 2
    # Head to waist: a little above the hair down to about 3 face-heights below the face,
    # and out to where gesturing hands reach.
    box = (int(max(0, cx - fh * 4.5)), int(max(0, fy - fh * 1.1)),
           int(min(img.width, cx + fh * 4.5)), int(min(img.height, cy + fh * 2.7)))
    part = img.crop(box)
    cut = remove(part, session=_session, post_process_mask=True)
    alpha = np.array(cut.getchannel("A"))
    alpha, junk = _only_the_speaker(alpha, (cx - box[0], cy - box[1]), fh)
    alpha = np.where(_holes(alpha, part, fh), 255, alpha).astype(np.uint8)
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
    face_frac = (cx - box[0] - xs.min()) / cut.width  # face centre as a fraction of width
    return (cut, face_frac, junk) if with_junk else (cut, face_frac)


def _holes(alpha, part, fh: float):
    """Gaps the model left inside the person (a sleeve, a hand), to be filled in.

    Not the stage showing between an arm and the body: a gap that reaches any edge of the
    crop (the bottom one too, where the arm and the body run off it) is background, and so
    is an enclosed gap that is the stage's colour rather than the speaker's.
    """
    import cv2
    gap = (alpha <= 128).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(gap, 4)
    if n <= 1:
        return np.zeros(alpha.shape, bool)
    border = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    rgb = np.array(part.convert("RGB")).astype(np.float32)
    outside = np.isin(labels, border) & (gap > 0)
    stage = np.median(rgb[outside], axis=0) if outside.any() else None
    holes = np.zeros(alpha.shape, bool)
    for i in range(1, n):
        if i in border:
            continue
        here = labels == i
        if stage is not None and stats[i, cv2.CC_STAT_AREA] > 0.004 * fh * fh:
            # A bigger gap stays out when it looks like the stage behind the speaker.
            if np.abs(rgb[here].mean(axis=0) - stage).max() < 40:
                continue
        holes |= here
    return holes


def _only_the_speaker(alpha, face_c, fh: float):
    """Keep the speaker and drop things the model took for part of them: a guitar on a
    stand, a music stand, someone behind. Thin joins (a guitar neck touching a sleeve) are
    cut, the piece with the face is kept, and its own edges are put back.

    Returns (alpha, junk): junk is the share of the model's cut-out that was dropped.
    """
    import cv2
    solid = (alpha > 128).astype(np.uint8)
    total = int(solid.sum()) or 1
    k = max(3, int(fh * 0.22)) | 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    core = cv2.morphologyEx(solid, cv2.MORPH_OPEN, kernel)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(core, 8)
    if n <= 1:
        return alpha, 0.0
    fx = int(min(max(face_c[0], 0), alpha.shape[1] - 1))
    fy = int(min(max(face_c[1], 0), alpha.shape[0] - 1))
    keep = labels[fy, fx] or 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    body = (labels == keep).astype(np.uint8)
    # Put back the edges the opening shaved off (fingers, hair), but only next to the body.
    body = cv2.dilate(body, kernel, iterations=1) & solid
    n, labels, stats, _ = cv2.connectedComponentsWithStats(body, 8)
    if n > 1:
        body = (labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))).astype(np.uint8)
    junk = 1 - float(body.sum()) / total
    return np.where(body > 0, alpha, 0).astype(np.uint8), junk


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
    """The sermon series artwork, filling the frame, blurred and washed navy where the title
    goes, so lettering in the artwork doesn't fight the title."""
    from PIL import Image, ImageFilter, ImageOps
    W, H = size
    art = ImageOps.fit(Image.open(path).convert("RGB"), size, Image.LANCZOS)
    length = W if axis == "x" else H
    xs, alphas = zip(*wash)
    a = np.interp(np.linspace(0, 1, length), xs, alphas)
    ramp = np.tile(a, (H, 1)) if axis == "x" else np.tile(a[:, None], (1, W))
    # Blur follows the wash: full blur under the title, none at the far side.
    soft = art.filter(ImageFilter.GaussianBlur(max(W, H) / 45))
    k = np.clip((ramp - min(alphas)) / max(1, max(alphas) - min(alphas)), 0, 1)[..., None]
    mixed = np.array(art).astype(np.float32) * (1 - k) + np.array(soft).astype(np.float32) * k
    art = Image.fromarray(mixed.astype(np.uint8)).convert("RGBA")
    layer = Image.new("RGBA", size, NAVY + (0,))
    layer.putalpha(Image.fromarray(ramp.astype(np.uint8)))
    return Image.alpha_composite(art, layer)


SEATS = BRAND_DIR / "stage-seats.jpg"


def _seats_background(size):
    """The empty-chairs photo filling the frame. In a tall frame the chairs sit along the
    bottom and the dark wall above them is carried up to the top."""
    from PIL import Image, ImageFilter, ImageOps
    W, H = size
    if not SEATS.exists():
        return Image.new("RGBA", size, (12, 12, 13, 255))
    art = Image.open(SEATS).convert("RGB")
    if W / H >= art.width / art.height * 0.8:
        return ImageOps.fit(art, size, Image.LANCZOS).convert("RGBA")
    # Tall: the photo across the bottom, wider than the frame so the chairs stay big.
    s = max(W * 1.7 / art.width, 1)
    pic = art.resize((int(art.width * s), int(art.height * s)), Image.LANCZOS)
    pic = pic.crop(((pic.width - W) // 2, 0, (pic.width - W) // 2 + W, pic.height))
    top = H - pic.height
    # The wall: the photo's top rows, stretched up and blurred, so it continues smoothly.
    wall = pic.crop((0, 0, W, max(8, pic.height // 6))).resize((W, H), Image.LANCZOS)
    canvas = Image.new("RGB", size)
    canvas.paste(wall.filter(ImageFilter.GaussianBlur(30)), (0, 0))
    fade = np.clip(np.linspace(-1, 4, pic.height), 0, 1)  # blend the seam over the first fifth
    mask = Image.fromarray((np.tile(fade[:, None], (1, W)) * 255).astype(np.uint8))
    canvas.paste(pic, (0, top), mask)
    return canvas.convert("RGBA")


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


def _rule_label(canvas, text: str, x: int, y: int, size: int, theme: dict, rule_w: int,
                align_center: int | None = None) -> int:
    """CFC slide style: a short rule, then the text in the sans underneath. Returns the bottom."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(canvas)
    if align_center is not None:
        x = align_center - rule_w // 2
    d.rectangle((x, y, x + rule_w, y + max(3, size // 6)), fill=theme["rule_color"])
    f = _font("label", size)
    b = d.textbbox((0, 0), text, font=f)
    tx = x if align_center is None else align_center - (b[2] - b[0]) // 2
    ty = y + max(3, size // 6) + int(size * 0.75)
    d.text((tx - b[0], ty - b[1]), text, font=f, fill=theme["label_fg"])
    return ty + b[3] - b[1]


def _passage(canvas, text: str, x: int, y: int, size: int, theme: dict, align_center: int | None = None,
             rule_w: int = 300) -> None:
    """The small line under the title: a boxed label, or the rule-and-text of the slide styles."""
    if theme.get("rule"):
        _rule_label(canvas, text, x, y, size, theme, rule_w, align_center)
    else:
        _label(canvas, text.upper(), x, y, size, theme, align_center)


def _frame_and_person(video: str, start: float, end: float, at: float | None, step: float):
    if at is not None:
        # The paused frame itself; if the face isn't clear there, the clearest within a second.
        found = best_frame(video, at, at + 0.5, step=0.5) or best_frame(video, max(0, at - 1.0), at + 1.0, step=0.25)
        if not found:
            raise RuntimeError("No clear view of the speaker's face was found.")
        _, img, face = found
        person, frac = cutout(img, face)
        return person, frac, img, face
    # Let the app choose: cut the speaker out of the best few frames and keep the cleanest,
    # so a frame where a guitar or stand is stuck to the speaker loses to one where it isn't.
    best = None
    for score, t, img, face in candidate_frames(video, start, end, step, keep=3):
        person, frac, junk = cutout(img, face, with_junk=True)
        final = score * max(0.1, 1 - 2.5 * junk)
        if best is None or final > best[0]:
            best = (final, person, frac, img, face)
    if best is None:
        raise RuntimeError("No clear view of the speaker's face was found.")
    return best[1:]


# --- the two layouts ---------------------------------------------------------------

def _photo(img, face, size, face_x: float, zoom: float, face_y: float = 0.22):
    """The original video frame, zoomed and cropped to `size` so the speaker's face sits
    at face_x across and face_y down (as far as the frame allows)."""
    from PIL import Image, ImageEnhance
    W, H = size
    s = max(W / img.width, H / img.height) * zoom
    big = img.convert("RGB").resize((int(img.width * s), int(img.height * s)), Image.LANCZOS)
    fx, fy, fw, fh = (v * s for v in face)
    x0 = int(min(max(fx + fw / 2 - face_x * W, 0), big.width - W))
    y0 = int(min(max(fy - face_y * H, 0), big.height - H))
    out = big.crop((x0, y0, x0 + W, y0 + H))
    out = ImageEnhance.Contrast(out).enhance(1.08)
    return ImageEnhance.Color(out).enhance(1.1).convert("RGBA")


def _wash(canvas, color, stops: list[tuple[float, int]], axis: str) -> None:
    """A colour gradient over the canvas so the title reads over the photo."""
    from PIL import Image
    W, H = canvas.size
    xs, alphas = zip(*stops)
    n = W if axis == "x" else H
    a = np.interp(np.linspace(0, 1, n), xs, alphas)
    ramp = np.tile(a, (H, 1)) if axis == "x" else np.tile(a[:, None], (1, W))
    layer = Image.new("RGBA", (W, H), tuple(color) + (0,))
    layer.putalpha(Image.fromarray(ramp.astype(np.uint8)))
    canvas.alpha_composite(layer)


def _duotone(img, dark, light):
    """A photo in two colours (shadows `dark`, highlights `light`), like the Prayer Walk slide."""
    from PIL import ImageOps
    g = ImageOps.autocontrast(ImageOps.grayscale(img.convert("RGB")), cutoff=1)
    return ImageOps.colorize(g, dark, light).convert("RGBA")


def _gray(person):
    from PIL import ImageOps
    g = ImageOps.grayscale(person.convert("RGB"))
    g = ImageOps.autocontrast(g, cutoff=1).convert("RGBA")
    g.putalpha(person.getchannel("A"))
    return g


def sermon_thumbnail(video: str, title_lines: list[tuple[str, str]], label: str, out: Path,
                     start: float = 0, end: float = 0, at: float | None = None, theme: str = "dark",
                     series_art: Path | None = None) -> Path:
    """1280x720 YouTube thumbnail in one of the THUMB_DESIGNS.

    With `series_art` (the sermon series cover image) that artwork is the background,
    darkened behind the title so it stays readable, and the speaker is cut out on the right.
    """
    from PIL import Image, ImageDraw, ImageFilter
    W, H = 1280, 720
    t = THEMES["dark"] if series_art else THEMES.get(theme, THEMES["dark"])
    layout = "cutout" if series_art else t.get("layout", "cutout")
    if layout not in ("words", "seats"):
        person, face_frac, img, face = _frame_and_person(video, start, end, at, step=10)
    mark_at, mark_h = None, 84
    if layout == "seats":  # the empty chairs, title and passage over the dark wall
        canvas = _seats_background((W, H))
        _wash(canvas, (0, 0, 0), [(0, 90), (0.45, 70), (0.7, 0), (1, 0)], "y")
        bottom = _title(canvas, title_lines, (150, 70, W - 150, 330), t, align="center")
        _passage(canvas, label, 0, bottom + 28, 30, t, align_center=W // 2, rule_w=120)
        mark_at, mark_h = "left", 56
    elif layout == "photo":  # the stage shot itself, darkened on the left under the title
        canvas = _photo(img, face, (W, H), face_x=0.70, zoom=1.3)
        _wash(canvas, t["wash"], [(0, 235), (0.38, 200), (0.58, 60), (0.75, 0), (1, 0)], "x")
        _wash(canvas, t["wash"], [(0, 0), (0.7, 0), (1, 120)], "y")
        bottom = _title(canvas, title_lines, (78, 130, 640, 560), t)
        _passage(canvas, label, 78, bottom + 26, 28, t)
    elif layout == "split":  # a flat panel for the words, the stage shot beside it
        canvas = Image.new("RGBA", (W, H), t["bg"] + (255,))
        pw = int(W * 0.48)
        canvas.alpha_composite(_photo(img, face, (W - pw, H), face_x=0.5, zoom=1.35), (pw, 0))
        ImageDraw.Draw(canvas).rectangle((pw - 10, 0, pw, H), fill=RED + (255,))
        bottom = _title(canvas, title_lines, (64, 150, pw - 60, 540), t)
        _passage(canvas, label, 64, bottom + 26, 26, t)
    elif layout == "cinema":  # full-bleed stage shot, words big along the bottom
        canvas = _photo(img, face, (W, H), face_x=0.5, zoom=1.3, face_y=0.12)
        if t.get("rule"):  # room under the title for the rule and the passage
            _wash(canvas, t["wash"], [(0, 80), (0.28, 0), (0.42, 40), (0.62, 200), (1, 250)], "y")
            bottom = _title(canvas, title_lines, (90, 385, W - 90, 595), t, align="center")
            _passage(canvas, label, 0, bottom + 24, 26, t, align_center=W // 2, rule_w=240)
        else:
            _wash(canvas, t["wash"], [(0, 70), (0.3, 0), (0.45, 30), (0.68, 190), (1, 245)], "y")
            bottom = _title(canvas, title_lines, (90, 440, W - 90, 640), t, align="center")
            _passage(canvas, label, 0, min(bottom + 18, H - 60), 24, t, align_center=W // 2)
        mark_at, mark_h = "left", 64
    elif layout == "words":  # like CFC's event slides: just the words, centred
        canvas = _background((W, H), {**t, "bands": [t["bg"], t["bg"]]})
        bottom = _title(canvas, title_lines, (130, 150, W - 130, 470), t, align="center")
        _passage(canvas, label, 0, bottom + 40, 32, t, align_center=W // 2, rule_w=420)
        mark_at = "center"
    elif layout == "tinted":  # the stage washed navy, like the Prayer Walk slide, speaker in colour
        # Blurred to soft stage light, so the speaker in the photo doesn't echo the cut-out.
        stage = _photo(img, face, (W, H), face_x=0.73, zoom=1.15).filter(ImageFilter.GaussianBlur(38))
        canvas = _duotone(stage, (2, 26, 33), (120, 165, 170))
        _wash(canvas, t["wash"], [(0, 170), (0.5, 120), (1, 70)], "x")
        _place_person(canvas, person, int(H * 0.90), int(W * 0.73), H, face_frac)
        bottom = _title(canvas, title_lines, (78, 130, 640, 540), t)
        _passage(canvas, label, 78, bottom + 30, 30, t, rule_w=260)
    else:  # the speaker cut out on the right, over a designed background
        if series_art:
            canvas = _series_background(series_art, (W, H), [(0, 235), (0.45, 210), (0.68, 90), (1, 40)], "x")
        else:
            canvas = _background((W, H), t)
        _place_person(canvas, _gray(person) if t.get("gray") else person, int(H * 0.90), int(W * 0.73), H,
                      face_frac)
        bottom = _title(canvas, title_lines, (78, 120, 640, 560), t)
        _passage(canvas, label, 78, bottom + 26, 28, t, rule_w=260)
    _frame(canvas, t, 28 if t.get("rule") else 16, 2 if t.get("rule") else 3)
    if t.get("double_frame"):
        _frame(canvas, t, 38, 1)
    mark = _cross(mark_h, t)
    if mark:
        pos = {"left": (48, 44), "center": ((W - mark.width) // 2, 52)}.get(mark_at, (W - mark.width - 48, 44))
        canvas.alpha_composite(mark, pos)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, quality=93)
    return out


def clip_cover(video: str, start: float, end: float, title_lines: list[tuple[str, str]], label: str,
               out: Path, at: float | None = None, theme: str = "dark", series_art: Path | None = None) -> Path:
    """1080x1920 cover in one of the THUMB_DESIGNS, laid out for a vertical frame."""
    from PIL import Image, ImageDraw, ImageFilter
    W, H = 1080, 1920
    t = THEMES["dark"] if series_art else THEMES.get(theme, THEMES["dark"])
    layout = "cutout" if series_art else t.get("layout", "cutout")
    if layout not in ("words", "seats"):
        person, face_frac, img, face = _frame_and_person(video, start, end, at, step=1.5)
    mark_x, mark_y, mark_h = None, 170, 110
    if layout == "seats":  # the empty chairs along the bottom, the words above them
        canvas = _seats_background((W, H))
        bottom = _title(canvas, title_lines, (110, 560, W - 110, 1000), t, align="center")
        _passage(canvas, label, 0, bottom + 44, 38, t, align_center=W // 2, rule_w=160)
        mark_y, mark_h = 330, 90
    elif layout == "cinema":  # full-height stage shot, the words big over the lower part
        canvas = _photo(img, face, (W, H), face_x=0.5, zoom=1.1, face_y=0.2)
        _wash(canvas, t.get("wash", (0, 0, 0)), [(0, 120), (0.14, 0), (0.48, 0), (0.66, 200), (1, 250)], "y")
        bottom = _title(canvas, title_lines, (90, 1250, W - 90, 1620), t, align="center")
        _passage(canvas, label, 0, bottom + 34, 34, t, align_center=W // 2, rule_w=260)
        mark_x, mark_y, mark_h = 70, 70, 80  # in the corner, clear of the speaker's head
    elif layout == "photo":  # the stage shot, darkened along the bottom, title on the left
        canvas = _photo(img, face, (W, H), face_x=0.58, zoom=1.25, face_y=0.16)
        _wash(canvas, t["wash"], [(0, 90), (0.12, 0), (0.45, 0), (0.62, 215), (1, 245)], "y")
        bottom = _title(canvas, title_lines, (80, 1270, W - 140, 1640), t)
        _passage(canvas, label, 80, bottom + 30, 34, t)
        mark_x, mark_y, mark_h = 70, 70, 80
    elif layout == "split":  # a flat panel for the words on top, the stage shot below
        canvas = Image.new("RGBA", (W, H), t["bg"] + (255,))
        ph = int(H * 0.54)
        canvas.alpha_composite(_photo(img, face, (W, ph), face_x=0.5, zoom=1.2, face_y=0.25), (0, H - ph))
        ImageDraw.Draw(canvas).rectangle((0, H - ph - 12, W, H - ph), fill=RED + (255,))
        bottom = _title(canvas, title_lines, (90, 300, W - 90, H - ph - 170), t, align="center")
        _passage(canvas, label, 0, bottom + 30, 34, t, align_center=W // 2)
        mark_y, mark_h = 120, 90
        t = {**t, "cross": "CFC-Cross_FullColor-Dark.png", "mark": NAVY}  # the cross sits on the light panel
    elif layout == "words":  # like CFC's event slides: just the words, centred
        canvas = _background((W, H), {**t, "bands": [t["bg"], t["bg"]]})
        bottom = _title(canvas, title_lines, (110, 620, W - 110, 1180), t, align="center")
        _passage(canvas, label, 0, bottom + 50, 38, t, align_center=W // 2, rule_w=380)
        mark_y = 380
    elif layout == "tinted":  # the stage washed navy, the speaker in colour in front
        stage = _photo(img, face, (W, H), face_x=0.5, zoom=1.1, face_y=0.3).filter(ImageFilter.GaussianBlur(40))
        canvas = _duotone(stage, (2, 26, 33), (120, 165, 170))
        _wash(canvas, t["wash"], [(0, 200), (0.4, 120), (1, 60)], "y")
        _place_person(canvas, person, int(H * 0.56), W // 2, H, face_frac)
        bottom = _title(canvas, title_lines, (100, 330, W - 100, 780), t, align="center")
        _passage(canvas, label, 0, bottom + 34, 34, t, align_center=W // 2, rule_w=260)
    else:  # title in the upper middle, the speaker cut out below it to the bottom edge
        if series_art:
            canvas = _series_background(series_art, (W, H), [(0, 130), (0.15, 220), (0.45, 220), (0.7, 90), (1, 60)], "y")
        else:
            canvas = _background((W, H), t)
        _place_person(canvas, _gray(person) if t.get("gray") else person, int(H * 0.56), W // 2, H, face_frac)
        bottom = _title(canvas, title_lines, (100, 330, W - 100, 800), t, align="center")
        _passage(canvas, label, 0, bottom + 30, 34, t, align_center=W // 2, rule_w=260)
    _frame(canvas, t, 34 if t.get("rule") else 22, 3 if t.get("rule") else 4)
    if t.get("double_frame"):
        _frame(canvas, t, 48, 1)
    mark = _cross(mark_h, t)
    if mark:
        canvas.alpha_composite(mark, ((W - mark.width) // 2 if mark_x is None else mark_x, mark_y))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, quality=93)
    return out


# --- title text ----------------------------------------------------------------------

SOFT_START = {"that", "but", "and", "so", "or", "because", "if", "when", "who", "which"}


def split_title(text: str) -> list[str]:
    """A first guess at how to stack a title: a smaller lead-in line, then the last
    words large on one or two lines ("Advent begins in" / "the dark")."""
    words = text.split()
    if not words:
        return []
    if len(words) <= 2:
        return [" ".join(words)]
    big = max(1, round(len(words) * 0.4))
    lead, rest = words[:-big], words[-big:]
    # Joining words read better in the lead-in than as a big word on their own.
    while len(rest) > 1 and rest[0].lower() in SOFT_START:
        lead.append(rest.pop(0))
    text_big = " ".join(rest)
    if len(text_big) <= 12 or len(rest) == 1:
        lines = [text_big]
    else:  # two lines, as even as the words allow
        cut = min(range(1, len(rest)), key=lambda i: max(len(" ".join(rest[:i])), len(" ".join(rest[i:]))))
        lines = [" ".join(rest[:cut]), " ".join(rest[cut:])]
    return ([" ".join(lead)] if lead else []) + lines


def title_lines(lines: list[str]) -> list[tuple[str, str]]:
    """Lines as typed on the Review screen: with two or more lines the first is the
    smaller lead-in and the rest are large."""
    lines = [x.strip() for x in lines if x.strip()]
    if len(lines) <= 1:
        return [(x, "l") for x in lines]
    return [(lines[0], "s")] + [(x, "l") for x in lines[1:]]


def speaker_photo(video: str, start: float, end: float, out: Path, size=(1080, 1350)) -> Path:
    """A clear frame of the speaker between start and end, cropped to `size` with the face
    near the top: the background of the "photo" quote and carousel designs."""
    found = best_frame(video, start, end, step=0.5 if end - start < 20 else 2.0)
    if not found:
        raise RuntimeError("No clear view of the speaker's face was found.")
    _, img, face = found
    pic = _photo(img, face, size, face_x=0.5, zoom=1.25, face_y=0.14)
    out.parent.mkdir(parents=True, exist_ok=True)
    pic.convert("RGB").save(out, quality=90)
    return out
