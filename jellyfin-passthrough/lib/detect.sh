# shellcheck shell=bash
# Read-only detection: system, dependencies, NVIDIA GPU/driver, HDMI audio,
# PipeWire/WirePlumber and Jellyfin Desktop. Results go into JP_* variables.

JP_NVIDIA_VENDOR="0x10de"
JP_VENDOR="${JP_VENDOR:-$JP_NVIDIA_VENDOR}"
JP_PLAN_JSON=""
JP_JELLYFIN_CONFS="[]"

jp_json() {  # jp_json '<json>' '<python expression on d>'
    python3 -I -B -c 'import json,sys
d=json.loads(sys.argv[1])
try:
    v=eval(sys.argv[2], {"d": d, "json": json})
except (KeyError, IndexError, TypeError):
    v=None
print("" if v is None else (json.dumps(v) if isinstance(v,(list,dict)) else v))' "$1" "$2"
}

jp_detect_system() {
    jp_step "System"
    local os="unknown"
    if [[ -r /etc/os-release ]]; then
        os="$(. /etc/os-release && printf '%s' "${PRETTY_NAME:-$NAME}")"
    fi
    jp_info "OS: $os, kernel $(uname -r)"
    jp_info "Desktop: ${XDG_CURRENT_DESKTOP:-unknown} (${XDG_SESSION_TYPE:-unknown} session)"
    command -v pacman >/dev/null 2>&1 || jp_warn "pacman not found; this tool is written for Arch Linux."
}

jp_check_dependencies() {
    jp_step "Dependencies"
    jp_require_commands python3:python pw-dump:pipewire wpctl:wireplumber aplay:alsa-utils lspci:pciutils || return 1
    local optional entry
    for entry in pactl:pipewire-pulse nvidia-smi:nvidia-utils mpv:mpv; do
        optional="${entry%%:*}"
        if command -v "$optional" >/dev/null 2>&1; then
            jp_ok "$optional found"
        else
            jp_warn "$optional not found (package ${entry#*:}); some checks are skipped."
        fi
    done
    jp_ok "Required programs are installed."
}

