"""Stage 3: ask Claude which moments make the strongest stand-alone clips.

Only the transcript text is sent; the video never leaves the machine. Claude picks
whole sentences by number, so every clip starts and ends on a sentence boundary.
The reply is saved as moments.json next to the transcript so clips can be
re-rendered later without calling Claude again.
"""

from __future__ import annotations

from typing import List

from pydantic import BaseModel, Field

from . import config
from .ingest import Video
from .ai import ask_structured, mode as ai_mode
from .util import StudioError, fmt_time, read_json, write_json


class PickedMoment(BaseModel):
    start_sentence: int = Field(description="Number of the first sentence in the clip or passage")
    end_sentence: int = Field(description="Number of the last sentence in the clip or passage (inclusive)")
    hook_title: str = Field(description="Title shown on screen at the start: under 8 words for a clip, under 10 for a highlight")
    cover_words: List[str] = Field(default_factory=list, description="2 other options for the words on the cover or thumbnail image, 2 to 5 words each, different from the hook title")
    emphasis_words: List[str] = Field(description="2 to 6 words or short phrases said in it, to show in the accent color")
    reason: str = Field(description="One line on why it works on its own")
    score: int = Field(description="Strength as a stand-alone video, 1 to 10")


class Selection(BaseModel):
    moments: List[PickedMoment]


SYSTEM = """You are the social media editor for Christ Fellowship Church (CFC). You \
choose moments from Sunday sermons to post as short vertical clips on Instagram Reels, \
YouTube Shorts and TikTok, where most viewers do not know the church yet.

A strong clip:
- makes sense to someone who never heard the rest of the sermon: no "as I said earlier", \
no unexplained "this" or "he", no setup that happens outside the clip;
- opens with a line that stops the scroll: a question, a bold claim, a vivid story \
beat, or a direct "you" statement; never a greeting, announcement or transition;
- lands on a complete thought: the punchline, the application, or the turn of the story;
- carries one clear idea, with a pastoral and hopeful tone.

Never choose sentences marked [MUSIC]; never include song lyrics, prayers led over \
music, announcements, offering talk or housekeeping. Choose distinct moments that do \
not overlap. Hook titles must be faithful to what is actually said, never clickbait \
the clip does not deliver."""


def transcript_lines(sentences: list[dict]) -> str:
    lines = []
    for s in sentences:
        tag = " [MUSIC]" if s["music"] else ""
        lines.append(f"[{s['i']}] ({fmt_time(s['s'])}-{fmt_time(s['e'])}){tag} {s['text']}")
    return "\n".join(lines)


def _clip_request(video: Video, sentences: list[dict], count: int) -> str:
    return f"""Sermon: "{video.title}" ({video.date})

Pick the {count} strongest moments for vertical clips. Each moment must run \
{config.CLIP_MIN_SECONDS}-{config.CLIP_MAX_SECONDS} seconds (use the times shown) and \
cover a continuous run of sentences, from start_sentence to end_sentence inclusive. \
Return them strongest first.

Transcript, one sentence per line as [number] (start-end) text:

{transcript_lines(sentences)}"""


def _problems(sel: Selection, sentences: list[dict], count: int) -> list[str]:
    errs = []
    n = len(sentences)
    for k, m in enumerate(sel.moments, 1):
        if not (0 <= m.start_sentence <= m.end_sentence < n):
            errs.append(f"Moment {k}: sentence numbers {m.start_sentence}-{m.end_sentence} are out of range.")
            continue
        dur = sentences[m.end_sentence]["e"] - sentences[m.start_sentence]["s"]
        if not (config.CLIP_MIN_SECONDS - 3 <= dur <= config.CLIP_MAX_SECONDS + 3):
            errs.append(f"Moment {k} runs {dur:.0f}s; it must be {config.CLIP_MIN_SECONDS}-{config.CLIP_MAX_SECONDS}s.")
        if any(s["music"] for s in sentences[m.start_sentence: m.end_sentence + 1]):
            errs.append(f"Moment {k} includes sentences marked [MUSIC].")
        if len(m.hook_title.split()) >= 8:
            errs.append(f"Moment {k}: hook title must be under 8 words.")
        if not 2 <= len(m.emphasis_words) <= 6:
            errs.append(f"Moment {k}: give 2-6 emphasis words.")
    if not 3 <= len(sel.moments) <= max(count, 3):
        errs.append(f"Return between 3 and {count} moments.")
    return errs


