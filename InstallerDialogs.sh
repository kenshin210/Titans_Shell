#!/usr/bin/env bash
set -Eeuo pipefail

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    exec zenity --password --title="Titans administrator authentication" --text="${1:-Enter your password:}"
fi

titans_gui_init() {
    if ! command -v zenity >/dev/null 2>&1; then
        printf 'The GUI requires Zenity. Install it with: sudo pacman -S --needed zenity\n' >&2
        return 1
    fi
    if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
        printf 'The GUI requires an active desktop session. Use a command-line option instead.\n' >&2
        return 1
    fi
    SUDO_ASKPASS="$(mktemp)"
    export SUDO_ASKPASS
    trap 'rm -f -- "$SUDO_ASKPASS"' EXIT
    printf '#!/usr/bin/env bash\nexec bash %q "$@"\n' "$SCRIPT_DIR/InstallerDialogs.sh" > "$SUDO_ASKPASS"
    chmod 700 "$SUDO_ASKPASS"
    export TITANS_SETUP_GUI=1
}

# The admin helper and its polkit policy: the only way Titans gets root rights.
# These functions expect the command prefix for root in the array PRIVILEGED.
TITANS_HELPER_DIR=/usr/lib/titans-shell
TITANS_POLICY=/usr/share/polkit-1/actions/org.titans.shell.policy

titans_install_helper() {
    local source="$SCRIPT_DIR/packaging/admin"
    if [[ ! -f "$source/titans-helper" || ! -f "$source/org.titans.shell.policy" ]]; then
        printf 'The folder packaging/admin is missing or incomplete. Update Titans, or download it again.\n' >&2
        return 1
    fi
    printf 'Installing the Titans admin helper...\n'
    "${PRIVILEGED[@]}" install -d -o root -g root -m 0755 -- "$TITANS_HELPER_DIR" &&
        "${PRIVILEGED[@]}" install -o root -g root -m 0755 -- "$source/titans-helper" "$TITANS_HELPER_DIR/titans-helper" &&
        "${PRIVILEGED[@]}" install -o root -g root -m 0644 -- "$source/org.titans.shell.policy" "$TITANS_POLICY" || return 1
    printf '%s\n' \
        'From now on Titans updates the system, installs, removes and repairs packages, opens the KDE Connect' \
        'firewall ports and changes the device name without a password, for the user signed in at this PC.' \
        'Other programs of that user can start these jobs too. See "Administrator rights" in README.md.'
}

titans_uninstall_helper() {
    "${PRIVILEGED[@]}" rm -f -- "$TITANS_HELPER_DIR/titans-helper" "$TITANS_POLICY" || return 1
    if [[ -d "$TITANS_HELPER_DIR" ]]; then
        "${PRIVILEGED[@]}" rmdir --ignore-fail-on-non-empty -- "$TITANS_HELPER_DIR" || return 1
    fi
    printf 'The Titans admin helper was removed. System updates and app installs in Titans stop working without it.\n'
}

# Earlier versions could let the whole account run pacman as root without a password.
titans_offer_rule_removal() {
    local user rule answer=no
    user="$(id -un)"
    if (( EUID == 0 )); then
        user="${SUDO_USER:-root}"
    fi
    [[ "$user" =~ ^[a-z_][a-z0-9_-]*\$?$ ]] || return 0
    rule="/etc/sudoers.d/titans-pacman-$user"
    "${PRIVILEGED[@]}" test -f "$rule" || return 0
    local question="An earlier Titans setup made the file $rule. It lets EVERY program that runs as $user use pacman as root without a password, and with pacman a program can take over the whole PC. Titans does not need it any more. Remove this file?"
    if [[ "${TITANS_SETUP_GUI:-}" == 1 ]]; then
        if zenity --question --title="Unsafe passwordless pacman access" --no-markup --width=560 --text="$question"; then
            answer=yes
        fi
    elif [[ -t 0 ]]; then
        read -r -p "$question [y/N]: " answer || answer=no
    fi
    if [[ ! "$answer" =~ ^[Yy]([Ee][Ss])?$ ]]; then
        printf 'Kept %s. To remove it later, run: sudo rm %s\n' "$rule" "$rule"
        return 0
    fi
    "${PRIVILEGED[@]}" rm -f -- "$rule" || return 1
    printf 'Removed %s.\n' "$rule"
}

titans_gui_run() {
    local title="$1"
    shift
    local log
    log="$(mktemp)"
    local -a statuses
    if "$@" 2>&1 | tee "$log" | sed -u 's/^/# /' |
        zenity --progress --pulsate --auto-close --no-cancel \
            --title="$title" --text="Please wait. Do not close this window or power off the device."; then
        statuses=("${PIPESTATUS[@]}")
    else
        statuses=("${PIPESTATUS[@]}")
    fi
    if [[ "${statuses[*]}" != "0 0 0 0" ]]; then
        printf '%s failed. Output:\n' "$title" >&2
        cat "$log" >&2
        if zenity --text-info --title="$title failed" --filename="$log" --width=700 --height=450; then
            :
        else
            printf 'The failure details dialog was closed or could not be displayed.\n' >&2
        fi
        rm -f -- "$log"
        return 1
    fi
    rm -f -- "$log"
    zenity --info --title="$title complete" --text="Setup completed successfully."
}
