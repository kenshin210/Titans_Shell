#!/usr/bin/env bash
# Read-only diagnostic report for Jellyfin HDMI passthrough. Changes nothing.
# Usage: bash jellyfin-passthrough/diagnose.sh [--gpu-vendor HEX] [--port N]
set -Euo pipefail

DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
while (( $# )); do
    case "$1" in
        --gpu-vendor) export JP_VENDOR="${2:?}"; shift ;;
        --port) export JP_PORT="${2:?}"; shift ;;
        -h|--help) sed -n '2,3p' "$0"; exit 0 ;;
        *) printf 'Unknown option: %s\n' "$1" >&2; exit 1 ;;
    esac
    shift
done
export JP_DRY_RUN=1
source "$DIR/lib/common.sh"
source "$DIR/lib/detect.sh"
source "$DIR/lib/configure.sh"
jp_init_log diagnose

section() { jp_step "$1"; }
show() {  # show <title> <command...>: run a read-only command and log its output
    local title="$1"; shift
    if command -v "$1" >/dev/null 2>&1; then
        jp_info "\$ $*"
        "$@" 2>&1 | head -n 200 | jp_log_block INFO || true
    else
        jp_warn "$title: $1 is not installed"
    fi
}

status=0
jp_detect_system
jp_check_dependencies || status=1
jp_detect_gpu || status=1
jp_detect_audio_stack || status=1
jp_detect_hdmi || status=1
jp_detect_jellyfin || status=1

section "Raw device information"
show "NVIDIA driver" nvidia-smi --query-gpu=name,driver_version,pci.bus_id --format=csv
show "ALSA playback devices" aplay -l
jp_info "\$ aplay -L (HDMI entries)"
aplay -L 2>/dev/null | grep -A1 '^hdmi:' | jp_log_block INFO || true
for eld in /proc/asound/card*/eld#*; do
    [[ -r "$eld" ]] || continue
    if grep -q '^monitor_present[[:space:]]*1' "$eld"; then
        jp_info "\$ cat $eld"
        jp_log_block INFO < "$eld"
    fi
done
show "PipeWire status" wpctl status
if command -v pactl >/dev/null 2>&1; then
    jp_info "\$ pactl list cards (HDMI profiles)"
    pactl list cards 2>/dev/null | grep -E '^Card|Name:|Active Profile|output:hdmi' | jp_log_block INFO || true
fi

section "Passthrough configuration"
if [[ -f "$JP_WP_FRAGMENT" ]]; then
    jp_ok "WirePlumber rule present: $JP_WP_FRAGMENT"
    jp_log_block INFO < "$JP_WP_FRAGMENT"
    if [[ -n "$JP_PLAN_JSON" ]] && [[ -z "$(jp_json "$JP_PLAN_JSON" '"\n".join(d["problems"])')" ]]; then
        jp_validate || status=1
    fi
else
    jp_info "No WirePlumber passthrough rule installed (run JellyfinPassthrough.sh --configure)."
fi
backups="$(jp_list_backups)"
if [[ -n "$backups" ]]; then
    jp_info "Backups (restore with JellyfinPassthrough.sh --rollback):"
    printf '%s\n' "$backups" | jp_log_block INFO
fi

section "Summary"
if (( status == 0 )); then
    jp_ok "No problems found. Report saved to $JP_LOG_FILE"
else
    jp_warn "Problems were found (see ERROR lines above). Report saved to $JP_LOG_FILE"
fi
exit "$status"
