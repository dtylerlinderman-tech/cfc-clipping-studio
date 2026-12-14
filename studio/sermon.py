"""Full-sermon mode: cut just the sermon out of a full livestream service.

Claude reads the whole service transcript and names the first and last sentence of
the message, leaving out the welcome, announcements, offering and worship. The cut
keeps the original 16:9 frame and comes with an .srt caption file and a suggested
YouTube title and description.

Manual override: give --start and --end (e.g. 32:10 and 1:14:05) to skip Claude.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from .cut import caption_words
from .ingest import Video
from .ai import ask_structured
from .selection import transcript_lines
from .util import StudioError, fmt_time, read_json, run_ffmpeg, slugify, write_json

MIN_SERMON_SECONDS = 8 * 60


class SermonBounds(BaseModel):
    start_sentence: int = Field(description="Number of the first sentence of the sermon")
    end_sentence: int = Field(description="Number of the last sentence of the sermon (inclusive)")
    title: str = Field(description="YouTube title for the sermon video, under 70 characters")
    description: str = Field(description="YouTube description: 2-3 sentences on the message, then the main scripture reference if one is read")
    thumbnail_words: list[str] = Field(default_factory=list, description="4 different options for the big words on the YouTube thumbnail, 2 to 5 words each")
    reason: str = Field(description="One line on how the start and end were identified")


SYSTEM = """You edit Christ Fellowship Church (CFC) livestream recordings. A full \
service usually runs: pre-service countdown, worship songs, welcome and announcements, \
sometimes an offering moment or more songs, the sermon, then a closing song, prayer \
or dismissal.

Your job is to find where the sermon itself starts and ends, so it can be posted as \
its own video.

Start: the first sentence of the preacher's message. Include a short personal opening, \
a scripture reading or an opening prayer that leads straight into the message. Leave \
out worship, the welcome, announcements, offering talk and any hand-off between \
speakers ("let's welcome pastor...").

End: the last sentence of the message, including the preacher's closing prayer for \
the message if there is one. Leave out a response song, announcements, the \
benediction given by someone else and the dismissal. Never include sentences marked \
[MUSIC] at either end.

