"""Stage 5: cut, reframe to 9:16 and burn in the branded captions with ffmpeg.

Highlights ("Mine for highlights") stay wide (16:9): no crop, the same captions and
hook title scaled for a landscape frame, and no logo.

The look comes from the brand kit (studio/brand.py): word-by-word captions with the
spoken word highlighted and Claude's emphasis words in an accent colour, the hook
title over the first seconds, and the logo in a corner. Face tracking keeps the
speaker in frame.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import brand as brandkit
from . import config, progress
from .cut import caption_words
from .ingest import Video
from .reframe import track_speaker, write_sendcmd
from .util import probe_video_size, run, run_ffmpeg, slugify, write_json

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{styles}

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


def _norm(w: str) -> str:
    return re.sub(r"[^a-z0-9']", "", w.lower().replace("\u2019", "'"))


def caption_groups(words: list[dict], per_line: int = 3) -> list[list[dict]]:
    """Split words into short on-screen lines, breaking at sentence ends and pauses."""
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        ends_thought = w["w"].endswith((".", "?", "!", ",", ";", ":"))
        if not nxt or len(cur) >= per_line or ends_thought or nxt["s"] - w["e"] > 0.5:
            groups.append(cur)
            cur = []
    return groups


def emphasis_marks(words: list[dict], emphasis: list[str]) -> set[int]:
    """Indexes of the words that are (part of) one of Claude's emphasis words or phrases."""
    toks = [_norm(w["w"]) for w in words]
    marks: set[int] = set()
    for phrase in emphasis or []:
        p = [t for t in (_norm(x) for x in phrase.split()) if t]
        if not p:
            continue
        for i in range(len(toks) - len(p) + 1):
            if toks[i: i + len(p)] == p:
                marks.update(range(i, i + len(p)))
    return marks


# On a wide frame the kit's sizes (set for 1080x1920) are scaled down by this much.
WIDE_SCALE = 0.8


def _styles(kit: dict, w: int, h: int, wide: bool = False) -> str:
    cap, hook = brandkit.font(kit["caption_font"]), brandkit.font(kit["hook_font"])
    k = WIDE_SCALE if wide else 1.0
    white = brandkit.ass_color(kit["caption_color"])
    if kit["caption_box"]:
        # BorderStyle 3 draws a box behind each line; "Outline" is its padding.
        cap_rest = f"{brandkit.ass_color(kit['box_color'], kit['box_opacity'])},{brandkit.ass_color(kit['box_color'], kit['box_opacity'])}"
        cap_border = f"3,{round(16 * k)},0"
    else:
        cap_rest = "&H00000000,&H80000000"
        cap_border = "1,5,2"
    hook_box = brandkit.ass_color(kit["hook_box_color"])
    if wide:
        # Captions along the bottom; the hook title as a lower third just above them,
        # over the speaker's chest (the head is in the top third of a service shot).
        margin_v, cap_side = int(h * 0.07), 240
        hook_align, hook_v, hook_side = 2, int(h * 0.24), 240
    else:
        margin_v, cap_side = int(h * kit["caption_position"] / 100), 90
        hook_align, hook_v, hook_side = 8, int(h * kit["hook_position"] / 100), 110
    return "\n".join([
        f"Style: Caption,{cap['family']},{round(kit['caption_size'] * k)},{white},{white},{cap_rest},"
        f"{int(cap['bold'])},0,0,0,100,100,0,0,{cap_border},2,{cap_side},{cap_side if wide else 150},{margin_v},1",
        f"Style: Hook,{hook['family']},{round(kit['hook_size'] * k)},{brandkit.ass_color(kit['hook_color'])},"
        f"{brandkit.ass_color(kit['hook_color'])},{hook_box},{hook_box},{int(hook['bold'])},0,0,0,100,100,0,0,"
        f"3,{round(24 * k)},0,{hook_align},{hook_side},{hook_side},{hook_v},1",
    ])


def _caption_text(group: list[dict], current: int | None, marks: set[int], offset: int, kit: dict) -> str:
    out = []
    for k, w in enumerate(group):
        text = _clean_word(w["w"])
        if kit["uppercase"]:
            text = text.upper()
        color = None
        if offset + k in marks:
            color = kit["emphasis_color"]
        if k == current:
            color = kit["highlight_color"] if offset + k not in marks else kit["emphasis_color"]
        out.append(f"{{\\c{brandkit.inline_color(color)}}}{text}{{\\r}}" if color else text)
    return " ".join(out)


def hook_text(hook: str, emphasis: list[str], kit: dict) -> str:
    """The hook title, with any emphasis words in it picked out in the highlight colour."""
    words = [{"w": x} for x in hook.split()]
    marks = emphasis_marks(words, emphasis)
    out = []
    for i, w in enumerate(words):
        t = w["w"].replace("{", "(").replace("}", ")")
        out.append(f"{{\\c{brandkit.inline_color(kit['highlight_color'])}}}{t}{{\\r}}" if i in marks else t)
    return " ".join(out)


