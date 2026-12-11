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

# Clip selection. The build plan calls for the Sonnet tier.
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")

# How to ask Claude: "api" (API key), "paste" (copy a prompt into your own Claude
# chat at claude.ai) or "auto" (the API when a key or `ant auth login` is set up).
AI_MODE = os.getenv("AI_MODE", "auto").strip().lower()

# Caption look for Phase 1 (the brand kit replaces this in Phase 3).
CAPTION_FONT = os.getenv("CAPTION_FONT", "Arial")

# "Clip this" mode limits, in seconds.
CLIP_MIN_SECONDS = 30
CLIP_MAX_SECONDS = 90

# Follow the speaker's face when cropping to 9:16 (off: always crop the centre).
FACE_TRACK = os.getenv("FACE_TRACK", "on").strip().lower() not in ("off", "0", "false", "no")

# Output size for vertical clips.
VERTICAL_W, VERTICAL_H = 1080, 1920
