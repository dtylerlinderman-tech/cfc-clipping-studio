"""Settings for Clipping Studio. Values come from the environment or a local .env file."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# The version people see in the app's footer (bump it with each release).
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip() if (ROOT / "VERSION").exists() else "dev"
# Where the Update button gets new versions (the main branch of this GitHub repository).
UPDATE_REPO = os.getenv("CLIPPING_UPDATE_REPO", "dtylerlinderman-tech/cfc-clipping-studio")

# An installed copy (from the Windows or Mac installer) keeps its own ffmpeg in
# ../tools/ffmpeg; put it first on PATH so it's found ahead of any other copy.
_TOOLS_FFMPEG = ROOT.parent / "tools" / "ffmpeg"
if _TOOLS_FFMPEG.is_dir():
    os.environ["PATH"] = str(_TOOLS_FFMPEG) + os.pathsep + os.environ.get("PATH", "")
# The speaker cut-out (rembg -> pymatting) compiles with numba and caches the result
# next to the package by default; keep that cache in a short, writable folder.
if (ROOT.parent / "tools").is_dir():
    os.environ.setdefault("NUMBA_CACHE_DIR", str(ROOT.parent / "cache" / "numba"))

# Where downloaded sermons, transcripts and rendered clips are kept. The installer
# sets this to a "Clipping Studio" folder in the user's home folder.
MEDIA_DIR = Path(os.path.expanduser(os.getenv("CLIPPING_MEDIA_DIR", str(ROOT / "media"))))

# Transcription (faster-whisper). "small.en" is a good balance of speed and
# accuracy on a laptop; "medium.en" is more accurate and about twice as slow.
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small.en")
# "auto" uses an NVIDIA GPU when its CUDA libraries work and falls back to the CPU
# otherwise; "cpu" or "cuda" forces one.
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "auto").strip().lower() or "auto"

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
# In paste mode, the chat to paste into: claude, chatgpt, gemini or other. The page
# can change it; this is only the starting choice.
CHAT_APP = os.getenv("CHAT_APP", "claude").strip().lower()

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