Also suggest 4 options for the big words on the sermon's YouTube thumbnail. Each is 2 \
to 5 words in sentence case: the sermon's big idea, a line the preacher repeats, or the \
question the sermon answers, in words that make someone want to watch. Not the \
scripture reference, and faithful to what is actually said."""


def _problems(b: SermonBounds, sentences: list[dict]) -> list[str]:
    if not 0 <= b.start_sentence <= b.end_sentence < len(sentences):
        return [f"Sentence numbers {b.start_sentence}-{b.end_sentence} are out of range (0-{len(sentences) - 1})."]
    errs = []
    if sentences[b.start_sentence]["music"] or sentences[b.end_sentence]["music"]:
        errs.append("The sermon must not start or end on a sentence marked [MUSIC].")
    return errs


def parse_time(text: str) -> float:
    """'1:14:05', '32:10' or '1930' (seconds) -> seconds."""
    try:
        parts = [float(p) for p in text.strip().split(":")]
    except ValueError as e:
        raise StudioError(f"Could not read the time \"{text}\". Use h:mm:ss or mm:ss.") from e
    seconds = 0.0
    for p in parts:
        seconds = seconds * 60 + p
    return seconds


def find_sermon(video: Video, transcript: dict, start: str | None = None, end: str | None = None,
                force: bool = False) -> dict:
    sentences = transcript["sentences"]
    out_path = video.workdir / "sermon.json"

    if start or end:
        if not (start and end):
            raise StudioError("Give both --start and --end, or neither.")
        s, e = parse_time(start), parse_time(end)
        inside = [x["i"] for x in sentences if x["e"] > s and x["s"] < e]
        if not inside:
            raise StudioError("No speech between those times.")
        bounds = {"start_sentence": inside[0], "end_sentence": inside[-1], "title": video.title,
                  "description": "", "reason": "Times given by hand."}
    elif out_path.exists() and not force:
        print("  Using the saved sermon start and end (sermon.json). Pass --reselect to ask Claude again.")
        return read_json(out_path)
    else:
        msg = (f"Service recording: \"{video.title}\" ({video.date}), {fmt_time(video.duration)} long.\n\n"
               + (f"The first {fmt_time(transcript['skipped'])} (welcome and worship) were not transcribed.\n\n"
                  if transcript.get("skipped") else "")
               + "Find the sermon. Transcript, one sentence per line as [number] (start-end) text:\n\n"
               + transcript_lines(sentences))
        result, errs = ask_structured("sermon", SYSTEM, msg, SermonBounds, video.workdir,
                                      check=lambda r: _problems(r, sentences),
                                      what="the sermon's start and end")
        for e in errs:
            print(f"  Note: {e}")
        bounds = result.model_dump()
    return snap_bounds(video, transcript, bounds)


def whole_sermon(video: Video, transcript: dict) -> dict:
    """A sermon-only recording: the sermon is all of it (minus music at either end)."""
    bounds = {"start_sentence": 0, "end_sentence": len(transcript["sentences"]) - 1, "title": video.title,
              "description": "", "thumbnail_words": [], "reason": "The recording is the sermon.", "whole": True}
    return snap_bounds(video, transcript, bounds)


def snap_bounds(video: Video, transcript: dict, bounds: dict) -> dict:
    """Skip music at either end, add the start and end times, and save sermon.json."""
    sentences = transcript["sentences"]
    a, b = bounds["start_sentence"], bounds["end_sentence"]
    if not 0 <= a <= b < len(sentences):
        raise StudioError(f"Sermon sentence numbers {a}-{b} are out of range.")
    # Never start or end inside music.
    while a < b and sentences[a]["music"]:
        a += 1
    while b > a and sentences[b]["music"]:
        b -= 1

    words = transcript["words"]
    w0, w1 = sentences[a]["w0"], sentences[b]["w1"]
    prev_end = words[w0 - 1]["e"] if w0 > 0 else 0.0
    next_start = words[w1 + 1]["s"] if w1 + 1 < len(words) else video.duration
    bounds.update({
        "start_sentence": a, "end_sentence": b,
        "start": round(max(prev_end, words[w0]["s"] - 0.75), 2),
        "end": round(min(next_start, words[w1]["e"] + 1.5, video.duration), 2),
    })
    write_json(video.workdir / "sermon.json", bounds)
    return bounds


def _srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(path: Path, words: list[dict], offset: float) -> None:
    """Sentence-sized caption lines (about 8-12 words) for uploading to YouTube."""
    blocks, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if (not nxt or len(cur) >= 12 or (len(cur) >= 5 and w["w"].endswith((".", "?", "!", ",")))
                or nxt["s"] - w["e"] > 1.0):
            blocks.append(cur)
            cur = []
    out = []
    for n, g in enumerate(blocks, 1):
        text = " ".join(x["w"] for x in g)
        out.append(f"{n}\n{_srt_time(g[0]['s'] - offset)} --> {_srt_time(g[-1]['e'] - offset + 0.2)}\n{text}\n")
    path.write_text("\n".join(out), encoding="utf-8")


def render_sermon(video: Video, transcript: dict, bounds: dict) -> Path:
    out_dir = video.workdir / "sermon"
    out_dir.mkdir(parents=True, exist_ok=True)
    # Named after the sermon's own title (the passage) when there is one, else the stream title.
    stem = f"{video.date}_{slugify(bounds.get('title') or video.title, 40)}_full-sermon"
    start, end = bounds["start"], bounds["end"]
    duration = end - start

    music_inside = [m for m in transcript["music"] if min(end, m[1]) - max(start, m[0]) > 3]
    if music_inside:
        print("  Warning: music detected inside the sermon at "
              + ", ".join(f"{fmt_time(s)}-{fmt_time(e)}" for s, e in music_inside)
              + ". Check those spots before posting (song licenses don't cover re-posting).")
    if duration < MIN_SERMON_SECONDS:
        print(f"  Warning: the sermon is only {fmt_time(duration)} long. Check the start and end.")

    w0 = bounds.get("w0", transcript["sentences"][bounds["start_sentence"]]["w0"])
    w1 = bounds.get("w1", transcript["sentences"][bounds["end_sentence"]]["w1"])
    words = transcript["words"][w0: w1 + 1]
    write_srt(out_dir / f"{stem}.srt", caption_words(words), start)
    post = (f"{bounds.get('title') or video.title}\n\n{bounds.get('description', '').strip()}\n\n"
            f"Sermon from {video.date}, {fmt_time(duration)}.\n"
            f"Cut from {fmt_time(start)} to {fmt_time(end)} of the service recording.\n")
    (out_dir / f"{stem}.txt").write_text(post, encoding="utf-8")

    print(f"  Rendering the full sermon ({fmt_time(duration)}). This takes a few minutes...")
    fade_out = max(0.0, duration - 0.5)
    run_ffmpeg([
        "ffmpeg", "-y", "-v", "error",
        "-ss", f"{start:.2f}", "-i", str(Path(video.path).resolve()), "-t", f"{duration:.2f}",
        "-af", f"afade=t=in:d=0.4,afade=t=out:st={fade_out:.2f}:d=0.5",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart",
        f"{stem}.mp4",
    ], duration, cwd=out_dir)
    return out_dir / f"{stem}.mp4"


def set_sermon_range(video: Video, transcript: dict, bounds: dict, start: float, end: float) -> dict:
    """New start and end picked by hand (in the web app), snapped to whole words.

    Keeps the title and description; raises StudioError if there is no speech there.
    """
    from .cut import word_span
    words, sentences = transcript["words"], transcript["sentences"]
    span = word_span(words, start, end)
    if span is None:
        raise StudioError("There is no speech between those points.")
    w0, w1 = span
    prev_end = words[w0 - 1]["e"] if w0 > 0 else 0.0
    next_start = words[w1 + 1]["s"] if w1 + 1 < len(words) else video.duration
    a = next(x["i"] for x in sentences if x["w1"] >= w0)
    b = next(x["i"] for x in reversed(sentences) if x["w0"] <= w1)
    bounds = {**bounds, "start_sentence": a, "end_sentence": b, "w0": w0, "w1": w1,
              "start": round(max(prev_end, words[w0]["s"] - 0.75), 2),
              "end": round(min(next_start, words[w1]["e"] + 1.5, video.duration), 2)}
    write_json(video.workdir / "sermon.json", bounds)
    return bounds
