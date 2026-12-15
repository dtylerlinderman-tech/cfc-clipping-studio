"""Updating an installed copy from GitHub, from the app's own Update button.

The newest version is whatever VERSION says on the repository's main branch, so a
release is still just "bump VERSION and push". Updating downloads that branch as a
ZIP, starts its installer in a window of its own, and stops this app: the installer
waits for it to close (so no package file is in use), updates everything and starts
the app again. Anything that was in progress picks up again when it's back.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import config

_TIMEOUT = 15
_cache: dict = {"at": 0.0, "latest": None}


def _parse(v: str | None) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in (v or "").strip().split("."))
    except ValueError:
        return ()


def installed() -> bool:
    """True for a copy the installer put in place (it has the tools folder next to it)."""
    return (config.ROOT.parent / "tools").is_dir()


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "CFC-Clipping-Studio"})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
        return r.read()


def latest(max_age: float = 3600) -> str | None:
    """The newest version on GitHub, checked at most once an hour; None if offline."""
    if time.time() - _cache["at"] < max_age:
        return _cache["latest"]
    try:
        url = f"https://raw.githubusercontent.com/{config.UPDATE_REPO}/main/VERSION?t={int(time.time())}"
        value = _get(url).decode("utf-8").strip()
        _cache["latest"] = value if _parse(value) else None
    except OSError:
        _cache["latest"] = None
    _cache["at"] = time.time()
    return _cache["latest"]


def status(force: bool = False) -> dict:
    new = latest(0 if force else 3600)
    newer = bool(new) and _parse(new) > _parse(config.VERSION)
    return {"current": config.VERSION, "latest": new, "available": newer, "can_update": installed()}


def start() -> None:
    """Download the newest version, start its installer and stop this app."""
    if not installed():
        raise RuntimeError("This copy wasn't set up by the installer; update it with git pull instead.")
    work = Path(tempfile.mkdtemp(prefix="clipping-update-"))
    zip_path = work / "app.zip"
    zip_path.write_bytes(_get(f"https://github.com/{config.UPDATE_REPO}/archive/refs/heads/main.zip"))
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(work)
    src = next((p for p in work.iterdir() if p.is_dir() and (p / "installer").is_dir()), None)
    if src is None:
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError("The download didn't contain the installer.")

    install_dir, library = str(config.ROOT.parent), str(config.MEDIA_DIR)
    pid = str(os.getpid())
    if sys.platform == "win32":
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(src / "installer" / "install.ps1"), "-InstallDir", install_dir, "-LibraryDir", library,
             "-WaitPid", pid, "-Update", "-Port", os.environ.get("CLIPPING_PORT", "8765")],
            creationflags=subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP,
            close_fds=True)
    else:
        # A small script opened in Terminal, so there's a window showing the progress.
        script = work / "update.command"
        script.write_text(
            "#!/bin/bash\n"
            f"export CLIPPING_INSTALL_DIR={json.dumps(install_dir)}\n"
            f"export CLIPPING_LIBRARY_DIR={json.dumps(library)}\n"
            f"bash {json.dumps(str(src / 'installer' / 'install.sh'))} --wait-pid {pid} --update\n",
            encoding="utf-8")
        script.chmod(0o755)
        subprocess.Popen(["open", "-a", "Terminal", str(script)], start_new_session=True)

    # Give the page a moment to hear back, then stop so the installer can replace files.
    threading.Timer(1.5, lambda: os._exit(0)).start()
