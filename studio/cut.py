"""Stage 4: turn the chosen moments into exact, clean cut points.

- Snap each moment to whole sentences.
- Keep every clip out of the music: drop sentences inside a music section and keep
  the longest clean run that is left.
- Trim from the end if a clip runs long; drop it if it ends up too short.
- Start and end in the pause between sentences, so no word is clipped.
"""

from __future__ import annotations

from . import config

FILLERS = {"um", "uh", "umm", "uhh", "er", "erm", "hmm"}


def _sentence_range(m: dict, sentences: list[dict]) -> tuple[int, int] | None:
    if "start_sentence" in m and "end_sentence" in m:
        return int(m["start_sentence"]), int(m["end_sentence"])
    inside = [s["i"] for s in sentences if s["e"] > m["start"] + 0.2 and s["s"] < m["end"] - 0.2]
    return (inside[0], inside[-1]) if inside else None


def _in_music(s: dict, music: list[list[float]]) -> bool:
    return s["music"] or any(s["s"] < me and s["e"] > ms for ms, me in music)


def clean_cuts(moments: list[dict], transcript: dict,
               min_s: float = config.CLIP_MIN_SECONDS, max_s: float = config.CLIP_MAX_SECONDS) -> list[dict]:
    sentences, words, music = transcript["sentences"], transcript["words"], transcript["music"]
    clips: list[dict] = []
    for m in sorted(moments, key=lambda m: -m.get("score", 0)):
        label = f"\"{m.get('hook_title', 'clip')}\""
        rng = _sentence_range(m, sentences)
        if rng is None:
            print(f"  Skipped {label}: no speech in that range.")
            continue
        a, b = max(0, rng[0]), min(len(sentences) - 1, rng[1])

        # Longest run of sentences with no music in it.
        best, run_start = None, None
        for i in range(a, b + 2):
            clean = i <= b and not _in_music(sentences[i], music)
            if clean and run_start is None:
                run_start = i
            if not clean and run_start is not None:
                if best is None or (i - 1 - run_start) > (best[1] - best[0]):
                    best = (run_start, i - 1)
                run_start = None
        if best is None:
            print(f"  Skipped {label}: it is all inside a music section.")
            continue
        if best != (a, b):
            print(f"  Trimmed {label} to stay out of the music.")
        a, b = best

        while b > a and sentences[b]["e"] - sentences[a]["s"] > max_s + 2:
            b -= 1
        duration = sentences[b]["e"] - sentences[a]["s"]
        if duration < min_s - 5:
            print(f"  Skipped {label}: only {duration:.0f}s once cleaned up.")
            continue

        w0, w1 = sentences[a]["w0"], sentences[b]["w1"]
        start, end = pad_into_silence(words, w0, w1)

        if any(min(end, c["end"]) - max(start, c["start"]) > 0.5 * (end - start) for c in clips):
            print(f"  Skipped {label}: it repeats a stronger clip.")
            continue

        clips.append({
            **{k: m[k] for k in ("hook_title", "emphasis_words", "reason", "score") if k in m},
            "cover": {"ideas": list(m.get("cover_words") or [])[:3]},
            "start": round(start, 2),
            "end": round(end, 2),
            "start_sentence": a,
            "end_sentence": b,
            "words": [w for w in words[w0: w1 + 1]],
        })
    # Number clips in the order they happen in the sermon.
    clips.sort(key=lambda c: c["start"])
    for n, c in enumerate(clips, 1):
        c["n"] = n
    return clips


def pad_into_silence(words: list[dict], w0: int, w1: int) -> tuple[float, float]:
    """Cut points in the pauses around words w0..w1, so no word is clipped."""
    gap_before = words[w0]["s"] - (words[w0 - 1]["e"] if w0 > 0 else 0.0)
    gap_after = (words[w1 + 1]["s"] if w1 + 1 < len(words) else words[w1]["e"] + 1.0) - words[w1]["e"]
    start = max(0.0, words[w0]["s"] - min(0.3, gap_before / 2))
    end = words[w1]["e"] + min(0.5, gap_after / 2)
    return round(start, 2), round(end, 2)


def word_span(words: list[dict], start: float, end: float) -> tuple[int, int] | None:
    """Indexes of the first and last whole word between start and end."""
    inside = [i for i, w in enumerate(words) if w["s"] >= start - 0.05 and w["e"] <= end + 0.05]
    return (inside[0], inside[-1]) if inside else None


def music_overlap(start: float, end: float, music: list[list[float]], tolerance: float = 0.5) -> list[list[float]]:
    """Music sections that overlap start..end by more than `tolerance` seconds."""
    return [m for m in music if min(end, m[1]) - max(start, m[0]) > tolerance]


def caption_words(words: list[dict]) -> list[dict]:
    """Words to show on screen: filler words (um, uh) are left out of the captions."""
    return [w for w in words if w["w"].lower().strip(".,!?;:\"'") not in FILLERS]
