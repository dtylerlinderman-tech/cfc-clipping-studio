#!/bin/bash
# One-line install for a Mac. Paste into Terminal:
#
#   curl -fsSL https://raw.githubusercontent.com/dtylerlinderman-tech/cfc-clipping-studio/main/installer/get.sh | bash
#
# Downloads the newest version from GitHub and runs its installer, so there's no ZIP
# to download or unzip. Running it again updates the app (as does the Update button).

set -euo pipefail
REPO="dtylerlinderman-tech/cfc-clipping-studio"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

echo "Downloading CFC Clipping Studio..."
curl -fsSL --retry 3 -o "$work/app.zip" "https://github.com/$REPO/archive/refs/heads/main.zip"
unzip -q "$work/app.zip" -d "$work"
src="$(dirname "$(dirname "$(ls "$work"/*/installer/install.sh | head -1)")")"
# stdin from /dev/null: this script arrives through a pipe, and nothing the installer
# runs should read the rest of it.
bash "$src/installer/install.sh" "$@" </dev/null