def write_ass(path: Path, words: list[dict], clip_start: float, clip_end: float,
              hook: str = "", emphasis: list[str] | None = None, kit: dict | None = None,
              wide: bool = False) -> None:
    """Word-by-word captions: each line shows 2-4 words (two more on a wide video), and
    the word being said is highlighted as it is spoken. Emphasis words keep their accent
    colour throughout."""
    kit = kit or brandkit.load()
    w, h = (config.WIDE_W, config.WIDE_H) if wide else (config.VERTICAL_W, config.VERTICAL_H)
    lines = [ASS_HEADER.format(w=w, h=h, styles=_styles(kit, w, h, wide))]
    shown = caption_words(words)
    marks = emphasis_marks(shown, emphasis or [])
    groups = caption_groups(shown, kit["words_per_line"] + (2 if wide else 0))
    offset = 0
    duration = clip_end - clip_start
    for k, g in enumerate(groups):
        # Hold each line until the next one starts (or briefly after the last word).
        nxt = groups[k + 1][0]["s"] if k + 1 < len(groups) else None
        line_end = nxt if nxt is not None and nxt - g[-1]["e"] < 1.0 else g[-1]["e"] + 0.3
        for i, word in enumerate(g):
            a = (g[0]["s"] if i == 0 else word["s"]) - clip_start
            b = (g[i + 1]["s"] if i + 1 < len(g) else line_end) - clip_start
            a, b = max(0.0, a), min(b, duration)
            if b - a < 0.01:
                continue
            lines.append(f"Dialogue: 0,{_ass_time(a)},{_ass_time(b)},Caption,,0,0,0,,"
                         f"{_caption_text(g, i, marks, offset, kit)}")
        offset += len(g)
    if kit["hook_on"] and hook.strip():
        end = min(max(kit["hook_seconds"], 4.0) if wide else kit["hook_seconds"], duration)
        lines.append(f"Dialogue: 1,{_ass_time(0)},{_ass_time(end)},Hook,,0,0,0,,"
                     f"{{\\fad(120,250)}}{hook_text(hook.strip(), emphasis or [], kit)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def brand_filters(kit: dict, frame: str, ass_name: str, fonts: Path,
                  wide: bool = False, duration: float | None = None) -> tuple[list[str], str]:
    """Extra ffmpeg inputs and the filter graph for the reframed, captioned and
    logo-stamped picture (output label [v]). Wide highlights have no logo.

    The logo either stays in a corner for the whole clip, or (logo_when "end") fades in
    large in the middle over the last seconds, with the picture dimmed behind it like an
    end card. That needs the clip's `duration`; without one the end card shows from the
    start (the brand kit preview uses this to show how the end looks)."""
    W, H = (config.WIDE_W, config.WIDE_H) if wide else (config.VERTICAL_W, config.VERTICAL_H)
    fdir = fonts.as_posix().replace(":", "\\:")
    subs = f"ass={ass_name}:fontsdir='{fdir}'"
    pic = f"[0:v]{frame},scale={W}:{H}:flags=lanczos,setsar=1"
    logo = brandkit.logo_path(kit["logo_file"]) if kit["logo_on"] and not wide else None
    if not logo:
        return [], f"{pic},{subs}[v]"
    if kit.get("logo_when") == "end":
        secs = kit["logo_end_seconds"]
        st = max(0.0, (duration or secs) - secs)
        lw = int(W * min(70, kit["logo_width"] * 2) / 100) // 2 * 2
        fade = f"fade=t=in:st={st:.2f}:d=0.6:alpha=1"
        # Dim the picture, then the captions on top (so the last words stay readable),
        # then the logo above the captions.
        graph = (f"{pic}[pic];color=c=black:s={W}x{H}:r=30,format=rgba,colorchannelmixer=aa=0.55,{fade}[dim];"
                 f"[pic][dim]overlay=shortest=1,{subs}[base];"
                 f"[1:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa={kit['logo_opacity'] / 100:.2f},{fade}[logo];"
                 f"[base][logo]overlay=(W-w)/2:H*0.40-h/2:shortest=1[v]")
        return ["-loop", "1", "-i", str(logo.resolve())], graph
    graph = f"{pic},{subs}"
    lw = int(W * kit["logo_width"] / 100) // 2 * 2
    margin_x, top, bottom = 70, int(H * 0.06), int(H * 0.13)
    x = {"top-left": f"{margin_x}", "bottom-left": f"{margin_x}", "top-right": f"W-w-{margin_x}",
         "bottom-right": f"W-w-{margin_x}", "top-center": "(W-w)/2"}[kit["logo_position"]]
    y = f"{top}" if kit["logo_position"].startswith("top") else f"H-h-{bottom}"
    graph += (f"[base];[1:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa={kit['logo_opacity'] / 100:.2f}[logo];"
              f"[base][logo]overlay={x}:{y}[v]")
    return ["-i", str(logo.resolve())], graph


