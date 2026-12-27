#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

mode="${1:-}"
if (( $# > 1 )); then
    printf 'Usage: bash ArchModuleInstall.sh [--gui|--shell|--autostart|--both|--helper|--uninstall-helper]\n' >&2
    exit 1
fi
if [[ -z "$mode" ]]; then
    if [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
        mode=--gui
    else
        mode=--shell
    fi
fi
if [[ "$mode" == --gui ]] && ! command -v zenity >/dev/null 2>&1; then
    unset TITANS_SETUP_GUI
    printf '%s\n' \
        'Zenity is unavailable; choose a setup option in the terminal:' \
        '1) Shell dependencies only' \
        '2) Autostart only (Shell must be installed)' \
        '3) Both: dependencies, then autostart' \
        '4) Admin helper only (needed for system updates and app installs in Titans)' \
        '5) Remove the admin helper' \
        '6) Cancel'
    if ! read -r -p 'Selection [1-6]: ' selection; then
        printf 'No selection received. Run this installer in a terminal or use one of the options, for example --shell.\n' >&2
        exit 1
    fi
    case "$selection" in
        1) mode=--shell ;;
        2) mode=--autostart ;;
        3) mode=--both ;;
        4) mode=--helper ;;
        5) mode=--uninstall-helper ;;
        6) printf 'Setup cancelled.\n'; exit 0 ;;
        *) printf 'Invalid setup selection: %s\n' "$selection" >&2; exit 1 ;;
    esac
fi
case "$mode" in
    --gui)
        source "$SCRIPT_DIR/InstallerDialogs.sh"
        titans_gui_init
        if selection="$(zenity --list --radiolist --title="Titans Arch setup" \
            --text="Choose what to set up." \
            --column="Select" --column="Mode" --column="Setup" --hide-column=2 --print-column=2 \
            --width=750 --height=380 \
            TRUE shell "Shell dependencies only" \
            FALSE autostart "Autostart only (shell must be installed)" \
            FALSE both "Both: shell dependencies, then autostart" \
            FALSE helper "Admin helper only (needed for system updates and app installs in Titans)" \
            FALSE uninstall-helper "Remove the admin helper")"; then
            case "$selection" in
                shell|autostart|both|helper|uninstall-helper)
                    titans_gui_run "Titans Arch setup" bash "$SCRIPT_DIR/ArchModuleInstall.sh" "--$selection"
                    exit $?
                    ;;
                *)
                    printf 'Invalid setup selection: %s\n' "$selection" >&2
                    exit 1
                    ;;
            esac
        else
            status=$?
            if (( status == 1 )); then
                printf 'Setup cancelled.\n'
                exit 0
            fi
            printf 'Could not open the setup selection dialog (exit %s).\n' "$status" >&2
            exit "$status"
        fi
        ;;
    --autostart)
        bash "$SCRIPT_DIR/SetupAutostart.sh" --cli
        exit $?
        ;;
    --launcher) mode=--shell ;;
    --shell|--both|--helper|--uninstall-helper) ;;
    *)
        printf 'Usage: bash ArchModuleInstall.sh [--gui|--shell|--autostart|--both|--helper|--uninstall-helper]\n' >&2
        exit 1
        ;;
esac
if [[ "$mode" == --both && $EUID == 0 ]]; then
    printf 'Run combined setup as the desktop user, not root.\n' >&2
    exit 1
fi

source "$SCRIPT_DIR/InstallerDialogs.sh"
if ! command -v pacman >/dev/null 2>&1; then
    printf 'This installer requires Arch Linux and pacman.\n' >&2
    exit 1
fi

if (( EUID == 0 )); then
    PACMAN=(pacman)
    PRIVILEGED=()
elif command -v sudo >/dev/null 2>&1; then
    PRIVILEGED=(sudo)
    # The graphical setup provides a password window; a terminal asks by itself.
    if [[ -n "${SUDO_ASKPASS:-}" ]]; then
        PRIVILEGED=(sudo -A)
    fi
    PACMAN=("${PRIVILEGED[@]}" pacman)
else
    printf 'Run as root or install sudo to install Arch packages.\n' >&2
    exit 1
fi

if [[ "$mode" == --uninstall-helper ]]; then
    titans_uninstall_helper
    titans_offer_rule_removal
    exit 0
