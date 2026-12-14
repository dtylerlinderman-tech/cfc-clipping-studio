#!/bin/bash
# Installs or updates CFC Clipping Studio for this Mac user. Double-click to run.
# If macOS says it can't be opened: System Settings > Privacy & Security > Open Anyway.
# Or open Terminal, type "bash " (with a space), drag this file in, and press Return.
bash "$(dirname "$0")/installer/install.sh" "$@"
echo
read -r -p "Press Return to close this window. "
