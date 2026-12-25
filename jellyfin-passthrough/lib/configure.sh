# shellcheck shell=bash
# Configuration, validation and rollback. Everything here is per-user
# (~/.config and ~/.local/share); nothing outside the home folder changes.

JP_WP_FRAGMENT="${XDG_CONFIG_HOME:-$HOME/.config}/wireplumber/wireplumber.conf.d/51-titans-jellyfin-passthrough.conf"
JP_ALSA_DIRECT=${JP_ALSA_DIRECT:-0}
JP_CODECS_OVERRIDE="${JP_CODECS_OVERRIDE:-}"
JP_PASSTHROUGH_KEYS=(ac3 eac3 dts dts-hd truehd)

# Codecs to bitstream: from the receiver's ELD, or --codecs when given.
jp_selected_codecs() {
    if [[ -n "$JP_CODECS_OVERRIDE" ]]; then
        printf '%s' "$JP_CODECS_OVERRIDE"
    else
        jp_json "$JP_PLAN_JSON" '",".join(d["passthrough"])'
    fi
}

jp_validate_codec_list() {
    local codec
    IFS=, read -r -a _codecs <<< "$1"
    for codec in "${_codecs[@]}"; do
        [[ " ${JP_PASSTHROUGH_KEYS[*]} " == *" $codec "* ]] || jp_die "Unknown codec '$codec' (use: ${JP_PASSTHROUGH_KEYS[*]})."
    done
}

jp_jellyfin_audio_json() {
    local codecs="$1" device
    if (( JP_ALSA_DIRECT )); then
        device="alsa/$(jp_json "$JP_PLAN_JSON" 'd["alsa_direct_device"]')"
    else
        device="pipewire/$(jp_json "$JP_PLAN_JSON" 'd["sink_name"]')"
    fi
    python3 -I -B -c 'import json,sys
codecs=set(filter(None, sys.argv[3].split(",")))
audio={"devicetype":"hdmi","device":sys.argv[1],"channels":sys.argv[2],"exclusive":False}
for key in ("ac3","eac3","dts","dts-hd","truehd"):
    audio["passthrough."+key]=key in codecs
print(json.dumps(audio))' "$device" "$(jp_json "$JP_PLAN_JSON" 'd["channels"]')" "$codecs"
}

jp_describe_plan() {
    local codecs="$1" audio="$2"
    jp_step "Planned changes"
    jp_info "1. Jellyfin Desktop audio settings (each jellyfin-desktop.conf found, backed up first):"
    local path
    while IFS= read -r path; do
        [[ -n "$path" ]] || continue
        jp_info "   $path"
        "${JP_HELPER[@]}" jellyfin-preview "$path" "$audio" | jp_log_block INFO
    done < <(jp_json "$JP_JELLYFIN_CONFS" '"\n".join(c["path"] for c in d if "error" not in c)')
    jp_info "   Device type HDMI unlocks every passthrough format; channels follow the receiver's PCM limit."
    if (( JP_ALSA_DIRECT )); then
        jp_info "   Output: direct ALSA ($(jp_json "$JP_PLAN_JSON" 'd["alsa_direct_device"]')). Jellyfin bypasses PipeWire;"
        jp_info "   PipeWire keeps running and must leave the HDMI device idle while Jellyfin plays."
    else
        jp_info "   Output: PipeWire sink $(jp_json "$JP_PLAN_JSON" 'd["sink_name"]')."
    fi
    jp_info "2. WirePlumber rule $JP_WP_FRAGMENT:"
    jp_info "   lets this GPU's HDMI sinks accept PCM + ${codecs:-no encoded formats}, and prefers"
    jp_info "   $(jp_json "$JP_PLAN_JSON" '", ".join(d["profiles"])') when the receiver reappears."
    jp_info "3. Switch the HDMI card profile to $(jp_json "$JP_PLAN_JSON" 'd["target_profile"]') now (currently $(jp_json "$JP_PLAN_JSON" 'd["active_profile"]')),"
    jp_info "   then restart WirePlumber so the rule loads (desktop audio pauses for about a second)."
    jp_info "No PipeWire/WirePlumber package or service is removed or disabled, and no system files change."
}