jp_detect_gpu() {
    jp_step "GPU and driver"
    local gpus audio
    gpus="$(lspci -nn -d "${JP_VENDOR#0x}:" 2>/dev/null | grep -E '\[03(00|02)\]' || true)"
    audio="$(lspci -nn -d "${JP_VENDOR#0x}:" 2>/dev/null | grep -E '\[0403\]' || true)"
    if [[ -z "$gpus" ]]; then
        if [[ "$JP_VENDOR" == "$JP_NVIDIA_VENDOR" ]]; then
            jp_error "No NVIDIA GPU found. This tool targets the NVIDIA GTX 1650 HTPC."
            jp_error "To test on another GPU, pass --gpu-vendor 0x1002 (AMD) or 0x8086 (Intel)."
        else
            jp_error "No GPU with PCI vendor $JP_VENDOR found."
        fi
        return 1
    fi
    printf '%s\n' "$gpus" | jp_log_block INFO
    if [[ "$JP_VENDOR" == "$JP_NVIDIA_VENDOR" ]]; then
        if grep -qiE 'GTX 1650|TU11[67]' <<< "$gpus"; then
            jp_ok "GeForce GTX 1650 (Turing) detected."
        else
            jp_warn "NVIDIA GPU found, but it is not identified as a GTX 1650; continuing."
        fi
        local packages version=""
        packages="$(pacman -Qq 2>/dev/null | grep -E '^nvidia(-open)?(-dkms|-lts)?$|^nvidia-[0-9]+xx(-dkms)?$|^nvidia-utils$' || true)"
        if [[ -n "$packages" ]]; then
            jp_info "Driver packages: $(tr '\n' ' ' <<< "$packages")"
        else
            jp_warn "No NVIDIA driver package found with pacman (nouveau may be in use)."
        fi
        if [[ -r /proc/driver/nvidia/version ]]; then
            version="$(grep -oE 'Kernel Module[^0-9]*[0-9.]+' /proc/driver/nvidia/version | grep -oE '[0-9.]+$' || true)"
        fi
        if [[ -z "$version" ]] && command -v nvidia-smi >/dev/null 2>&1; then
            version="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -n1 || true)"
        fi
        if [[ -n "$version" ]]; then
            jp_ok "NVIDIA kernel driver $version is loaded."
        elif lsmod | grep -q '^nouveau'; then
            jp_warn "The nouveau driver is loaded. HDMI audio works with nouveau, but this setup is tested with NVIDIA's driver."
        else
            jp_warn "The NVIDIA kernel driver does not appear to be loaded."
        fi
    fi
    if [[ -z "$audio" ]]; then
        jp_error "The GPU's HDMI audio function is not on the PCI bus."
        jp_error "NVIDIA cards can hide it when no HDMI audio device was connected at boot:"
        jp_error "connect and power on the receiver, then reboot."
        return 1
    fi
    printf '%s\n' "$audio" | jp_log_block INFO
    local slot driver
    slot="$(awk '{print $1}' <<< "$audio" | head -n1)"
    driver="$(lspci -k -s "$slot" 2>/dev/null | sed -n 's/.*Kernel driver in use: //p')"
    if [[ "$driver" == snd_hda_intel ]]; then
        jp_ok "HDMI audio function $slot uses snd_hda_intel."
    else
        jp_error "HDMI audio function $slot uses driver '${driver:-none}', expected snd_hda_intel."
        return 1
    fi
}

jp_detect_audio_stack() {
    jp_step "PipeWire and WirePlumber"
    local pw wp
    pw="$(pipewire --version 2>/dev/null | sed -n 's/.*libpipewire \([0-9.]*\).*/\1/p' | head -n1)"
    wp="$(wireplumber --version 2>/dev/null | sed -n 's/.*libwireplumber \([0-9.]*\).*/\1/p' | head -n1)"
    jp_info "PipeWire ${pw:-unknown}, WirePlumber ${wp:-unknown}"
    if ! systemctl --user is-active --quiet pipewire.service 2>/dev/null; then
        jp_error "pipewire.service is not running for this user."
        return 1
    fi
    if ! systemctl --user is-active --quiet wireplumber.service 2>/dev/null; then
        jp_error "wireplumber.service is not running for this user."
        return 1
    fi
    if [[ "${wp%%.*}" == 0 && "$(cut -d. -f2 <<< "$wp")" -lt 5 ]]; then
        jp_error "WirePlumber ${wp} is older than 0.5; its configuration format is not supported."
        return 1
    fi
    jp_ok "PipeWire and WirePlumber are running."
}

jp_detect_hdmi() {
    jp_step "HDMI audio devices and receiver capabilities"
    local args=(plan --vendor "$JP_VENDOR")
    [[ -n "${JP_PORT:-}" ]] && args+=(--port "$JP_PORT")
    JP_PLAN_JSON="$("${JP_HELPER[@]}" "${args[@]}")" || jp_die "Could not read the audio devices."
    aplay -l 2>/dev/null | grep -i hdmi | jp_log_block INFO || true
    local problem note
    while IFS= read -r note; do
        [[ -n "$note" ]] && jp_warn "$note"
    done < <(jp_json "$JP_PLAN_JSON" '"\n".join(d["notes"])')
    local problems
    problems="$(jp_json "$JP_PLAN_JSON" '"\n".join(d["problems"])')"
    if [[ -n "$problems" ]]; then
        while IFS= read -r problem; do jp_error "$problem"; done <<< "$problems"
        return 1
    fi
    jp_info "PipeWire device: $(jp_json "$JP_PLAN_JSON" 'd["device_name"]') ($(jp_json "$JP_PLAN_JSON" 'd["device_description"]'))"
    jp_info "Connected HDMI port: $(jp_json "$JP_PLAN_JSON" 'd["port"]'), active profile: $(jp_json "$JP_PLAN_JSON" 'd["active_profile"]')"
    jp_info "Receiver/display: $(jp_json "$JP_PLAN_JSON" 'd["eld"]["monitor_name"]') ($(jp_json "$JP_PLAN_JSON" 'd["eld"]["file"]'))"
    local sad
    while IFS= read -r sad; do
        jp_info "  advertises $sad"
    done < <(jp_json "$JP_PLAN_JSON" '"\n".join("%s: up to %s ch, %s kHz" % (s["codec"], s["channels"], "/".join(str(r//1000) if r%1000==0 else str(r/1000) for r in s["rates"])) for s in d["eld"]["sads"])')
    jp_info "Multichannel PCM: up to $(jp_json "$JP_PLAN_JSON" 'd["eld"]["max_pcm_channels"]') channels; HDMI high bit rate audio: $(jp_json "$JP_PLAN_JSON" '"yes" if d["eld"]["hbr_capable"] else "no"')"
    local pt
    pt="$(jp_json "$JP_PLAN_JSON" '", ".join(d["passthrough"]) or "none"')"
    jp_ok "Formats that can be bitstreamed to it: $pt"
}

jp_detect_jellyfin() {
    jp_step "Jellyfin Desktop"
    local version="" kind=""
    if version="$(pacman -Q jellyfin-desktop 2>/dev/null)"; then
        kind="pacman"
        jp_ok "Installed: $version ($(pacman -Qi jellyfin-desktop 2>/dev/null | sed -n 's/^Validated By *: //p' | grep -q None && echo 'AUR/local build' || echo 'repository package'))"
    elif command -v flatpak >/dev/null 2>&1 && version="$(flatpak info org.jellyfin.JellyfinDesktop 2>/dev/null | sed -n 's/^ *Version: //p')" && [[ -n "$version" ]]; then
        kind="flatpak"
        jp_ok "Installed: Flatpak org.jellyfin.JellyfinDesktop $version"
    elif pacman -Q jellyfin-media-player >/dev/null 2>&1; then
        jp_error "Only the legacy jellyfin-media-player is installed; this tool configures jellyfin-desktop."
        return 1
    else
        jp_error "Jellyfin Desktop is not installed (it is in the AUR as jellyfin-desktop, or Flatpak)."
        return 1
    fi
    if [[ "$kind" == pacman ]]; then
        local binary
        binary="$(command -v jellyfin-desktop || true)"
        if [[ -n "$binary" ]] && ldd "$binary" 2>/dev/null | grep -q 'libmpv'; then
            jp_ok "jellyfin-desktop uses libmpv ($(ldd "$binary" | grep -o 'libmpv[^ ]*' | head -n1)); system mpv $(mpv --version 2>/dev/null | head -n1 | awk '{print $2}')"
        else
            jp_warn "Could not confirm that jellyfin-desktop links libmpv."
        fi
    fi
    JP_JELLYFIN_CONFS="$("${JP_HELPER[@]}" jellyfin-find)"
    local count
    count="$(jp_json "$JP_JELLYFIN_CONFS" 'len(d)')"
    if [[ "$count" == 0 ]]; then
        jp_error "No jellyfin-desktop.conf found. Start Jellyfin Desktop once, sign in, close it, then rerun."
        return 1
    fi
    jp_json "$JP_JELLYFIN_CONFS" '"\n".join("%s%s: devicetype=%s device=%s channels=%s passthrough=%s" % (c["path"], (" (profile %s)" % (c["profile"]["name"] or c["profile"]["id"])) if c["profile"] else "", c.get("audio",{}).get("devicetype","basic (default)"), c.get("audio",{}).get("device","auto (default)"), c.get("audio",{}).get("channels","2.0 (default)"), ",".join(k[12:] for k,v in sorted(c.get("audio",{}).items()) if k.startswith("passthrough.") and v) or "none") for c in d)' | jp_log_block INFO
    if pgrep -x jellyfin-desktop >/dev/null 2>&1 || pgrep -f 'org.jellyfin.JellyfinDesktop' >/dev/null 2>&1; then
        JP_JELLYFIN_RUNNING=1
        jp_warn "Jellyfin Desktop is running. Close it before changing settings: it saves its own settings on exit."
    else
        JP_JELLYFIN_RUNNING=0
    fi
}
