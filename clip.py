"""CFC Clipping Studio, Phase 1: turn a sermon into vertical captioned clips.

    python clip.py <youtube-link-or-video-file>

Every stage saves its work in media/<date>_<title>/, so running the same command
again skips what is already done.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from studio import config
from studio.util import StudioError, fmt_time, read_json, require_ffmpeg


def main() -> int:
    p = argparse.ArgumentParser(description="Turn a sermon into 3-5 vertical captioned clips.")
    p.add_argument("source", help="YouTube link or path to a video file")
    p.add_argument("--mode", choices=["clip", "sermon"], default="clip",
                   help="clip: 3-5 vertical clips (default). sermon: cut the whole sermon out of a full service")
    p.add_argument("--start", help="Sermon mode: where the sermon starts (h:mm:ss), to skip Claude")
    p.add_argument("--end", help="Sermon mode: where the sermon ends (h:mm:ss), to skip Claude")
    p.add_argument("--title", help="Sermon title to use in file names (default: the video's title)")
    p.add_argument("--count", type=int, default=5, help="How many clips to ask for, 3-5 (default 5)")
    p.add_argument("--moments", type=Path, help="Use clip choices from this JSON file instead of asking Claude")
    p.add_argument("--reselect", action="store_true", help="Ask Claude to choose clips again")
    p.add_argument("--retranscribe", action="store_true", help="Transcribe again even if a transcript is saved")
    p.add_argument("--no-render", action="store_true", help="Stop after choosing clips (no video files)")
    args = p.parse_args()

    # Never crash on a character the terminal can't show (e.g. a ♪ in a transcript).
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
    began = time.time()
    try:
        require_ffmpeg()
        from studio.cut import clean_cuts
        from studio.ingest import ingest
        from studio.transcribe import transcribe

        print("1/5 Getting the video")
        video = ingest(args.source, args.title)
        print(f"  \"{video.title}\", {fmt_time(video.duration)} long")

        print("2/5 Transcribing")
        transcript = transcribe(video, force=args.retranscribe)

        if args.mode == "sermon":
            return _sermon_mode(video, transcript, args, began)

        print("3/5 Choosing moments")
        if args.moments:
            moments = read_json(args.moments)
            moments = moments["moments"] if isinstance(moments, dict) else moments
            print(f"  Using {len(moments)} moments from {args.moments}")
        else:
            from studio.selection import select_moments
            moments = select_moments(video, transcript, count=max(3, min(5, args.count)), force=args.reselect)

        print("4/5 Cleaning up the cuts")
        clips = clean_cuts(moments, transcript)
        if not clips:
            raise StudioError("No usable clips were found. Try --reselect, or check the transcript.")
        for c in clips:
            print(f"  {c['n']}. {fmt_time(c['start'])}-{fmt_time(c['end'])} "
                  f"({c['end'] - c['start']:.0f}s) score {c.get('score', '-')}: {c.get('hook_title', '')}")

        if args.no_render:
            return 0

        print("5/5 Rendering")
        from studio.render import render_clips
        outputs = render_clips(video, clips)
    except StudioError as e:
        print(f"\nStopped: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130

    print(f"\nDone in {fmt_time(time.time() - began)}. {len(outputs)} clips saved in:")
    print(f"  {outputs[0].parent}")
    for o in outputs:
        print(f"  - {o.name}")
    return 0


def _sermon_mode(video, transcript, args, began: float) -> int:
    from studio.sermon import find_sermon, render_sermon

    print("3/5 Finding the sermon")
    bounds = find_sermon(video, transcript, args.start, args.end, force=args.reselect)
    print(f"  Sermon runs {fmt_time(bounds['start'])} to {fmt_time(bounds['end'])} "
          f"({fmt_time(bounds['end'] - bounds['start'])})")
    s, e = transcript["sentences"][bounds["start_sentence"]], transcript["sentences"][bounds["end_sentence"]]
    print(f"  Starts: \"{s['text'][:80]}\"")
    print(f"  Ends:   \"{e['text'][-80:]}\"")
    if args.no_render:
        return 0

    print("5/5 Rendering the sermon")
    out = render_sermon(video, transcript, bounds)
    print(f"\nDone in {fmt_time(time.time() - began)}. Saved in:\n  {out.parent}")
    for f in sorted(out.parent.iterdir()):
        print(f"  - {f.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