def select_moments(video: Video, transcript: dict, count: int = 5, force: bool = False) -> list[dict]:
    out_path = video.workdir / "moments.json"
    if out_path.exists() and not force:
        print("  Using the saved clip choices (moments.json). Pass --reselect to ask Claude again.")
        return read_json(out_path)["moments"]

    sentences = transcript["sentences"]
    sel, errs = ask_structured(
        "moments", SYSTEM, _clip_request(video, sentences, count), Selection, video.workdir,
        check=lambda r: _problems(r, sentences, count), what="clip choices")
    if errs:
        print("  Note: some choices still break the rules and will be fixed or dropped in the next step:")
        for e in errs:
            print(f"    - {e}")

    moments = []
    for m in sel.moments:
        if not 0 <= m.start_sentence <= m.end_sentence < len(sentences):
            continue
        moments.append({
            "start": sentences[m.start_sentence]["s"],
            "end": sentences[m.end_sentence]["e"],
            "start_sentence": m.start_sentence,
            "end_sentence": m.end_sentence,
            "hook_title": m.hook_title.strip(),
            "cover_words": m.cover_words,
            "emphasis_words": m.emphasis_words,
            "reason": m.reason.strip(),
            "score": max(1, min(10, m.score)),
        })
    write_json(out_path, {"mode": "clip", "via": ai_mode(), "model": config.CLAUDE_MODEL, "moments": moments})
    return moments


# --- "Mine for highlights": longer wide passages for YouTube and Facebook ------------

HIGHLIGHT_SYSTEM = """You are the video editor for Christ Fellowship Church (CFC). You \
choose longer passages from Sunday sermons to post as wide highlight videos on YouTube \
and Facebook, for people who will watch several minutes but did not hear the sermon.

A strong highlight:
- is one complete teaching point: it sets up the idea, works it through (a passage of \
Scripture, a story, an illustration) and lands the application;
- makes sense on its own: no "as I said earlier", no unexplained "this" or "he", no \
setup that happens outside the passage;
- opens on a line that pulls the viewer in, never a greeting, a transition or "turn \
with me to";
- ends on a resolved thought, not halfway through an argument.

Never choose sentences marked [MUSIC]; never include song lyrics, prayers led over \
music, announcements, offering talk or housekeeping. Passages must not overlap. Titles \
must be faithful to what is actually said, never clickbait the passage does not deliver."""


def _highlight_request(video: Video, sentences: list[dict], count: int) -> str:
    lo, hi = config.HIGHLIGHT_MIN_SECONDS // 60, config.HIGHLIGHT_MAX_SECONDS // 60
    return f"""Sermon: "{video.title}" ({video.date})

Pick the 1 to {count} strongest passages for wide highlight videos. Only return a \
second one if it is as strong as the first and covers a different point. Each passage \
must run {lo}-{hi} minutes (use the times shown) and cover a continuous run of \
sentences, from start_sentence to end_sentence inclusive. hook_title is the video's \
title, shown on screen at the start. Return them strongest first.

Transcript, one sentence per line as [number] (start-end) text:

{transcript_lines(sentences)}"""


def _highlight_problems(sel: Selection, sentences: list[dict], count: int) -> list[str]:
    errs = []
    n = len(sentences)
    lo, hi = config.HIGHLIGHT_MIN_SECONDS, config.HIGHLIGHT_MAX_SECONDS
    for k, m in enumerate(sel.moments, 1):
        if not (0 <= m.start_sentence <= m.end_sentence < n):
            errs.append(f"Passage {k}: sentence numbers {m.start_sentence}-{m.end_sentence} are out of range.")
            continue
        dur = sentences[m.end_sentence]["e"] - sentences[m.start_sentence]["s"]
        if not (lo - 10 <= dur <= hi + 10):
            errs.append(f"Passage {k} runs {dur / 60:.1f} minutes; it must be {lo // 60}-{hi // 60} minutes.")
        if any(s["music"] for s in sentences[m.start_sentence: m.end_sentence + 1]):
            errs.append(f"Passage {k} includes sentences marked [MUSIC].")
        if len(m.hook_title.split()) >= 10:
            errs.append(f"Passage {k}: the title must be under 10 words.")
        if not 2 <= len(m.emphasis_words) <= 6:
            errs.append(f"Passage {k}: give 2-6 emphasis words.")
    if not 1 <= len(sel.moments) <= count:
        errs.append(f"Return 1 or {count} passages.")
    return errs


def select_highlights(video: Video, transcript: dict, count: int = config.HIGHLIGHT_COUNT,
                      force: bool = False) -> list[dict]:
    out_path = video.workdir / "highlights.json"
    if out_path.exists() and not force:
        print("  Using the saved highlight choices (highlights.json).")
        return read_json(out_path)["moments"]

    sentences = transcript["sentences"]
    sel, errs = ask_structured(
        "highlights", HIGHLIGHT_SYSTEM, _highlight_request(video, sentences, count), Selection, video.workdir,
        check=lambda r: _highlight_problems(r, sentences, count), what="highlight choices")
    for e in errs:
        print(f"  Note: {e}")

    moments = []
    for m in sel.moments[:count]:
        if not 0 <= m.start_sentence <= m.end_sentence < len(sentences):
            continue
        moments.append({
            "start": sentences[m.start_sentence]["s"],
            "end": sentences[m.end_sentence]["e"],
            "start_sentence": m.start_sentence,
            "end_sentence": m.end_sentence,
            "hook_title": m.hook_title.strip(),
            "cover_words": m.cover_words,
            "emphasis_words": m.emphasis_words,
            "reason": m.reason.strip(),
            "score": max(1, min(10, m.score)),
        })
    write_json(out_path, {"mode": "highlights", "via": ai_mode(), "model": config.CLAUDE_MODEL, "moments": moments})
    return moments