jp_apply() {
    local codecs audio
    codecs="$(jp_selected_codecs)"
    jp_validate_codec_list "$codecs"
    if [[ -z "$codecs" ]]; then
        jp_error "No Dolby/DTS format can be bitstreamed to the connected device, so passthrough has nothing to do."
        jp_error "Connect and power on the receiver, or pass --codecs to override the receiver's report."
        return 1
    fi
    if [[ -n "$JP_CODECS_OVERRIDE" ]]; then
        jp_warn "Using --codecs $codecs instead of what the receiver advertises."
    fi
    if (( JP_ALSA_DIRECT )) && [[ -z "$(jp_json "$JP_PLAN_JSON" 'd["alsa_direct_device"]')" ]]; then
        jp_die "No ALSA HDMI device matches the connected port; direct ALSA mode is unavailable."
    fi
    if (( JP_JELLYFIN_RUNNING )) && (( ! JP_DRY_RUN )); then
        jp_die "Close Jellyfin Desktop first; it would overwrite the new settings when it exits."
    fi
    audio="$(jp_jellyfin_audio_json "$codecs")"
    jp_describe_plan "$codecs" "$audio"
    if (( JP_DRY_RUN )); then
        jp_write_file "$JP_WP_FRAGMENT" "$(jp_wp_fragment_text "$codecs")"
        jp_info "Dry run: nothing was changed."
        return 0
    fi
    jp_confirm "Apply these changes for Jellyfin HDMI passthrough?" || { jp_info "Nothing was changed."; return 0; }

    jp_begin_backup
    # Remember the card profile so rollback can switch back to it.
    printf '%s\t%s\n' "$(jp_json "$JP_PLAN_JSON" 'd["device_name"]')" \
        "$(jp_json "$JP_PLAN_JSON" 'd["active_profile"]')" > "$JP_BACKUP_DIR/profile.tsv"
    jp_step "Jellyfin Desktop settings"
    local path
    while IFS= read -r path; do
        [[ -n "$path" ]] || continue
        jp_backup_file "$path"
        "${JP_HELPER[@]}" jellyfin-set "$path" "$audio" >/dev/null || jp_die "Could not update $path"
        jp_ok "Updated $path"
    done < <(jp_json "$JP_JELLYFIN_CONFS" '"\n".join(c["path"] for c in d if "error" not in c)')

    jp_step "WirePlumber rule"
    jp_write_file "$JP_WP_FRAGMENT" "$(jp_wp_fragment_text "$codecs")"

    jp_step "Apply the HDMI profile"
    local device_id index target
    device_id="$(jp_json "$JP_PLAN_JSON" 'd["device_id"]')"
    target="$(jp_json "$JP_PLAN_JSON" 'd["target_profile"]')"
    index="$(jp_json "$JP_PLAN_JSON" "d['profile_indexes']['$target']")"
    if [[ "$(jp_json "$JP_PLAN_JSON" 'd["active_profile"]')" != "$target" ]]; then
        jp_run wpctl set-profile "$device_id" "$index" || jp_warn "Could not switch the profile now; WirePlumber picks it on the next reconnect."
    fi
    jp_restart_wireplumber "$(jp_json "$JP_PLAN_JSON" 'd.get("sink_name") or ""')"
    jp_validate || true
    jp_info "Backup of the previous settings: $JP_BACKUP_DIR (undo with --rollback)."
}

jp_wp_fragment_text() {
    "${JP_HELPER[@]}" wp-fragment \
        --device-name "$(jp_json "$JP_PLAN_JSON" 'd["device_name"]')" \
        --device-description "$(jp_json "$JP_PLAN_JSON" 'd["device_description"]')" \
        --node-prefix "$(jp_json "$JP_PLAN_JSON" 'd["node_prefix"]')" \
        --codecs "$1" \
        --profiles "$(jp_json "$JP_PLAN_JSON" '",".join(d["profiles"])')"
}

