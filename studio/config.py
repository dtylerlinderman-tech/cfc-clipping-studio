"""Settings for Clipping Studio. Values come from the environment or a local .env file."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# Where downloaded sermons, transcripts and rendered clips are kept.
MEDIA_DIR = Path(os.getenv("CLIPPING_MEDIA_DIR", ROOT / "media"))

# Transcription (faster-whisper). "small.en" is a good balance of speed and
# accuracy on a laptop; "medium.en" is more accurate and about twice as slow.
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small.en")

# Skip this many minutes at the start of a full service before transcribing: the
# sermon has started 26-38 minutes in on recent services. Set 0 to transcribe it all.
SKIP_INTRO_MINUTES = int(os.getenv("SKIP_INTRO_MINUTES", "20"))
# Only recordings at least this long count as a full service.
FULL_SERVICE_MINUTES = 60

# Clip selection. The build plan calls for the Sonnet tier.
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")

# How to ask Claude: "api" (API key), "paste" (copy a prompt into your own Claude
# chat at claude.ai) or "auto" (the API when a key or `ant auth login` is set up).
AI_MODE = os.getenv("AI_MODE", "auto").strip().lower()

# "Clip this" mode limits, in seconds.
CLIP_MIN_SECONDS = 30
CLIP_MAX_SECONDS = 90

# "Mine for highlights" limits: at most this many wide passages, each this long.
HIGHLIGHT_MIN_SECONDS = 240
HIGHLIGHT_MAX_SECONDS = 480
HIGHLIGHT_COUNT = 2

# Follow the speaker's face when cropping to 9:16 (off: always crop the centre).
FACE_TRACK = os.getenv("FACE_TRACK", "on").strip().lower() not in ("off", "0", "false", "no")

# Output size for vertical clips.
VERTICAL_W, VERTICAL_H = 1080, 1920
# Output size for wide highlights (YouTube and Facebook).
WIDE_W, WIDE_H = 1920, 1080
