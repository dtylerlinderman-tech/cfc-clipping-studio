"""SQLite store for the web app: one row per video and one per clip.

The files themselves stay in media/<video>/ as before; this database only tracks
status, progress and the review choices (trims, titles, approve or reject).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import threading
from typing import Any

from . import config

DB_PATH = config.MEDIA_DIR / "studio.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL,           -- YouTube link or file path
    title       TEXT,                    -- the sermon title (given, or the video's own)
    folder      TEXT,                    -- media/<folder>/ once the video is in
    date        TEXT,
    duration    REAL,
    mode        TEXT NOT NULL,           -- clip | sermon | highlights | pack
    status      TEXT NOT NULL,           -- queued, downloading, transcribing, selecting,
                                         -- waiting, cutting, rendering, ready, failed
    progress    REAL,                    -- 0-1 within the current stage, or NULL
    detail      TEXT,                    -- latest progress line
    error       TEXT,
    log         TEXT NOT NULL DEFAULT '',
    ask         TEXT,                    -- JSON while waiting for a pasted Claude reply
    reselect    INTEGER NOT NULL DEFAULT 0,
    sermon      TEXT,                    -- JSON: full-sermon cut, when there is one
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL            -- JSON
);
CREATE TABLE IF NOT EXISTS series (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,           -- e.g. "Hope for Advent"
    cover       TEXT,                    -- file name in media/series/
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clips (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id        INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    n               INTEGER NOT NULL,
    start           REAL NOT NULL,
    "end"           REAL NOT NULL,
    hook_title      TEXT NOT NULL DEFAULT '',
    emphasis_words  TEXT NOT NULL DEFAULT '[]',
    reason          TEXT NOT NULL DEFAULT '',
    score           INTEGER,
    status          TEXT NOT NULL DEFAULT 'pending',   -- pending | approved | rejected
    render          TEXT NOT NULL DEFAULT 'queued',    -- queued | rendering | ready | failed
    file            TEXT,
    version         INTEGER NOT NULL DEFAULT 0,        -- bumps on each render (busts the player cache)
    error           TEXT,
    kind            TEXT NOT NULL DEFAULT 'short'      -- short (vertical clip) | highlight (wide passage)
                                                       -- | pack_reel | pack_long (weekly pack videos)
);
"""

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def conn() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            _conn = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA foreign_keys = ON")
            _conn.execute("PRAGMA journal_mode = WAL")
            _conn.executescript(SCHEMA)
            # Columns added after the first release of the web app.
            cols = {r["name"] for r in _conn.execute("PRAGMA table_info(videos)")}
            if "series_id" not in cols:
                _conn.execute("ALTER TABLE videos ADD COLUMN series_id INTEGER REFERENCES series(id) ON DELETE SET NULL")
            if "thumb" not in cols:  # JSON: the sermon's YouTube thumbnail settings and state
                _conn.execute("ALTER TABLE videos ADD COLUMN thumb TEXT")
            if "custom_name" not in cols:  # a name typed on the video page, shown instead of the passage
                _conn.execute("ALTER TABLE videos ADD COLUMN custom_name TEXT")
            if "pack" not in cols:  # JSON: the weekly pack's quote, carousel, captions and export
                _conn.execute("ALTER TABLE videos ADD COLUMN pack TEXT")
            ccols = {r["name"] for r in _conn.execute("PRAGMA table_info(clips)")}
            if "cover" not in ccols:
                _conn.execute("ALTER TABLE clips ADD COLUMN cover TEXT")  # JSON: the clip's cover
            if "kind" not in ccols:
                _conn.execute("ALTER TABLE clips ADD COLUMN kind TEXT NOT NULL DEFAULT 'short'")
        return _conn


_PASSAGE = re.compile(r"^(?:[1-3]\s)?[A-Z][a-z]+(?:\s(?:of\s)?[A-Z][a-z]+)?\s\d+(?::\d+)?(?:[-–]\d+(?::\d+)?)?$")


