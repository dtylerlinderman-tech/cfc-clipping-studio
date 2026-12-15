#!/bin/bash
# CFC Clipping Studio installer for macOS.
#
# Started by "Install on Mac.command". Installs (or updates) the app for the current
# user only: no administrator password, nothing is added to the system.
#
#   App:      ~/Library/Application Support/CFC Clipping Studio   (code, Python, ffmpeg)
#   Library:  ~/Clipping Studio                                    (videos, clips, packs)
#   Shortcut: ~/Applications/Clipping Studio.app, plus one on the Desktop
#
# Running it again updates the app and keeps the library and settings.
#
# Options (for testing): --no-shortcuts  --no-models  --no-start
# Environment: CLIPPING_INSTALL_DIR, CLIPPING_LIBRARY_DIR override the folders above.

set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTALL_DIR="${CLIPPING_INSTALL_DIR:-$HOME/Library/Application Support/CFC Clipping Studio}"
LIBRARY_DIR="${CLIPPING_LIBRARY_DIR:-$HOME/Clipping Studio}"
APP="$INSTALL_DIR/app"
TOOLS="$INSTALL_DIR/tools"
VENV="$INSTALL_DIR/venv"
PY="$VENV/bin/python"
SHORTCUTS=1; MODELS=1; START=1; WAIT_PID=""; UPDATE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --no-shortcuts) SHORTCUTS=0 ;;
    --no-models) MODELS=0 ;;
    --no-start) START=0 ;;
    --wait-pid) WAIT_PID="${2:-}"; shift ;;   # the app's Update button: wait for it to close first
    --update) UPDATE=1 ;;                      # started by the Update button
  esac
  shift
done
if [ -n "$WAIT_PID" ]; then
  echo "Waiting for Clipping Studio to close..."
  for _ in $(seq 60); do kill -0 "$WAIT_PID" 2>/dev/null || break; sleep 1; done
fi

STEPS=7; STEP=0
say_step() { STEP=$((STEP + 1)); printf '\n\033[36m[%d/%d] %s\033[0m\n' "$STEP" "$STEPS" "$1"; }
stop_install() {
  printf '\n\033[31mThe install stopped: %s\033[0m\n' "$1"
  echo "Nothing you made is affected. Fix the problem above and run the installer again."
  if [ "${UPDATE:-0}" = 1 ]; then echo "To keep working meanwhile, open Clipping Studio again from your Desktop."; fi
  exit 1
}
trap 'stop_install "a step failed (see the message above)."' ERR
get_file() {  # url, out, what
  curl -fsSL --retry 3 --retry-delay 3 -o "$2" "$1" || stop_install "couldn't download $3. Check the internet connection."
}

echo "CFC Clipping Studio installer"
echo "Installing to: $INSTALL_DIR"
echo "Your library:  $LIBRARY_DIR"

[ -f "$SRC/studio/web.py" ] || stop_install "the installer can't find the app's files next to it. Unzip the whole download first, then run 'Install on Mac' from the unzipped folder."
case "$(uname -m)" in
  arm64) UV_ARCH="aarch64-apple-darwin"; FF_ARCH="arm64" ;;
  x86_64) UV_ARCH="x86_64-apple-darwin"; FF_ARCH="amd64" ;;
  *) stop_install "this Mac's processor ($(uname -m)) isn't supported." ;;
esac

mkdir -p "$APP" "$TOOLS" "$LIBRARY_DIR"

# --- 1. the app's own files --------------------------------------------------------
say_step "Copying the app"
for d in studio web brand; do
  rm -rf "${APP:?}/$d"
  cp -R "$SRC/$d" "$APP/$d"
  find "$APP/$d" -name __pycache__ -type d -prune -exec rm -rf {} +
done
for f in app.py clip.py requirements.txt VERSION README.md .env.example; do
  if [ -f "$SRC/$f" ]; then cp "$SRC/$f" "$APP/"; fi
done
VERSION="$(tr -d '[:space:]' < "$APP/VERSION")"
echo "Version $VERSION"

# --- 2. uv, which installs Python and the packages --------------------------------
say_step "Getting the Python installer (uv)"
UV="$TOOLS/uv"
if [ ! -x "$UV" ]; then
  tmp="$(mktemp -d)"
  get_file "https://github.com/astral-sh/uv/releases/latest/download/uv-$UV_ARCH.tar.gz" "$tmp/uv.tar.gz" "uv"
  tar -xzf "$tmp/uv.tar.gz" -C "$tmp"
  cp "$tmp/uv-$UV_ARCH/uv" "$UV"
  chmod +x "$UV"
  rm -rf "$tmp"
else
  echo "Already there."
fi

# --- 3. Python and the packages ---------------------------------------------------
say_step "Installing Python and the packages (the first time takes a few minutes)"
export UV_PYTHON_INSTALL_DIR="$TOOLS/python"
export UV_PYTHON_PREFERENCE="only-managed"   # never pick up some other Python on this Mac
[ -x "$PY" ] || "$UV" venv "$VENV" --python 3.12 --quiet
# yt-dlp is always brought up to date: YouTube changes often and an old copy stops downloading.
"$UV" pip install --python "$PY" -r "$APP/requirements.txt" --upgrade-package yt-dlp --quiet

