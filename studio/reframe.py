"""Keep the speaker in frame when cropping a wide video to 9:16.

Looks for faces 4 times a second (front-on and side-on), picks the speaker, and
turns those positions into a smooth crop path:
- a gap with no face (looking down, a slide) holds the last position;
- the path is smoothed over about 2 seconds so the crop glides instead of jitters;
- at a camera cut the crop jumps straight to the new framing instead of panning.

The path is written as an ffmpeg `sendcmd` file that moves the crop window.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

SAMPLE_FPS = 4
ANALYSIS_W = 640
CMD_FPS = 15  # crop updates per second in the output


def _detectors():
    import cv2
    base = Path(cv2.data.haarcascades)
    return (cv2, cv2.CascadeClassifier(str(base / "haarcascade_frontalface_alt2.xml")),
            cv2.CascadeClassifier(str(base / "haarcascade_profileface.xml")))


def _frames(video: str, start: float, duration: float, w: int, h: int):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.2f}", "-i", video, "-t", f"{duration:.2f}",
           "-vf", f"fps={SAMPLE_FPS},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (w * h)
    return np.frombuffer(raw[: n * w * h], dtype=np.uint8).reshape(n, h, w)


def _faces(cv2, frontal, profile, img) -> list[tuple[float, float]]:
    """(centre x, area) of each face found in a grayscale frame."""
    found = []
    for (x, y, w, h) in frontal.detectMultiScale(img, 1.1, 5, minSize=(22, 22)):
        found.append((x + w / 2, w * h))
    for (x, y, w, h) in profile.detectMultiScale(img, 1.1, 6, minSize=(22, 22)):
        found.append((x + w / 2, w * h))
    flipped = cv2.flip(img, 1)
    for (x, y, w, h) in profile.detectMultiScale(flipped, 1.1, 6, minSize=(22, 22)):
        found.append((img.shape[1] - (x + w / 2), w * h))
    return found


def _smooth(values: np.ndarray, window: int, kind: str) -> np.ndarray:
    if len(values) < 3:
        return values
    pad = window // 2
    padded = np.pad(values, pad, mode="edge")
    if kind == "median":
        return np.array([np.median(padded[i: i + window]) for i in range(len(values))])
    return np.convolve(padded, np.ones(window) / window, mode="valid")[: len(values)]


def track_speaker(video: str, start: float, duration: float, src_w: int, src_h: int,
                  crop_w: int) -> list[tuple[float, int]] | None:
    """Crop-window left edge over time, or None if no speaker could be followed."""
    try:
        cv2, frontal, profile = _detectors()
    except ImportError:
        return None
    h = int(round(ANALYSIS_W * src_h / src_w / 2)) * 2
    frames = _frames(video, start, duration, ANALYSIS_W, h)
    if len(frames) == 0:
        return None
    scale = src_w / ANALYSIS_W

    # Camera cuts: a big jump in the picture between samples.
    diffs = [0.0] + [float(np.mean(np.abs(frames[i].astype(np.int16) - frames[i - 1]))) for i in range(1, len(frames))]
    cuts = [i for i, d in enumerate(diffs) if d > 28]

    centres: list[float | None] = []
    prev = None
    for i, img in enumerate(frames):
        if i in cuts:
            prev = None
        faces = _faces(cv2, frontal, profile, img)
        if not faces:
            centres.append(None)
            continue
        biggest = max(a for _, a in faces)
        candidates = [f for f in faces if f[1] >= 0.4 * biggest]
        pick = min(candidates, key=lambda f: abs(f[0] - prev)) if prev is not None else max(candidates, key=lambda f: f[1])
        prev = pick[0]
        centres.append(pick[0] * scale)

    if sum(c is not None for c in centres) < 0.2 * len(centres):
        return None

    bounds = [0] + [c for c in cuts if c > 0] + [len(centres)]

    # No face (turned away, looking down)? Follow whatever moves against the stage.
    # Within one camera shot, the median frame is the empty background; the speaker
    # is the main thing that differs from it.
    for a, b in zip(bounds, bounds[1:]):
        if b - a < 8 or all(c is not None for c in centres[a:b]):
            continue
        background = np.median(frames[a:b], axis=0)
        for i in range(a, b):
            if centres[i] is not None:
                continue
            cols = (np.abs(frames[i].astype(np.float32) - background) > 25).sum(axis=0)
            if cols.sum() < 0.005 * frames[i].size:
                continue
            cum = np.cumsum(cols)
            centres[i] = float(np.searchsorted(cum, cum[-1] / 2)) * scale  # weighted median column

    # Smooth each camera shot on its own so cuts stay cuts.
    path = np.full(len(centres), src_w / 2)
    last = src_w / 2
    for a, b in zip(bounds, bounds[1:]):
        seg = centres[a:b]
        known = [c for c in seg if c is not None]
        if not known:
            path[a:b] = last
            continue
        filled, hold = [], known[0]
        for c in seg:
            hold = c if c is not None else hold
            filled.append(hold)
        arr = _smooth(np.array(filled), 5, "median")
        arr = _smooth(arr, 9, "mean")
        path[a:b] = arr
        last = arr[-1]

    left = np.clip(path - crop_w / 2, 0, src_w - crop_w)
    times = np.arange(len(left)) / SAMPLE_FPS
    return [(float(t), int(x) // 2 * 2) for t, x in zip(times, left)]


def write_sendcmd(path: Path, track: list[tuple[float, int]], duration: float) -> None:
    """Interpolate the sampled path to CMD_FPS and write ffmpeg sendcmd lines."""
    ts = np.array([t for t, _ in track])
    xs = np.array([x for _, x in track], dtype=float)
    lines = []
    last = None
    for t in np.arange(0, duration, 1 / CMD_FPS):
        x = int(np.interp(t, ts, xs)) // 2 * 2
        if x != last:
            lines.append(f"{t:.3f} crop x {x};")
            last = x
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
