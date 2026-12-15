"""Stage 1: get the sermon video onto disk, from a YouTube link or a local file."""

from __future__ import annotations

import datetime as dt
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

from . import config, progress
from .util import StudioError, probe_duration, read_json, slugify, write_json


@dataclass
class Video:
    video_id: str      # folder name, e.g. 2026-12-07_walking-in-faith
    title: str
    date: str          # YYYY-MM-DD (service date when known)
    source: str        # the link or original file path
    duration: float
    path: str          # local video file

    @property
    def workdir(self) -> Path:
        return config.MEDIA_DIR / self.video_id


def _is_url(source: str) -> bool:
    return source.startswith(("http://", "https://", "www.", "youtube.com", "youtu.be"))


def _save(video: Video) -> Video:
    write_json(video.workdir / "video.json", asdict(video))
    return video


def _find_existing(source: str) -> Video | None:
    """Re-use an earlier download of the same link or file."""
    if not config.MEDIA_DIR.exists():
        return None
    for meta in config.MEDIA_DIR.glob("*/video.json"):
        data = read_json(meta)
        if data.get("source") == source and (Path(data.get("path", "")).exists() or _is_url(source)):
            return ensure_source(Video(**data))  # a deleted download is fetched again into the same folder
    return None


def ingest(source: str, title: str | None = None) -> Video:
    if not _is_url(source):
        source = str(Path(source).expanduser().resolve())
    existing = _find_existing(source)
    if existing:
        print(f"  Using the copy saved earlier: {existing.path}")
        if title and title != existing.title:
            existing.title = title
            _save(existing)
        return existing
    if _is_url(source):
        return _download(source, title)
    return _import_file(Path(source), title)


def _import_file(src: Path, title: str | None) -> Video:
    if not src.exists():
        raise StudioError(f"File not found: {src}")
    date = dt.date.fromtimestamp(src.stat().st_mtime).isoformat()
    title = title or src.stem
    video_id = f"{date}_{slugify(title)}"
    workdir = config.MEDIA_DIR / video_id
    workdir.mkdir(parents=True, exist_ok=True)
    dest = workdir / f"source{src.suffix.lower()}"
    if not dest.exists():
        print(f"  Copying {src.name} into the media folder...")
        shutil.copy2(src, dest)
    return _save(Video(video_id, title, date, str(src), probe_duration(dest), str(dest)))


def _report_download(d: dict) -> None:
    total = d.get("total_bytes") or d.get("total_bytes_estimate")
    if d.get("status") == "downloading" and total:
        progress.update(d.get("downloaded_bytes", 0) / total)


def _download(url: str, title: str | None, workdir: Path | None = None) -> Video:
    try:
        import yt_dlp
    except ImportError as e:  # pragma: no cover
        raise StudioError("yt-dlp is not installed. Run the Clipping Studio installer again.") from e

    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
        try:
            info = ydl.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as e:
            raise StudioError(f"Could not open that link: {e}") from e
    if info.get("is_live"):
        raise StudioError("That stream is still live. Try again once the livestream has ended.")

    title = title or info.get("title") or "sermon"
    upload = info.get("release_date") or info.get("upload_date")
    date = dt.datetime.strptime(upload, "%Y%m%d").date().isoformat() if upload else dt.date.today().isoformat()
    workdir = workdir or config.MEDIA_DIR / f"{date}_{slugify(title)}"
    video_id = workdir.name
    workdir.mkdir(parents=True, exist_ok=True)

    opts = {
        "outtmpl": str(workdir / "source.%(ext)s"),
        # Best video up to 1080p (higher only adds download time for a 9:16 crop), plus best audio.
        "format": "bv*+ba/b",
        "format_sort": ["res:1080", "ext:mp4:m4a"],
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noprogress": progress.active(),  # the web app shows its own progress bar
        "progress_hooks": [_report_download],
    }
    print(f"  Downloading \"{title}\"...")
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])
    files = sorted(workdir.glob("source.*"))
    if not files:
        raise StudioError("The download finished but no video file was saved.")
    path = files[0]
    return _save(Video(video_id, title, date, url, probe_duration(path), str(path)))


# --- keeping disk space down ---------------------------------------------------------
# A YouTube download is only needed while the clips, sermon and covers are being made.
# Once they are done it is deleted; an edit made later downloads it again.

def can_drop(video: Video) -> bool:
    """Only a YouTube download can be got back; an uploaded file is kept."""
    return _is_url(video.source)


def drop_source(video: Video) -> bool:
    """Delete the downloaded video to save space. Returns True if a file was deleted."""
    p = Path(video.path)
    if not can_drop(video) or not p.exists():
        return False
    size = p.stat().st_size
    try:
        p.unlink()
    except OSError:  # still open (e.g. playing in the browser); tried again next time
        return False
    print(f"  Deleted the downloaded video to save space ({size / 1e9:.1f} GB). It is downloaded again if needed.")
    return True


def ensure_source(video: Video) -> Video:
    """Make sure the video file is on disk, downloading it again if it was deleted."""
    if Path(video.path).exists():
        return video
    if not can_drop(video):
        raise StudioError(f"The original video file is missing: {video.path}")
    print("  The original video was deleted to save space; downloading it again...")
    try:
        again = _download(video.source, video.title, video.workdir)
    except StudioError:
        raise
    except Exception as e:
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e))  # yt-dlp colours its errors
        if "not a bot" in msg or "Sign in" in msg:
            raise StudioError("This needs the original video, which was deleted to save space, and YouTube "
                              "won't let the app download it again right now (it asks to confirm it isn't a bot). "
                              "Try again later.") from e
        raise StudioError(f"Couldn't download the original video again: {msg}") from e
    video.path = again.path
    return _save(video)
