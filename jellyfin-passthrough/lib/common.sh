# shellcheck shell=bash
# Shared helpers: logging, dry-run, confirmation, backups and rollback.
# Sourced by JellyfinPassthrough.sh and diagnose.sh.

JP_LIB_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
JP_HELPER=(python3 -I -B "$JP_LIB_DIR/jp_helper.py")
JP_STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/titans-jellyfin-passthrough"
JP_BACKUP_ROOT="$JP_STATE_DIR/backups"
JP_LOG_DIR="$JP_STATE_DIR/logs"
JP_DRY_RUN=${JP_DRY_RUN:-0}
JP_ASSUME_YES=${JP_ASSUME_YES:-0}
JP_LOG_FILE=""
JP_BACKUP_DIR=""

jp_init_log() {
    local name="$1"
    mkdir -p -- "$JP_LOG_DIR"
    JP_LOG_FILE="$JP_LOG_DIR/$(date +%Y%m%d-%H%M%S)-$name.log"
    : > "$JP_LOG_FILE"
    jp_info "Log file: $JP_LOG_FILE"
}

_jp_log() {
    local level="$1"; shift
    local line
    line="$(date '+%H:%M:%S') [$level] $*"
    printf '%s\n' "$line" >&2
    if [[ -n "$JP_LOG_FILE" ]]; then
        printf '%s\n' "$line" >> "$JP_LOG_FILE"
    fi
}
jp_info()  { _jp_log INFO "$@"; }
jp_ok()    { _jp_log OK "$@"; }
jp_warn()  { _jp_log WARN "$@"; }
jp_error() { _jp_log ERROR "$@"; }
jp_step()  { _jp_log STEP "== $* =="; }

jp_die() {
    jp_error "$@"
    exit 1
}

# Log a block of text (command output, previews) line by line.
jp_log_block() {
    local line
    while IFS= read -r line; do
        _jp_log "$1" "    $line"
    done
}

# Ask a yes/no question. Uses Zenity when started from the Titans GUI.
jp_confirm() {
    local question="$1"
    if (( JP_ASSUME_YES )); then
        jp_info "Auto-confirmed (--yes): $question"
        return 0
    fi
    if [[ "${TITANS_SETUP_GUI:-0}" == 1 ]] && command -v zenity >/dev/null 2>&1; then
        if zenity --question --title="Jellyfin HDMI passthrough" --width=520 --text="$question"; then
            jp_info "Confirmed: $question"
            return 0
        fi
        jp_info "Declined: $question"
        return 1
    fi
    if [[ ! -t 0 ]]; then
        jp_warn "No terminal to ask \"$question\"; treating it as No (use --yes to accept)."
        return 1
    fi
    local answer
    read -r -p "$question [y/N] " answer
    if [[ "$answer" =~ ^[Yy]([Ee][Ss])?$ ]]; then
        jp_info "Confirmed: $question"
        return 0
    fi
    jp_info "Declined: $question"
    return 1
}

# Run a command that changes something; in dry-run mode only describe it.
jp_run() {
    if (( JP_DRY_RUN )); then
        jp_info "[dry-run] would run: $(printf '%q ' "$@")"
        return 0
    fi
    jp_info "Running: $(printf '%q ' "$@")"
    "$@"
}

# Start a new backup set; every changed file is recorded in its manifest.
jp_begin_backup() {
    (( JP_DRY_RUN )) && return 0
    JP_BACKUP_DIR="$JP_BACKUP_ROOT/$(date +%Y%m%d-%H%M%S)"
    mkdir -p -- "$JP_BACKUP_DIR/files"
    : > "$JP_BACKUP_DIR/manifest.tsv"
    jp_info "Backup set: $JP_BACKUP_DIR"
}

# Back up a file before it is changed. Files that do not exist yet are
# recorded as "new" so rollback removes them again.
jp_backup_file() {
    local path="$1"
    (( JP_DRY_RUN )) && return 0
    [[ -n "$JP_BACKUP_DIR" ]] || jp_die "Internal error: backup set not started."
    if grep -qF -- "$path"$'\t' "$JP_BACKUP_DIR/manifest.tsv" 2>/dev/null; then
        return 0
    fi
    if [[ -e "$path" ]]; then
        local copy
        copy="$JP_BACKUP_DIR/files/$(printf '%s' "$path" | sha256sum | cut -c1-16)-$(basename -- "$path")"
        cp -a -- "$path" "$copy"
        printf '%s\t%s\n' "$path" "$copy" >> "$JP_BACKUP_DIR/manifest.tsv"
        jp_info "Backed up $path"
    else
        printf '%s\t%s\n' "$path" "new" >> "$JP_BACKUP_DIR/manifest.tsv"
        jp_info "Recorded new file $path (rollback removes it)"
    fi
}

# Write a file atomically after backing it up.
jp_write_file() {
    local path="$1" content="$2"
    if (( JP_DRY_RUN )); then
        jp_info "[dry-run] would write $path:"
        printf '%s\n' "$content" | jp_log_block INFO
        return 0
    fi
    jp_backup_file "$path"
    mkdir -p -- "$(dirname -- "$path")"
    local tmp
    tmp="$(mktemp -- "$path.XXXXXX")"
    printf '%s\n' "$content" > "$tmp"
    mv -f -- "$tmp" "$path"
    jp_ok "Wrote $path"
}

jp_list_backups() {
    [[ -d "$JP_BACKUP_ROOT" ]] || return 0
    find "$JP_BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d ! -name '*.restored' -printf '%f\n' | sort
}

# Restore every file of one backup set (default: the newest).
jp_restore_backup() {
    local set="${1:-}"
    if [[ -z "$set" ]]; then
        set="$(jp_list_backups | tail -n 1)"
    fi
    [[ -n "$set" && -f "$JP_BACKUP_ROOT/$set/manifest.tsv" ]] || jp_die "No backup set found to restore."
    local manifest="$JP_BACKUP_ROOT/$set/manifest.tsv"
    jp_info "Restoring backup set $set:"
    local path copy
    while IFS=$'\t' read -r path copy; do
        [[ -n "$path" ]] || continue
        if [[ "$copy" == new ]]; then
            if [[ -e "$path" ]]; then
                jp_run rm -f -- "$path"
            fi
        else
            jp_run mkdir -p -- "$(dirname -- "$path")"
            jp_run cp -a -- "$copy" "$path"
        fi
    done < "$manifest"
    if (( ! JP_DRY_RUN )); then
        mv -- "$JP_BACKUP_ROOT/$set" "$JP_BACKUP_ROOT/$set.restored"
    fi
    jp_ok "Backup set $set restored."
}

jp_require_commands() {
    local missing=() entry command package
    for entry in "$@"; do
        command="${entry%%:*}"
        package="${entry#*:}"
        command -v "$command" >/dev/null 2>&1 || missing+=("$command (package $package)")
    done
    if (( ${#missing[@]} )); then
        jp_error "Missing required programs: ${missing[*]}"
        jp_error "Install them with pacman yourself; this script never installs packages."
        return 1
    fi
}
