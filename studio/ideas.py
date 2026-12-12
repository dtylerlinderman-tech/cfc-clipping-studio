"""Ideas for the words on a sermon's YouTube thumbnail and on each clip's cover.

Shown as buttons under "Words on it" on the Review screen; a click fills the box.
Where they come from, best first:
1. Claude's suggestions, asked for with the sermon's start and end (thumbnail_words) and
   with each clip (cover_words). Videos processed before this was added have none.
2. The titles Claude gave the sermon and its clips.
3. For the sermon only, when there are few ideas: phrases the preacher repeats, since the
   big idea of a sermon is usually said several times.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .util import read_json

STOP = set("""a an the and or but so of to in on at for from with by as is are was were be been am it its
it's this that these those i i'm me my we we're our us you you're your he him his she her they them
their there here what which who whom how why when where if then than just like really very not no do
does did don't can can't will would should could gonna wanna kind sort okay ok yeah oh um uh amen right
well know think get got go going say said see let let's all one up out about into over because have
has had more some any he's she's that's there's what's they're they've we've i've you've
saying talking way thing things stuff something""".split())

_transcripts: dict[str, tuple[float, dict]] = {}


def _transcript(workdir: Path) -> dict | None:
    path = workdir / "transcript.json"
    if not path.exists():
        return None
    key, mtime = str(path), path.stat().st_mtime
    if key not in _transcripts or _transcripts[key][0] != mtime:
        _transcripts[key] = (mtime, read_json(path))
    return _transcripts[key][1]


def repeated_phrases(words: list[dict], limit: int = 3) -> list[str]:
    """Phrases of 3-6 words said at least twice, longest and most repeated first."""
    norm = [re.sub(r"[^a-z']", "", w["w"].lower()) for w in words]
    raw = [w["w"] for w in words]
    counts: Counter = Counter()
    first: dict[str, int] = {}
    for n in range(3, 7):
        for i in range(len(norm) - n + 1):
            g = norm[i:i + n]
            if not all(g) or g[0] in STOP or g[-1] in STOP or sum(x not in STOP for x in g) < 2:
                continue
            if any(raw[j][-1] in ".?!," for j in range(i, i + n - 1)):  # don't run across sentences
                continue
            k = " ".join(g)
            counts[k] += 1
            first.setdefault(k, i)
    ranked = sorted(((c * len(k.split()) ** 1.5, k) for k, c in counts.items() if c >= 2), reverse=True)
    out: list[str] = []
    for _, k in ranked:
        if any(k in o or o in k for o in out):
            continue
        out.append(k)
        if len(out) == limit:
            break
    return [_tidy(" ".join(raw[first[k]: first[k] + len(k.split())])) for k in out]


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" .,;:!\"'")
    return text[:1].upper() + text[1:] if text else text


def _unique(items: list[str], skip: list[str], limit: int) -> list[str]:
    seen = {" ".join(s.lower().split()) for s in skip}
    out = []
    for x in items:
        x = _tidy(x or "")
        key = " ".join(x.lower().split())
        if not x or key in seen or len(x) > 60 or len(x.split()) > 9:
            continue
        seen.add(key)
        out.append(x)
        if len(out) == limit:
            break
    return out


def thumb_ideas(v: dict, clips: list[dict], workdir: Path, current: list[str]) -> list[list[str]]:
    """Up to 6 ideas for the sermon thumbnail, each already split into lines."""
    from .thumbnails import split_title
    s = v.get("sermon") or {}
    title = (s.get("title") or "").split("|")[0].strip()
    items = list(s.get("thumbnail_words") or [])
    items += [title.split(":", 1)[1] if ":" in title else title]
    items += [c["hook_title"] for c in sorted(clips, key=lambda c: -(c.get("score") or 0))
              if c.get("status") != "rejected"]
    t = _transcript(workdir)
    if t and s.get("start") is not None and len(_unique(items, [" ".join(current)], 6)) < 3:
        items += repeated_phrases([w for w in t["words"] if s["start"] <= w["s"] <= s["end"]])
    return [split_title(x) for x in _unique(items, [" ".join(current)], 6)]


def cover_ideas(c: dict, workdir: Path, current: list[str]) -> list[list[str]]:
    """Up to 4 ideas for a clip's cover, each already split into lines."""
    from .thumbnails import split_title
    # Repeats inside one short clip are mostly filler ("he's not saying"), so clips get
    # Claude's words and the hook title only.
    items = list((c.get("cover") or {}).get("ideas") or []) + [c.get("hook_title") or ""]
    return [split_title(x) for x in _unique(items, [" ".join(current)], 4)]