def _crop_filter(src_w: int, src_h: int) -> str:
    target = config.VERTICAL_W / config.VERTICAL_H
    if src_w / src_h > target:  # wider than 9:16: crop the sides
        cw = int(src_h * target) // 2 * 2
        return f"crop={cw}:{src_h}:{(src_w - cw) // 2}:0"
    ch = int(src_w / target) // 2 * 2  # taller: crop top and bottom
    return f"crop={src_w}:{ch}:0:{(src_h - ch) // 2}"


WIDE_KINDS = ("highlight", "pack_long")
_NAME_PART = {"highlight": "highlight-{n:02d}", "pack_reel": "pack-reel-{n}", "pack_long": "pack-long"}


def clip_filename(video: Video, clip: dict) -> str:
    n = _NAME_PART.get(clip.get("kind"), "{n:02d}").format(n=clip["n"])
    title = clip.get("name_title") or video.title  # the weekly pack names files by the passage
    return f"{video.date}_{slugify(title, 30)}_{n}_{slugify(clip.get('hook_title', 'clip'), 40)}.mp4"


def _fit_wide(src_w: int, src_h: int) -> str:
    """Fill a 16:9 frame: crop a little off a source that isn't 16:9 rather than add bars."""
    target = config.WIDE_W / config.WIDE_H
    if abs(src_w / src_h - target) < 0.01:
        return "null"
    if src_w / src_h > target:
        cw = int(src_h * target) // 2 * 2
        return f"crop={cw}:{src_h}:{(src_w - cw) // 2}:0"
    ch = int(src_w / target) // 2 * 2
    return f"crop={src_w}:{ch}:0:{(src_h - ch) // 2}"


def render_clip(video: Video, clip: dict, total: int | None = None) -> Path:
    """Render one clip into media/<video>/clips/ and return its path.

    `clip` needs start, end, n, hook_title and words (the words inside the clip). A clip
    of a kind in WIDE_KINDS (a highlight or the weekly pack's long clip) is rendered
    wide (16:9) instead of vertical.
    """
    wide = clip.get("kind") in WIDE_KINDS
    out_dir = video.workdir / "clips"
    out_dir.mkdir(parents=True, exist_ok=True)
    src_w, src_h = probe_video_size(Path(video.path))
    name = clip_filename(video, clip)
    ass_name = f"{Path(name).stem}.ass"
    kit = brandkit.load()
    write_ass(out_dir / ass_name, clip["words"], clip["start"], clip["end"],
              clip.get("hook_title", ""), clip.get("emphasis_words") or [], kit, wide=wide)
    duration = clip["end"] - clip["start"]
    of = f" of {total}" if total else ""
    what = "highlight" if wide else "clip"
    length = f"{duration / 60:.1f} min" if wide else f"{duration:.0f}s"
    print(f"  Rendering {what} {clip['n']}{of} ({length}): {clip.get('hook_title', '')}")
    frame = _fit_wide(src_w, src_h) if wide else _crop_filter(src_w, src_h)
    crop_w = int(src_h * config.VERTICAL_W / config.VERTICAL_H) // 2 * 2
    if not wide and config.FACE_TRACK and src_w > crop_w:
        track = track_speaker(str(Path(video.path).resolve()), clip["start"], duration, src_w, src_h, crop_w)
        if track:
            cmd_name = f"{Path(name).stem}.cmd"
            write_sendcmd(out_dir / cmd_name, track, duration)
            frame = f"sendcmd=f={cmd_name},crop={crop_w}:{src_h}:{track[0][1]}:0"
        else:
            print("    No face found to follow; using a centre crop.")
    extra, graph = brand_filters(kit, frame, ass_name, brandkit.render_font_dir(), wide=wide, duration=duration)
    # Run inside the clips folder so the subtitle path needs no escaping. A long wide
    # highlight reports its progress as it goes.
    go = (lambda cmd, cwd: run_ffmpeg(cmd, duration, cwd=cwd)) if wide else (lambda cmd, cwd: run(cmd, cwd=cwd))
    go([
        "ffmpeg", "-y", "-v", "error",
        "-ss", f"{clip['start']:.2f}", "-t", f"{duration:.2f}", "-i", str(Path(video.path).resolve()),
        *extra,
        "-filter_complex", graph, "-map", "[v]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
        "-movflags", "+faststart",
        name,
    ], out_dir)
    clip["file"] = name
    return out_dir / name


def render_clips(video: Video, clips: list[dict]) -> list[Path]:
    outputs = []
    for k, clip in enumerate(clips):
        progress.update(k / len(clips))
        outputs.append(render_clip(video, clip, total=len(clips)))
    progress.update(1.0)
    summary = [{k: v for k, v in c.items() if k != "words"} for c in clips]
    write_json(video.workdir / "clips" / "clips.json", summary)
    return outputs
