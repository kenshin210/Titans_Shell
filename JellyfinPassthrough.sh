#!/usr/bin/env bash
# Jellyfin Desktop HDMI audio passthrough setup for the Titans HTPC
# (Arch Linux, NVIDIA GTX 1650, PipeWire + WirePlumber, AV receiver).
#
# Guide: documents/JELLYFIN_PASSTHROUGH.md
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
JP_DIR="$SCRIPT_DIR/jellyfin-passthrough"

usage() {
    cat <<'EOF'
Usage: bash JellyfinPassthrough.sh [ACTION] [OPTIONS]

Actions (default: --configure):
  --gui              Choose an action in dialogs (uses InstallerDialogs.sh / Zenity)
  --check            Detect hardware and settings only; changes nothing
  --configure        Configure Jellyfin Desktop + PipeWire for passthrough
  --test-file FILE   Play FILE through the configured output and report the format
  --rollback [SET]   Restore the newest backup (or the named backup set)
  --list-backups     List backup sets

Options:
  --dry-run          Show every change without making it
  --alsa-direct      Send Jellyfin's audio straight to the ALSA HDMI device
                     (optional; for TrueHD/DTS-HD MA if PipeWire drops them)
  --codecs LIST      Override the receiver's reported formats, e.g. ac3,eac3,dts
                     (choices: ac3 eac3 dts dts-hd truehd)
  --port N           HDMI port index when several are connected
  --gpu-vendor HEX   PCI vendor of the GPU (default 0x10de, NVIDIA)
  --yes              Answer yes to every confirmation
  -h, --help         Show this help
EOF
}

action=configure
set_name=""
test_file=""
while (( $# )); do
    case "$1" in
        --gui) action=gui ;;
        --check) action=check ;;
        --configure) action=configure ;;
        --test-file) action=test; test_file="${2:?--test-file needs a file}"; shift ;;
        --rollback)
            action=rollback
            if [[ -n "${2:-}" && "${2:0:2}" != -- ]]; then set_name="$2"; shift; fi
            ;;
        --list-backups) action=list ;;
        --dry-run) export JP_DRY_RUN=1 ;;
        --alsa-direct) export JP_ALSA_DIRECT=1 ;;
        --codecs) export JP_CODECS_OVERRIDE="${2:?--codecs needs a list}"; shift ;;
        --port) export JP_PORT="${2:?--port needs a number}"; shift ;;
        --gpu-vendor) export JP_VENDOR="${2:?--gpu-vendor needs a value}"; shift ;;
        --yes) export JP_ASSUME_YES=1 ;;
        -h|--help) usage; exit 0 ;;
        *) printf 'Unknown option: %s\n\n' "$1" >&2; usage >&2; exit 1 ;;
    esac
    shift
done

if (( EUID == 0 )); then
    printf 'Run this as your desktop user, not root: every setting it changes is per-user.\n' >&2
    exit 1
fi

if [[ "$action" == gui ]]; then
    source "$SCRIPT_DIR/InstallerDialogs.sh"
    titans_gui_init
    choice="$(zenity --list --radiolist --title="Jellyfin HDMI passthrough" \
        --text="Configure Jellyfin Desktop to send Dolby and DTS audio to the AV receiver over HDMI.\nPipeWire stays in place. Every change is backed up and can be rolled back." \
        --column="Select" --column="Action" --column="Description" --hide-column=2 --print-column=2 \
        --width=760 --height=360 \
        TRUE check "Check hardware and current settings (changes nothing)" \
        FALSE dry-run "Preview the changes (dry run)" \
        FALSE configure "Configure passthrough through PipeWire (recommended)" \
        FALSE alsa-direct "Configure passthrough with direct ALSA output (TrueHD/DTS-HD fallback)" \
        FALSE rollback "Undo the last configuration")" || exit 0
    case "$choice" in
        check) args=(--check) ;;
        dry-run) args=(--configure --dry-run) ;;
        configure) args=(--configure) ;;
        alsa-direct) args=(--configure --alsa-direct) ;;
        rollback) args=(--rollback) ;;
        *) printf 'Invalid selection: %s\n' "$choice" >&2; exit 1 ;;
    esac
    status=0
    titans_gui_run "Jellyfin HDMI passthrough" bash "$SCRIPT_DIR/JellyfinPassthrough.sh" "${args[@]}" || status=$?
    log_dir="${XDG_STATE_HOME:-$HOME/.local/state}/titans-jellyfin-passthrough/logs"
    latest="$(ls -1t "$log_dir"/*.log 2>/dev/null | head -n 1 || true)"
    # On failure titans_gui_run has already shown the output.
    if (( status == 0 )) && [[ -n "$latest" ]]; then
        zenity --text-info --title="Jellyfin HDMI passthrough report" --filename="$latest" \
            --width=900 --height=600 || true
    fi
    exit "$status"
fi

source "$JP_DIR/lib/common.sh"
source "$JP_DIR/lib/detect.sh"
source "$JP_DIR/lib/configure.sh"

[[ -z "$JP_CODECS_OVERRIDE" ]] || jp_validate_codec_list "$JP_CODECS_OVERRIDE"
[[ -z "${JP_PORT:-}" || "$JP_PORT" =~ ^[0-9]+$ ]] || jp_die "--port needs a number, got '$JP_PORT'."

detect_all() {
    jp_detect_system
    jp_check_dependencies
    jp_detect_gpu
    jp_detect_audio_stack
    jp_detect_hdmi
    jp_detect_jellyfin
}

case "$action" in
    check)
        jp_init_log check
        status=0
        detect_all || status=$?
        if (( status == 0 )) && [[ -f "$JP_WP_FRAGMENT" ]]; then
            jp_validate || status=$?
        fi
        exit "$status"
        ;;
    configure)
        jp_init_log configure
        (( JP_DRY_RUN )) && jp_info "Dry run: nothing will be changed."
        detect_all
        jp_apply
        ;;
    test)
        jp_init_log test
        jp_detect_gpu
        jp_detect_hdmi
        jp_test_file "$test_file"
        ;;
    rollback)
        jp_init_log rollback
        jp_rollback "$set_name"
        ;;
    list)
        backups="$(jp_list_backups)"
        if [[ -n "$backups" ]]; then
            printf '%s\n' "$backups"
        else
            printf 'No backups yet (they are made by --configure in %s).\n' "$JP_BACKUP_ROOT"
        fi
        ;;
esac