fi
if [[ "$mode" == --helper ]]; then
    titans_install_helper
    titans_offer_rule_removal
    printf 'The admin helper is installed. Restart Titans if it is running.\n'
    exit 0
fi

PACMAN_PACKAGES=(
    accountsservice
    antimicrox
    avahi
    base-devel
    bluez
    bluez-utils
    brightnessctl
    cmake
    dbus
    dnsmasq
    docker
    ffmpeg
    firefox
    gcc
    git
    glib2
    gpu-screen-recorder
    gsettings-system-schemas
    iproute2
    iw
    kdeconnect
    kwin
    libcec
    libkscreen
    libnotify
    libpulse
    linux
    linux-api-headers
    mangohud
    mpv
    networkmanager
    networkmanager-openvpn
    ninja
    openvpn
    openssl
    pacman-contrib
    pciutils
    pkgconf
    polkit
    procps-ng
    python
    python-pip
    qt6-tools
    sdl2
    udisks2
    upower
    v4l-utils
    wireplumber
    wireguard-tools
    wmctrl
    wlr-randr
    xdg-utils
    zenity
)

printf 'Installing Arch system dependencies...\n'
if ! "${PACMAN[@]}" -S --needed --noconfirm -- "${PACMAN_PACKAGES[@]}"; then
    printf '%s\n' 'The system packages could not be installed; see the message above.' \
        'If a download failed or a package was not found, the package lists of this PC are out of date.' \
        'Update the system with "sudo pacman -Syu", restart the PC and run this installer again.' >&2
    exit 1
fi

titans_install_helper

VENV_DIR="$SCRIPT_DIR/.venv"
printf 'Creating or reusing virtual environment at %s\n' "$VENV_DIR"
python -m venv "$VENV_DIR"

PYTHON_PACKAGES=(
    dbus-next
    evdev
    opencv-python
    pygame-ce
    psutil
    PyQt6
    qrcode
)

printf 'Installing Python dependencies into the virtual environment...\n'
"$VENV_DIR/bin/python" -m pip install "${PYTHON_PACKAGES[@]}"

printf 'Checking installed Python modules...\n'
if ! "$VENV_DIR/bin/python" -c 'from PyQt6 import QtCore, QtDBus, QtGui, QtWidgets'; then
    printf 'PyQt6 verification failed; Titans cannot start without it. Check the errors above and rerun the installer.\n' >&2
    exit 1
fi
# Optional modules: Titans turns the matching feature off when one is missing.
for check in 'cv2:Video background and screensaver videos' \
             'pygame._sdl2.controller:Controller support and navigation sounds' \
             'evdev:Global shortcuts and in-app controller cursor' \
             'psutil:Detailed Task Manager figures' \
             'dbus_next:Phone Wi-Fi setup' 'qrcode:Phone Wi-Fi setup'; do
    module="${check%%:*}"
    if ! "$VENV_DIR/bin/python" -c "import $module" >/dev/null 2>&1; then
        printf 'Warning: optional module %s is unavailable; %s will be turned off.\n' "$module" "${check#*:}" >&2
    fi
done

printf 'Configuring virtual input access for the active local desktop user...\n'
printf 'uinput\n' | "${PRIVILEGED[@]}" tee /etc/modules-load.d/titans-uinput.conf >/dev/null
printf 'SUBSYSTEM=="misc", KERNEL=="uinput", MODE="0660", TAG+="uaccess"\n' |
    "${PRIVILEGED[@]}" tee /etc/udev/rules.d/70-titans-uinput.rules >/dev/null
printf 'SUBSYSTEM=="input", KERNEL=="event*", ENV{ID_INPUT_KEYBOARD}=="1", TAG+="uaccess"\n' |
    "${PRIVILEGED[@]}" tee /etc/udev/rules.d/70-titans-keyboard.rules >/dev/null
if ! "${PRIVILEGED[@]}" modprobe uinput; then
    printf 'Could not load uinput. If the kernel was updated, reboot into the installed kernel and rerun this installer.\n' >&2
    exit 1
fi
"${PRIVILEGED[@]}" udevadm control --reload-rules
"${PRIVILEGED[@]}" udevadm trigger --subsystem-match=misc --sysname-match=uinput
if ! "${PRIVILEGED[@]}" udevadm trigger --subsystem-match=input --property-match=ID_INPUT_KEYBOARD=1; then
    printf 'Could not refresh keyboard device access. Check the udev configuration and rerun this installer.\n' >&2
    exit 1
