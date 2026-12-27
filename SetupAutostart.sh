#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"

mode="${1:-}"
if (( $# > 1 )); then
    printf 'Usage: bash SetupAutostart.sh [--gui|--cli]\n' >&2
    exit 1
fi
if [[ -z "$mode" ]]; then
    if [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
        mode=--gui
    else
        mode=--cli
    fi
fi
if [[ "$mode" == --gui ]] && ! command -v zenity >/dev/null 2>&1; then
    printf 'Zenity is unavailable; using terminal autostart setup.\n' >&2
    unset TITANS_SETUP_GUI
    mode=--cli
fi
case "$mode" in
    --gui)
        source "$SCRIPT_DIR/InstallerDialogs.sh"
        titans_gui_init
        titans_gui_run "Titans autostart setup" bash "$SCRIPT_DIR/SetupAutostart.sh" --cli
        exit $?
        ;;
    --cli) ;;
    *)
        printf 'Usage: bash SetupAutostart.sh [--gui|--cli]\n' >&2
        exit 1
        ;;
esac

if (( EUID == 0 )); then
    printf 'Run this script as the desktop user, not root.\n' >&2
    exit 1
fi
if [[ ! -x "$SCRIPT_DIR/.venv/bin/python" ]] || [[ ! -f "$SCRIPT_DIR/shell.py" ]]; then
    printf 'Install Titans with ArchModuleInstall.sh before configuring startup.\n' >&2
    exit 1
fi
if [[ "$SCRIPT_DIR" == *[$'\\\n\r\t"$`%']* ]]; then
    printf 'The shell path contains characters unsupported by this setup script.\n' >&2
    exit 1
fi
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
if [[ "$config_home" != /* ]]; then
    printf 'XDG_CONFIG_HOME must be an absolute path.\n' >&2
    exit 1
fi

mkdir -p -- "$config_home/autostart"
# Remove the legacy autostart entry so upgraded installs do not start twice.
rm -f -- "$config_home/autostart/titans-launcher.desktop"
desktop="$config_home/autostart/titans-shell.desktop"
printf '[Desktop Entry]\nType=Application\nName=Titans Shell\nExec="%s/.venv/bin/python" "%s/shell.py"\nTerminal=false\n' \
    "$SCRIPT_DIR" "$SCRIPT_DIR" > "$desktop"
printf 'Desktop autostart installed at %s\n' "$desktop"

# Autostart itself needs no administrator access. Only when this account can use
# pacman without a password (an earlier setup), offer to take that back.
if sudo -n -l /usr/bin/pacman >/dev/null 2>&1; then
    source "$SCRIPT_DIR/InstallerDialogs.sh"
    PRIVILEGED=(sudo)
    if [[ -n "${SUDO_ASKPASS:-}" ]]; then
        PRIVILEGED=(sudo -A)
    fi
    titans_offer_rule_removal || printf 'The old pacman rule could not be removed.\n' >&2
fi