# jp_restart_wireplumber [SINK]: restart, then wait for SINK (if given) to reappear.
jp_restart_wireplumber() {
    local sink="${1:-}" tries
    if ! jp_confirm "Restart WirePlumber now so the change takes effect? (desktop audio pauses briefly)"; then
        jp_warn "WirePlumber was not restarted; the change applies at the next login."
        return 0
    fi
    jp_run systemctl --user restart wireplumber.service || { jp_error "WirePlumber restart failed."; return 1; }
    (( JP_DRY_RUN )) && return 0
    [[ -n "$sink" ]] || { sleep 2; jp_ok "WirePlumber restarted."; return 0; }
    for tries in $(seq 1 20); do
        if pw-dump 2>/dev/null | grep -qF "\"node.name\": \"$sink\""; then
            jp_ok "WirePlumber restarted."
            return 0
        fi
        sleep 0.5
    done
    jp_warn "The HDMI sink $sink did not reappear within 10 seconds after the restart."
}

# Check the running system against the plan. Returns non-zero on failure.
jp_validate() {
    jp_step "Validation"
    local failures=0 devices sink target codecs
    sink="$(jp_json "$JP_PLAN_JSON" 'd.get("sink_name")')"
    target="$(jp_json "$JP_PLAN_JSON" 'd.get("target_profile")')"
    codecs="$(jp_selected_codecs)"
    devices="$("${JP_HELPER[@]}" pipewire --vendor "$JP_VENDOR")"
    local active
    active="$(jp_json "$devices" 'd[0]["active_profile"]')"
    if [[ "$active" == "$target" ]]; then
        jp_ok "HDMI profile $target is active."
    else
        jp_error "HDMI profile is $active, expected $target."
        failures=$((failures + 1))
    fi
    local accepted
    accepted="$(jp_json "$devices" "[s for s in d[0]['sinks'] if s['name']=='$sink'][0]['iec958_codecs']")"
    if [[ -z "$accepted" ]]; then
        jp_error "HDMI sink $sink not found."
        failures=$((failures + 1))
    else
        jp_info "Sink $sink accepts: $accepted"
        local codec name
        IFS=, read -r -a _codecs <<< "$codecs"
        for codec in "${_codecs[@]}"; do
            name="$(python3 -I -B -c 'import sys; print({"ac3":"AC3","eac3":"EAC3","dts":"DTS","dts-hd":"DTSHD","truehd":"TRUEHD"}[sys.argv[1]])' "$codec")"
            if grep -q "\"$name\"" <<< "$accepted"; then
                jp_ok "  $codec passthrough enabled on the sink"
            else
                jp_error "  $codec is not enabled on the sink (WirePlumber rule not loaded?)"
                failures=$((failures + 1))
            fi
        done
    fi
    local confs
    confs="$("${JP_HELPER[@]}" jellyfin-find)"
    jp_json "$confs" '"\n".join("%s: devicetype=%s device=%s channels=%s passthrough=%s" % (c["path"], c.get("audio",{}).get("devicetype"), c.get("audio",{}).get("device"), c.get("audio",{}).get("channels"), ",".join(k[12:] for k,v in sorted(c.get("audio",{}).items()) if k.startswith("passthrough.") and v) or "none") for c in d)' | jp_log_block INFO
    if (( failures )); then
        jp_error "Validation found $failures problem(s)."
        return 1
    fi
    jp_ok "Configuration is in place. Play test media and read the format on the receiver's display."
}