fi
"${PRIVILEGED[@]}" udevadm settle

# KDE Connect: phones can only reach this PC when its firewall lets them in.
KDE_CONNECT_PORTS=1714-1764
kde_connect_firewall() {
    local firewall='' zone='' interface answer
    if "${PRIVILEGED[@]}" firewall-cmd --state >/dev/null 2>&1; then
        interface="$(ip route show default 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p;q')"
        if [[ -n "$interface" ]]; then
            zone="$("${PRIVILEGED[@]}" firewall-cmd --get-zone-of-interface="$interface" 2>/dev/null)" || zone=''
        fi
        if [[ -z "$zone" ]]; then
            zone="$("${PRIVILEGED[@]}" firewall-cmd --get-default-zone)" || return 1
        fi
        # Nothing to do when the zone accepts everything, or KDE Connect already.
        if "${PRIVILEGED[@]}" firewall-cmd --zone="$zone" --list-all | grep -Eq '^[[:space:]]*target: ACCEPT$' ||
            "${PRIVILEGED[@]}" firewall-cmd --zone="$zone" --query-service=kdeconnect >/dev/null 2>&1; then
            return 0
        fi
        if "${PRIVILEGED[@]}" firewall-cmd --zone="$zone" --query-port="$KDE_CONNECT_PORTS/tcp" >/dev/null 2>&1 &&
            "${PRIVILEGED[@]}" firewall-cmd --zone="$zone" --query-port="$KDE_CONNECT_PORTS/udp" >/dev/null 2>&1; then
            return 0
        fi
        firewall="firewalld, zone $zone"
    elif command -v ufw >/dev/null 2>&1; then
        answer="$("${PRIVILEGED[@]}" env LC_ALL=C ufw status 2>/dev/null)" || return 1
        if ! grep -q '^Status: active' <<< "$answer" ||
            { grep -Eq '^1714:1764/tcp +ALLOW' <<< "$answer" && grep -Eq '^1714:1764/udp +ALLOW' <<< "$answer"; }; then
            return 0
        fi
        firewall=ufw
    else
        return 0
    fi

    answer=no
    local question="The firewall of this PC ($firewall) blocks KDE Connect, so phones cannot find it. Allow KDE Connect (TCP and UDP ports 1714 to 1764)?"
    if [[ "${TITANS_SETUP_GUI:-}" == 1 ]]; then
        if zenity --question --title="KDE Connect" --no-markup --width=500 --text="$question"; then
            answer=yes
        fi
    elif [[ -t 0 ]]; then
        read -r -p "$question [y/N]: " answer || answer=no
    fi
    if [[ ! "$answer" =~ ^[Yy]([Ee][Ss])?$ ]]; then
        printf 'The firewall was not changed. KDE Connect can be allowed later in Titans: Settings > KDE Connect.\n'
        return 0
    fi
    if [[ "$firewall" == ufw ]]; then
        "${PRIVILEGED[@]}" ufw allow 1714:1764/tcp && "${PRIVILEGED[@]}" ufw allow 1714:1764/udp || return 1
    else
        # Saved for the next start, and applied now without reloading other rules.
        "${PRIVILEGED[@]}" firewall-cmd --permanent --zone="$zone" --add-service=kdeconnect &&
            "${PRIVILEGED[@]}" firewall-cmd --zone="$zone" --add-service=kdeconnect || return 1
    fi
    printf 'KDE Connect is allowed in the firewall.\n'
}
if ! kde_connect_firewall; then
    printf 'Warning: the firewall could not be checked for KDE Connect. If phones do not find this PC, allow TCP and UDP ports 1714 to 1764.\n' >&2
fi

if [[ "$mode" != --both ]]; then  # The autostart setup below asks this too.
    titans_offer_rule_removal
fi

printf 'Virtual input and local keyboard access configured. Restart Titans; log out and back in if access is not yet available.\n'
if [[ "$mode" == --both ]]; then
    printf 'Shell dependencies installed. Starting autostart setup...\n'
    bash "$SCRIPT_DIR/SetupAutostart.sh" --cli
fi
printf 'Installation complete. Services are not enabled or started by this script.\n'
