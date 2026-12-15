"""CFC Clipping Studio, the web app.

    python app.py

Opens http://localhost:8765 in your browser. Leave this window open while you work;
close it (or press Ctrl+C) to stop the app. Started a second time, it just opens the
browser at the copy that's already running. Anything unfinished picks up again the
next time it starts.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser

PORT = 8765


def _already_running(port: int) -> bool:
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info", timeout=2) as r:
            return "ai_mode" in json.loads(r.read())
    except (OSError, ValueError):
        return False


def main() -> int:
    p = argparse.ArgumentParser(description="Start the Clipping Studio web app.")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--no-browser", action="store_true", help="Don't open the browser")
    args = p.parse_args()
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")

    url = f"http://localhost:{args.port}"
    os.environ["CLIPPING_PORT"] = str(args.port)  # so the Update button reopens it on the same port
    if _already_running(args.port):
        # Opened twice (say, the shortcut clicked again): just show the one that's running.
        print(f"Clipping Studio is already running at {url}; opening it.")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    from studio.util import StudioError, require_ffmpeg
    try:
        require_ffmpeg()
    except StudioError as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1

    import uvicorn
    print(f"Clipping Studio is running at {url}  (press Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    # Only this computer can reach the app (127.0.0.1), never the rest of the network.
    uvicorn.run("studio.web:app", host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
