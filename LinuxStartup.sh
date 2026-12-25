#!/usr/bin/env bash
# Start Titans Shell from its virtual environment (create it with ArchModuleInstall.sh).
# Titans-Shell.desktop runs this script when it is double-clicked.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -x .venv/bin/python ]]; then
    message="Titans is not installed yet. Open a terminal in $PWD and run: bash ArchModuleInstall.sh"
    printf '%s\n' "$message" >&2
    # Started by double-click: there is no terminal to show the message.
    if [[ ! -t 2 && -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
        if command -v kdialog >/dev/null 2>&1; then
            kdialog --title "Titans Shell" --error "$message" || true
        elif command -v zenity >/dev/null 2>&1; then
            zenity --error --title="Titans Shell" --no-markup --text="$message" || true
        elif command -v notify-send >/dev/null 2>&1; then
            notify-send "Titans Shell" "$message" || true
        fi
    fi
    exit 1
fi
exec .venv/bin/python shell.py "$@"