def _passage_name(*titles: str) -> str | None:
    """"Advent: Peace | Ephesians 2:11-22 | Christ Fellowship Church" -> "Ephesians 2:11-22"."""
    for t in titles:
        for part in re.split(r"\s*[|:–—]\s+|\s+-\s+", t):
            if _PASSAGE.match(part.strip()):
                return part.strip()
    return next((t.strip() for t in titles if t and t.strip()), None)


def _video(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["ask"] = json.loads(d["ask"]) if d["ask"] else None
    d["sermon"] = json.loads(d["sermon"]) if d["sermon"] else None
    d["thumb"] = json.loads(d["thumb"]) if d.get("thumb") else None
    d["pack"] = json.loads(d["pack"]) if d.get("pack") else None
    # Shown in the Library: the passage preached, when the sermon title or stream title names one.
    d["passage_name"] = _passage_name(((d["sermon"] or {}).get("title") or ""), d["title"] or "")
    d["name"] = (d.get("custom_name") or "").strip() or d["passage_name"]
    return d


def _clip(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["emphasis_words"] = json.loads(d["emphasis_words"] or "[]")
    d["cover"] = json.loads(d["cover"]) if d.get("cover") else None
    return d


def _encode(fields: dict) -> dict:
    out = {}
    for k, v in fields.items():
        out[k] = json.dumps(v, ensure_ascii=False) if k in ("ask", "sermon", "emphasis_words", "thumb", "cover", "pack") and v is not None else v
    return out


# --- videos ------------------------------------------------------------------

def add_video(source: str, mode: str, title: str | None = None, status: str = "queued", **extra: Any) -> int:
    t = now()
    fields = {"source": source, "mode": mode, "title": title, "status": status,
              "created_at": t, "updated_at": t, **_encode(extra)}
    with _lock:
        cur = conn().execute(
            f"INSERT INTO videos ({', '.join(f'"{k}"' for k in fields)}) VALUES ({', '.join('?' * len(fields))})",
            list(fields.values()))
        return cur.lastrowid


def get_video(vid: int) -> dict | None:
    with _lock:
        return _video(conn().execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone())


def list_videos() -> list[dict]:
    with _lock:
        rows = conn().execute("""
            SELECT v.*,
                   (SELECT COUNT(*) FROM clips c WHERE c.video_id = v.id AND c.kind = 'short') AS clip_count,
                   (SELECT COUNT(*) FROM clips c WHERE c.video_id = v.id AND c.kind = 'highlight') AS highlight_count,
                   (SELECT COUNT(*) FROM clips c WHERE c.video_id = v.id AND c.status = 'approved') AS approved_count
            FROM videos v ORDER BY COALESCE(v.date, '') DESC, v.id DESC""").fetchall()
    out = []
    for r in rows:
        d = _video(r)
        d.pop("log", None)
        d["ask"] = bool(d["ask"])  # the prompt itself is only sent with the one video
        out.append(d)
    return out


def update_video(vid: int, **fields: Any) -> None:
    if not fields:
        return
    fields = {**_encode(fields), "updated_at": now()}
    with _lock:
        conn().execute(f"UPDATE videos SET {', '.join(f'"{k}" = ?' for k in fields)} WHERE id = ?",
                       [*fields.values(), vid])


def append_log(vid: int, line: str, keep: int = 400) -> None:
    with _lock:
        row = conn().execute("SELECT log FROM videos WHERE id = ?", (vid,)).fetchone()
        if row is None:
            return
        lines = (row["log"].splitlines() + [line])[-keep:]
        conn().execute("UPDATE videos SET log = ?, detail = ?, updated_at = ? WHERE id = ?",
                       ("\n".join(lines), line.strip(), now(), vid))


def delete_video(vid: int) -> None:
    with _lock:
        conn().execute("DELETE FROM videos WHERE id = ?", (vid,))


def video_by_folder(folder: str) -> dict | None:
    with _lock:
        return _video(conn().execute("SELECT * FROM videos WHERE folder = ?", (folder,)).fetchone())


# --- clips ---------------------------------------------------------------------

def replace_clips(vid: int, clips: list[dict], kind: str = "short") -> None:
    """Replace this video's clips of one kind; the other kind is left alone."""
    with _lock:
        c = conn()
        c.execute("BEGIN")
        c.execute("DELETE FROM clips WHERE video_id = ? AND kind = ?", (vid, kind))
        for clip in clips:
            fields = {"video_id": vid, "kind": kind, **_encode({k: clip[k] for k in (
                "n", "start", "end", "hook_title", "emphasis_words", "reason", "score",
                "status", "render", "file", "version", "cover") if k in clip})}
            c.execute(f"INSERT INTO clips ({', '.join(f'"{k}"' for k in fields)}) VALUES ({', '.join('?' * len(fields))})",
                      list(fields.values()))
        c.execute("COMMIT")


def clips_for(vid: int, kind: str | None = None) -> list[dict]:
    with _lock:
        if kind:
            rows = conn().execute("SELECT * FROM clips WHERE video_id = ? AND kind = ? ORDER BY n", (vid, kind))
        else:
            rows = conn().execute("SELECT * FROM clips WHERE video_id = ? ORDER BY kind DESC, n", (vid,))
        return [_clip(r) for r in rows.fetchall()]


def get_clip(cid: int) -> dict | None:
    with _lock:
        r = conn().execute("SELECT * FROM clips WHERE id = ?", (cid,)).fetchone()
    return _clip(r) if r else None


def update_clip(cid: int, **fields: Any) -> None:
    if not fields:
        return
    fields = _encode(fields)
    with _lock:
        conn().execute(f"UPDATE clips SET {', '.join(f'"{k}" = ?' for k in fields)} WHERE id = ?",
                       [*fields.values(), cid])


def clips_to_render() -> list[dict]:
    with _lock:
        return [_clip(r) for r in conn().execute(
            "SELECT * FROM clips WHERE render IN ('queued', 'rendering')").fetchall()]


# --- sermon series (the series cover image is used for thumbnails) ---------------

def add_series(name: str) -> int:
    with _lock:
        return conn().execute("INSERT INTO series (name, created_at) VALUES (?, ?)", (name, now())).lastrowid


def get_series(sid: int) -> dict | None:
    with _lock:
        r = conn().execute("SELECT * FROM series WHERE id = ?", (sid,)).fetchone()
    return dict(r) if r else None


def list_series() -> list[dict]:
    """Newest first, with how many videos use each one."""
    with _lock:
        rows = conn().execute("""
            SELECT s.*, (SELECT COUNT(*) FROM videos v WHERE v.series_id = s.id) AS video_count
            FROM series s ORDER BY s.id DESC""").fetchall()
    return [dict(r) for r in rows]


def update_series(sid: int, **fields: Any) -> None:
    if fields:
        with _lock:
            conn().execute(f"UPDATE series SET {', '.join(f'"{k}" = ?' for k in fields)} WHERE id = ?",
                           [*fields.values(), sid])


def current_series_id() -> int | None:
    """The series a new video most likely belongs to: the one last week's video used,
    or else the newest series."""
    with _lock:
        r = conn().execute("SELECT series_id FROM videos WHERE series_id IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        if r:
            return r["series_id"]
        r = conn().execute("SELECT id FROM series ORDER BY id DESC LIMIT 1").fetchone()
    return r["id"] if r else None


# --- app settings (the brand kit) ----------------------------------------------------

def get_setting(key: str):
    with _lock:
        r = conn().execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(r["value"]) if r else None


def set_setting(key: str, value) -> None:
    with _lock:
        conn().execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                       "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                       (key, json.dumps(value, ensure_ascii=False)))
