"""Installer helper, run with the app's own Python: fonts, models and the app icon.

    python setup_assets.py --app <installed app folder> --icons <folder for icon files> [--no-models]

- The CFC fonts (Quincy CF Bold, Circular Std Medium) are licensed, so they aren't in
  the repository. They come from the church website, which serves the same files to
  every visitor. Without them the app falls back to stand-in fonts.
- The speech model (Whisper) and the speaker cut-out model are downloaded now, so the
  first sermon doesn't stop to fetch them.
- icon.png / icon.ico for the shortcut and the Mac app.
"""

from __future__ import annotations

import argparse
import os
import sys
import urllib.request
from pathlib import Path

FONTS_URL = "https://storage1.snappages.site/HKB6B6/assets/files/"
FONTS = ["QuincyCF-Bold.woff", "CircularStd-Medium.otf"]


def get_fonts(app: Path) -> None:
    folder = app / "fonts"
    folder.mkdir(exist_ok=True)
    for name in FONTS:
        dest = folder / name
        if dest.exists() and dest.stat().st_size > 1000:
            continue
        try:
            req = urllib.request.Request(FONTS_URL + name, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            if len(data) < 1000:
                raise OSError("the file came back empty")
            dest.write_bytes(data)
            print(f"  Font: {name}")
        except OSError as e:
            print(f"  Couldn't get the font {name} ({e}). Stand-in fonts will be used; "
                  "you can upload it later in the Brand kit.")


def get_models(app: Path) -> None:
    model = "small.en"
    env = app / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("WHISPER_MODEL="):
                model = line.split("=", 1)[1].strip() or model
    print(f"  Speech model ({model})...")
    from faster_whisper import download_model
    download_model(model)
    print("  Speaker cut-out model...")
    from rembg import new_session
    new_session("u2net_human_seg")


def make_icons(app: Path, out: Path) -> None:
    from PIL import Image, ImageDraw
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, size - 1, size - 1), radius=112, fill=(1, 52, 64, 255))
    cross = Image.open(app / "brand" / "CFC-Cross_OneColor-White.png").convert("RGBA")
    cross.thumbnail((int(size * 0.62), int(size * 0.62)), Image.LANCZOS)
    img.alpha_composite(cross, ((size - cross.width) // 2, (size - cross.height) // 2))
    img.save(out / "icon.png")
    img.save(out / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--app", required=True, type=Path)
    p.add_argument("--icons", required=True, type=Path)
    p.add_argument("--no-models", action="store_true")
    args = p.parse_args()
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("NUMBA_CACHE_DIR", str(args.icons / "cache" / "numba"))  # same folder as the app uses
    get_fonts(args.app)
    make_icons(args.app, args.icons)
    if not args.no_models:
        try:
            get_models(args.app)
        except Exception as e:  # noqa: BLE001 - the app fetches them on first use anyway
            print(f"  Couldn't download the models now ({e}). They'll download the first time they're needed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