# --- 4. ffmpeg ----------------------------------------------------------------------
say_step "Getting ffmpeg (video tools)"
FF="$TOOLS/ffmpeg"
has_ass() { "$1" -hide_banner -filters 2>/dev/null | grep -qw ass; }
if [ -x "$FF/ffprobe" ]; then
  echo "Already there."
elif command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null && has_ass "$(command -v ffmpeg)"; then
  # One is already installed (for example with Homebrew): use it rather than download another.
  echo "Using the ffmpeg already on this Mac: $(command -v ffmpeg)"
else
  mkdir -p "$FF"
  tmp="$(mktemp -d)"
  echo "Downloading about 100 MB..."
  for tool in ffmpeg ffprobe; do
    get_file "https://ffmpeg.martin-riedl.de/redirect/latest/macos/$FF_ARCH/release/$tool.zip" "$tmp/$tool.zip" "$tool"
    unzip -oq "$tmp/$tool.zip" -d "$tmp"
    cp "$tmp/$tool" "$FF/$tool"
    chmod +x "$FF/$tool"
  done
  rm -rf "$tmp"
fi
if [ -x "$FF/ffmpeg" ]; then
  FILTERS="$("$FF/ffmpeg" -hide_banner -filters 2>/dev/null || true)"
  grep -qw ass <<<"$FILTERS" || { rm -rf "$FF"; stop_install "ffmpeg didn't run, or can't draw captions. Install it another way (brew install ffmpeg) and run the installer again."; }
fi

# --- 5. fonts, models, browser, icon ------------------------------------------------
say_step "Getting the CFC fonts and the speech model (about 600 MB the first time)"
asset_args=("$SRC/installer/setup_assets.py" --app "$APP" --icons "$INSTALL_DIR")
[ "$MODELS" = 1 ] || asset_args+=(--no-models)
"$PY" "${asset_args[@]}"
# The quote and carousel images are drawn in a browser. Chrome or Edge is used when
# installed; otherwise Playwright's own copy of Chromium (about 150 MB).
if [ ! -d "/Applications/Google Chrome.app" ] && [ ! -d "/Applications/Microsoft Edge.app" ]; then
  echo "  Browser for the image designs..."
  "$PY" -m playwright install chromium
fi

# --- 6. settings ------------------------------------------------------------------------
say_step "Saving settings"
if [ ! -f "$APP/.env" ]; then
  cat > "$APP/.env" <<EOF
# Clipping Studio settings for this computer. Running the installer again keeps this file.
CLIPPING_MEDIA_DIR=$LIBRARY_DIR
# AI_MODE=auto
# ANTHROPIC_API_KEY=
EOF
  echo "Library folder: $LIBRARY_DIR"
else
  echo "Kept your existing settings."
fi

# Check the app loads and finds ffmpeg, the way it does when it starts.
(cd "$APP" && "$PY" -c "import studio.web") || stop_install "some of the app's files couldn't be loaded (see the error above)."
(cd "$APP" && "$PY" -c "from studio.util import StudioError, require_ffmpeg
try: require_ffmpeg()
except StudioError as e: print(e); raise SystemExit(1)") || stop_install "the app can't find ffmpeg (see above)."

# --- 7. launcher and shortcuts -------------------------------------------------------------
say_step "Adding the Clipping Studio app"
LAUNCHER="$INSTALL_DIR/Clipping Studio.command"
cat > "$LAUNCHER" <<'EOF'
#!/bin/bash
# Starts CFC Clipping Studio. Leave this window open while you work; close it to stop the app.
cd "$(dirname "$0")/app" || exit 1
echo "Starting Clipping Studio. Leave this window open while you work; close it to stop the app."
"../venv/bin/python" app.py "$@" || { echo; read -r -p "Press Return to close this window. "; }
EOF
chmod +x "$LAUNCHER"

if [ "$SHORTCUTS" = 1 ]; then
  mkdir -p "$HOME/Applications"
  MACAPP="$HOME/Applications/Clipping Studio.app"
  rm -rf "$MACAPP"
  # A small app that opens the launcher in Terminal (so there's a window to close to stop it).
  osacompile -o "$MACAPP" -e "do shell script \"open -a Terminal \" & quoted form of \"$LAUNCHER\""
  if sips -s format icns "$INSTALL_DIR/icon.png" --out "$MACAPP/Contents/Resources/applet.icns" >/dev/null 2>&1; then
    touch "$MACAPP"
  fi
  ln -sfn "$MACAPP" "$HOME/Desktop/Clipping Studio.app"
  echo "Added 'Clipping Studio' to Applications (in your home folder) and the Desktop."
fi

trap - ERR
printf '\n\033[32mClipping Studio %s is installed.\033[0m\n' "$VERSION"
echo "Open it any time from 'Clipping Studio' on your Desktop, or search for it with Spotlight (Cmd+Space)."
if [ "$START" = 1 ]; then
  echo "Opening it now..."
  open -a Terminal "$LAUNCHER"
fi
