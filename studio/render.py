"""Stage 5: cut, reframe to 9:16 and burn in captions with ffmpeg.

Phase 1 look: a centre crop and plain white captions, 2-3 words at a time, in the
lower third above the Reels/Shorts buttons. Phase 3 adds the brand kit,
word-by-word highlighting, the hook title, the logo and face tracking.
"""

from __future__ import annotations

from pathlib import Path

from . import config
from .cut import caption_words
from .ingest import Video
from .reframe import track_speaker, write_sendcmd
from .util import probe_video_size, run, slugify, write_json

MAX_WORDS = 3
ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,6,2,2,90,90,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean_word(w: str) -> str:
    w = w.replace("\\", "").replace("{", "(").replace("}", ")")
    return w.rstrip(",.;:") or w


def caption_groups(words: list[dict]) -> list[list[dict]]:
    """Split words into short on-screen lines, breaking at sentence ends and pauses."""
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        ends_thought = w["w"].endswith((".", "?", "!", ",", ";", ":"))
        if not nxt or len(cur) >= MAX_WORDS or ends_thought or nxt["s"] - w["e"] > 0.5:
            groups.append(cur)
            cur = []
    return groups


def write_ass(path: Path, words: list[dict], clip_start: float, clip_end: float) -> None:
    w, h = config.VERTICAL_W, config.VERTICAL_H
    lines = [ASS_HEADER.format(w=w, h=h, font=config.CAPTION_FONT, margin_v=int(h * 0.27))]
    groups = caption_groups(caption_words(words))
    for k, g in enumerate(groups):
        start = g[0]["s"] - clip_start
        # Hold each line until the next one starts (or briefly after the last word).
        nxt = groups[k + 1][0]["s"] if k + 1 < len(groups) else None
        end = (nxt if nxt is not None and nxt - g[-1]["e"] < 1.0 else g[-1]["e"] + 0.3) - clip_start
        end = min(end, clip_end - clip_start)
        text = " ".join(_clean_word(x["w"]) for x in g)
        lines.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Caption,,0,0,0,,{text}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _crop_filter(src_w: int, src_h: int) -> str:
    target = config.VERTICAL_W / config.VERTICAL_H
    if src_w / src_h > target:  # wider than 9:16: crop the sides
        cw = int(src_h * target) // 2 * 2
        return f"crop={cw}:{src_h}:{(src_w - cw) // 2}:0"
    ch = int(src_w / target) // 2 * 2  # taller: crop top and bottom
    return f"crop={src_w}:{ch}:0:{(src_h - ch) // 2}"


def clip_filename(video: Video, clip: dict) -> str:
    return f"{video.date}_{slugify(video.title, 30)}_{clip['n']:02d}_{slugify(clip.get('hook_title', 'clip'), 40)}.mp4"


def render_clips(video: Video, clips: list[dict]) -> list[Path]:
    out_dir = video.workdir / "clips"
    out_dir.mkdir(parents=True, exist_ok=True)
    src_w, src_h = probe_video_size(Path(video.path))
    crop = _crop_filter(src_w, src_h)
    outputs = []
    for clip in clips:
        name = clip_filename(video, clip)
        ass_name = f"{Path(name).stem}.ass"
        write_ass(out_dir / ass_name, clip["words"], clip["start"], clip["end"])
        duration = clip["end"] - clip["start"]
        print(f"  Rendering clip {clip['n']} of {len(clips)} ({duration:.0f}s): {clip.get('hook_title', '')}")
        frame = crop
        crop_w = int(src_h * config.VERTICAL_W / config.VERTICAL_H) // 2 * 2
        if config.FACE_TRACK and src_w > crop_w:
            track = track_speaker(str(Path(video.path).resolve()), clip["start"], duration, src_w, src_h, crop_w)
            if track:
                cmd_name = f"{Path(name).stem}.cmd"
                write_sendcmd(out_dir / cmd_name, track, duration)
                frame = f"sendcmd=f={cmd_name},crop={crop_w}:{src_h}:{track[0][1]}:0"
            else:
                print("    No face found to follow; using a centre crop.")
        vf = (f"{frame},scale={config.VERTICAL_W}:{config.VERTICAL_H}:flags=lanczos,setsar=1,"
              f"ass={ass_name}")
        # Run inside the clips folder so the subtitle path needs no escaping.
        run([
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{clip['start']:.2f}", "-i", str(Path(video.path).resolve()), "-t", f"{duration:.2f}",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-movflags", "+faststart",
            name,
        ], cwd=out_dir)
        clip["file"] = name
        outputs.append(out_dir / name)

    summary = [{k: v for k, v in c.items() if k != "words"} for c in clips]
    write_json(out_dir / "clips.json", summary)
    return outputs
