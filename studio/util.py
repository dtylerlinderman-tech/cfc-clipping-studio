"""Small helpers shared by the pipeline stages."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

from . import config  # noqa: F401  puts the installer's own ffmpeg (tools/ffmpeg) on PATH


class StudioError(RuntimeError):
    """A problem the user can act on; printed without a traceback."""


def slugify(text: str, max_len: int = 40) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:max_len].rstrip("-") or "untitled"


def require_ffmpeg() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise StudioError(
                f"{tool} was not found. Run the Clipping Studio installer again, which puts a copy "
                "in place (or install ffmpeg yourself: Mac `brew install ffmpeg`, Windows `winget install ffmpeg`)."
            )


def run(cmd: list[str], cwd: Path | None = None) -> str:
    """Run a command; raise StudioError with the tail of stderr if it fails."""
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise StudioError(f"Command failed: {cmd[0]}\n{tail}")
    return proc.stdout


def run_ffmpeg(cmd: list[str], duration: float, cwd: Path | None = None) -> None:
    """Run an ffmpeg command, reporting how far along it is to the web progress bar."""
    from . import progress
    if not progress.active():
        run(cmd, cwd)
        return
    cmd = cmd[:1] + ["-progress", "pipe:1", "-nostats"] + cmd[1:]
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace")
    import threading
    err: list[str] = []
    t = threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True)
    t.start()
    for line in proc.stdout:
        if line.startswith("out_time_us=") and duration > 0:
            try:
                progress.update(int(line.split("=", 1)[1]) / 1e6 / duration)
            except ValueError:
                pass
    proc.wait()
    t.join(timeout=5)
    if proc.returncode != 0:
        tail = "".join(err[-15:]).strip()
        raise StudioError(f"Command failed: {cmd[0]}\n{tail}")


def probe_duration(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)])
    return float(json.loads(out)["format"]["duration"])


def probe_video_size(path: Path) -> tuple[int, int]:
    out = run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", str(path),
    ])
    stream = json.loads(out)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def fmt_time(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