# Play a file through mpv with the same output settings and report what the
# audio output actually opened (spdif-* = bitstream, otherwise PCM).
jp_test_file() {
    local file="$1"
    [[ -r "$file" ]] || jp_die "Cannot read test file $file"
    command -v mpv >/dev/null 2>&1 || jp_die "mpv is needed for --test-file."
    local device codecs log
    if (( JP_ALSA_DIRECT )); then
        device="alsa/$(jp_json "$JP_PLAN_JSON" 'd["alsa_direct_device"]')"
    else
        device="pipewire/$(jp_json "$JP_PLAN_JSON" 'd["sink_name"]')"
    fi
    codecs="$(jp_selected_codecs)"
    log="$(mktemp --suffix=.log)"
    jp_step "Test playback: $(basename -- "$file")"
    jp_info "mpv --audio-device=$device --audio-spdif=$codecs (15 seconds, no video)"
    mpv --no-config --vo=null --no-terminal --length=15 --audio-device="$device" \
        --audio-spdif="$codecs" --audio-channels="$(jp_json "$JP_PLAN_JSON" 'd["channels"]')" \
        --msg-level=all=v --log-file="$log" -- "$file" || jp_warn "mpv exited with an error."
    local result
    result="$("${JP_HELPER[@]}" mpv-result "$log")"
    jp_json "$result" '"\n".join(d["ao_lines"])' | jp_log_block INFO
    local spdif
    spdif="$(jp_json "$result" '", ".join(d["spdif_formats"])')"
    if [[ -n "$spdif" ]]; then
        jp_ok "Linux sent the audio as a bitstream ($spdif). The receiver's display should show that format."
    else
        jp_info "No bitstream was opened: the audio was decoded to PCM (expected for AAC, FLAC and PCM sources,"
        jp_info "or for formats not in --audio-spdif). Check the channel count above."
    fi
    jp_json "$result" '"\n".join(d["errors"])' | jp_log_block WARN
    cp -- "$log" "$JP_LOG_DIR/" 2>/dev/null || true
    rm -f -- "$log"
}

jp_rollback() {
    local set="${1:-}"
    jp_step "Rollback"
    local sets
    sets="$(jp_list_backups)"
    if [[ -z "$sets" ]]; then
        jp_info "There are no backups to restore."
        return 0
    fi
    printf '%s\n' "$sets" | jp_log_block INFO
    [[ -n "$set" ]] || set="$(tail -n 1 <<< "$sets")"
    jp_info "Restoring $set:"
    sed 's/\t/  <-  /' "$JP_BACKUP_ROOT/$set/manifest.tsv" | jp_log_block INFO
    if pgrep -x jellyfin-desktop >/dev/null 2>&1 && (( ! JP_DRY_RUN )); then
        jp_die "Close Jellyfin Desktop first; it would overwrite the restored settings when it exits."
    fi
    jp_confirm "Restore the files from backup $set?" || { jp_info "Nothing was changed."; return 0; }
    local profile_file="$JP_BACKUP_ROOT/$set/profile.tsv"
    jp_restore_backup "$set"
    jp_restart_wireplumber
    if [[ -f "$JP_BACKUP_ROOT/$set.restored/profile.tsv" ]]; then
        profile_file="$JP_BACKUP_ROOT/$set.restored/profile.tsv"
    fi
    if [[ -f "$profile_file" ]]; then
        local device_name profile devices device_id index
        IFS=$'\t' read -r device_name profile < "$profile_file"
        devices="$("${JP_HELPER[@]}" pipewire)"
        device_id="$(jp_json "$devices" "[x['id'] for x in d if x['name']=='$device_name'][0]")"
        index="$(jp_json "$devices" "[p['index'] for x in d if x['name']=='$device_name' for p in x['profiles'] if p['name']=='$profile'][0]")"
        if [[ -n "$device_id" && -n "$index" ]]; then
            jp_run wpctl set-profile "$device_id" "$index" && jp_ok "HDMI profile set back to $profile."
        else
            jp_warn "Could not switch the HDMI profile back to $profile; choose it in System Settings > Sound."
        fi
    fi
}
