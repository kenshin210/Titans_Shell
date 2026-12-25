# Jellyfin Desktop HDMI audio passthrough

`JellyfinPassthrough.sh` sets up Jellyfin Desktop to send Dolby and DTS audio
untouched (bitstream) over HDMI to an AV receiver, so the receiver decodes it.
It was written for the Titans HTPC: Arch Linux, an NVIDIA GTX 1650, PipeWire
with WirePlumber, and an AV receiver between the PC and the TV.

PipeWire stays in place. The tool removes nothing, disables no service, installs
no package and changes no system file. Every file it changes is in your home
folder and is backed up first, and `--rollback` puts everything back.

## Contents

1. [Requirements](#requirements)
2. [Quick start](#quick-start)
3. [What it changes](#what-it-changes)
4. [Commands and options](#commands-and-options)
5. [Formats and what to expect](#formats-and-what-to-expect)
6. [Testing each format](#testing-each-format)
7. [Bitstream, decoded PCM, stereo or server transcoding?](#bitstream-decoded-pcm-stereo-or-server-transcoding)
8. [Direct ALSA mode (TrueHD and DTS-HD MA fallback)](#direct-alsa-mode-truehd-and-dts-hd-ma-fallback)
9. [Troubleshooting](#troubleshooting)
10. [Undoing the changes](#undoing-the-changes)
11. [Files, logs and backups](#files-logs-and-backups)
12. [How it works](#how-it-works)

## Requirements

| Needed | Why | Arch package |
| --- | --- | --- |
| NVIDIA proprietary driver | HDMI audio on the GTX 1650 | `nvidia` or `nvidia-open` (plus `nvidia-utils`) |
| PipeWire 1.x and WirePlumber 0.5+ | audio server; the rule uses the 0.5 config format | `pipewire`, `pipewire-pulse`, `wireplumber` |
| ALSA tools | `aplay` lists the HDMI devices | `alsa-utils` |
| `lspci` | finds the GPU and its HDMI audio function | `pciutils` |
| Python 3 | reads ELD data, PipeWire's state and Jellyfin's JSON settings | `python` |
| Jellyfin Desktop | the player being configured | AUR `jellyfin-desktop`, or Flatpak `org.jellyfin.JellyfinDesktop` |
| mpv (optional) | only for `--test-file` | `mpv` |
| Zenity (optional) | only for `--gui` | `zenity` |

Jellyfin Desktop is not in the official Arch repositories. Install it from the
AUR (for example `yay -S jellyfin-desktop`) or from Flathub. The older
`jellyfin-media-player` is a different program and is not configured by this
tool.

Before running the tool:

1. Turn the receiver on, then the TV, and make sure the receiver shows the PC's
   HDMI input.
2. Start Jellyfin Desktop once, sign in to your server, then close it. That
   creates the settings file the tool edits.
3. Close Jellyfin Desktop. It saves its settings when it exits, so it would
   overwrite the changes if it were running.

## Quick start

In Titans Shell, open **Settings > Advanced Menu > Applications > Jellyfin
Audio**:

1. **Check Setup** detects everything and changes nothing.
2. **Apply Fix** first lists every planned change, then asks before making
   them. **Preview Changes** shows the same list without asking.
3. **Undo Last Fix** lists what the newest backup restores, then asks.

Or from a terminal in the Titans Shell folder:

```bash
bash JellyfinPassthrough.sh --check              # detect everything, change nothing
bash JellyfinPassthrough.sh --configure --dry-run  # show every planned change
bash JellyfinPassthrough.sh --configure          # apply (asks before each step)
```

Or choose an action in dialogs (uses `InstallerDialogs.sh`, like the other
Titans setup scripts):

```bash
bash JellyfinPassthrough.sh --gui
```

Then start Jellyfin Desktop, play something with a Dolby or DTS track and look
at the receiver's display (see [Testing each format](#testing-each-format)).

## What it changes

Three things, all per user. Each one is shown, with a diff, before you confirm:

1. **Jellyfin Desktop audio settings.** In every
   `~/.local/share/jellyfin-desktop/profiles/<id>/jellyfin-desktop.conf` (or the
   Flatpak equivalent under `~/.var/app/org.jellyfin.JellyfinDesktop/`), it sets
   only the `audio` section:
   - `devicetype` = `hdmi` (Jellyfin offers every passthrough format for HDMI)
   - `device` = the receiver's PipeWire sink, e.g.
     `pipewire/alsa_output.pci-0000_01_00.1.hdmi-surround71`
   - `channels` = what the receiver accepts as PCM (`7.1,5.1,2.0`, `5.1,2.0` or `2.0`)
   - `exclusive` = `false`
   - `passthrough.ac3/eac3/dts/dts-hd/truehd` = `true` for each format the
     receiver reports, `false` for the rest

   Other sections and the file's `version` number are kept, so Jellyfin
   does not reset the file. The same settings are under Jellyfin Desktop's
   *Settings > Client Settings > Audio*, where you can check or change them.
2. **A WirePlumber rule**,
   `~/.config/wireplumber/wireplumber.conf.d/51-titans-jellyfin-passthrough.conf`.
   It tells PipeWire that this GPU's HDMI sinks may accept those encoded formats
   (`iec958.codecs`), and that the best HDMI surround profile is preferred when
   the receiver reappears (after it or the TV is switched off and on). Normal
   desktop audio (PCM) keeps working. Other sound devices are not matched. Your
   own files in that folder are left alone.
3. **The HDMI card profile** is switched to that surround profile now, and
   WirePlumber is restarted (with your OK) so the rule loads. Desktop audio
   pauses for about a second.

Nothing is changed in `/etc`, nothing runs as root, and the tool refuses to
run as root.

## Commands and options

| Command | What it does |
| --- | --- |
| `--check` | Detects the system, dependencies, GPU, driver, HDMI ports, receiver capabilities (ELD), PipeWire and Jellyfin. If the tool has configured this PC before, it also checks that the configuration is still in place. Changes nothing. |
| `--configure` (default) | Detects everything, shows the plan, asks, backs up, applies, then validates. |
| `--test-file FILE` | Plays 15 seconds of FILE with mpv through the same output and reports whether a bitstream was opened. See [testing](#testing-each-format). |
| `--rollback [SET]` | Restores the newest backup set, or the one named. |
| `--list-backups` | Lists backup sets. |
| `--gui` | Picks one of the above in Zenity dialogs. |
| `jellyfin-passthrough/diagnose.sh` | Full read-only report: everything `--check` shows, plus `aplay -l/-L`, the raw ELD of each connected port, `wpctl status`, HDMI card profiles, `nvidia-smi`, the installed rule and backups. Attach its log when asking for help. |

| Option | Meaning |
| --- | --- |
| `--dry-run` | Shows every change, including the full WirePlumber rule and the Jellyfin diff, without writing anything. |
| `--alsa-direct` | Jellyfin outputs straight to the ALSA HDMI device instead of PipeWire. See [Direct ALSA mode](#direct-alsa-mode-truehd-and-dts-hd-ma-fallback). |
| `--codecs LIST` | Use these formats instead of what the receiver reports, e.g. `ac3,eac3,dts`. Choices: `ac3 eac3 dts dts-hd truehd`. Only use it if you know the receiver supports them. |
| `--port N` | HDMI port to use when more than one has something connected. |
| `--gpu-vendor HEX` | PCI vendor of the GPU (`0x10de` NVIDIA, the default; `0x1002` AMD; `0x8086` Intel). Only for testing on other PCs. |
| `--yes` | Answers yes to every question (for scripted use). Without it and without a terminal, the answer is no. |

The tool never guesses the HDMI device number. It uses the port PipeWire
reports as connected and the receiver's own ELD report. When it cannot tell
which port to use, it stops and asks for `--port`.

## Formats and what to expect

Which formats are bitstreamed depends on what the receiver reports in its ELD.
The tool reads that report and turns on only those formats.

| Source audio | Sent as | Receiver should show |
| --- | --- | --- |
| Dolby Digital (AC3) | bitstream | Dolby Digital |
| Dolby Digital Plus (E-AC3), incl. Atmos in E-AC3 | bitstream | Dolby Digital+ / Dolby Atmos |
| Dolby TrueHD, incl. Atmos | bitstream (needs HDMI high bit rate) | Dolby TrueHD / Dolby Atmos |
| DTS | bitstream | DTS |
| DTS-HD MA / HR, incl. DTS:X | bitstream (needs HDMI high bit rate) | DTS-HD MA / DTS:X |
| AAC, FLAC, Opus, Vorbis, MP3, LPCM | decoded on the PC, sent as multichannel PCM | PCM / Multi Ch In, with the source's channel count |

Notes:

- Atmos and DTS:X are extensions carried inside TrueHD, E-AC3 and DTS-HD MA.
  There are no separate settings for them. If the core format is
  bitstreamed, the receiver sees the extension.
- TrueHD and DTS-HD MA need HDMI high bit rate audio (8 channels at 192 kHz).
  If the receiver does not report 8-channel 192 kHz PCM, the tool leaves those
  two off and says why. With DTS-HD off, those tracks still send their DTS core.
- PipeWire's own passthrough of AC3, E-AC3 and DTS is reliable. TrueHD and
  DTS-HD MA through PipeWire are reported to fail on some systems (silence,
  stutter or a fallback to PCM). If that happens, use
  [Direct ALSA mode](#direct-alsa-mode-truehd-and-dts-hd-ma-fallback).
- A TV connected without the receiver usually reports only stereo PCM, or PCM
  and AC3. The tool then configures only what the TV reports.

## Testing each format

Use short clips with a known audio format, for example from the Kodi sample
wiki or your own rips. For each one:

1. **Quick test without Jellyfin** (after `--configure`):

   ```bash
   bash JellyfinPassthrough.sh --test-file ~/Videos/sample-truehd.mkv
   ```

   The report says either `Linux sent the audio as a bitstream (spdif-truehd)`,
   or that it was decoded to PCM and with how many channels. Add `--alsa-direct`
   to test the direct ALSA route instead.
2. **Test in Jellyfin.** Play the same file from your server in Jellyfin
   Desktop. Check two places:
   - **The receiver's display or info screen.** This is the real proof. It
     should show the format from the table above, not "PCM" or "Multi Ch In".
   - **Jellyfin's playback info.** Open *Playback Info* (or *Stats for Nerds*)
     during playback. It should say *Direct playing* or *Direct streaming*,
     with the original audio codec. *Transcoding* with the audio reason means
     the server converted the audio, and nothing can be bitstreamed (see the
     next section).

Checklist:

| Test clip | Expected on the receiver |
| --- | --- |
| AC3 5.1 | Dolby Digital 5.1 |
| E-AC3 5.1 / Atmos | Dolby Digital+ (Atmos if present) |
| TrueHD 7.1 / Atmos | Dolby TrueHD (Atmos if present) |
| DTS 5.1 | DTS |
| DTS-HD MA 7.1 / DTS:X | DTS-HD MA (DTS:X if present) |
| AAC 5.1 or FLAC 5.1 | PCM / Multi Ch In, 5.1 channels |
| Stereo AAC or MP3 | PCM 2.0 (the receiver may upmix it) |

## Bitstream, decoded PCM, stereo or server transcoding?

| What you see | What it means | What to do |
| --- | --- | --- |
| Receiver shows Dolby/DTS | Bitstream works | Nothing |
| Receiver shows PCM / Multi Ch with 6 or 8 channels on a Dolby/DTS file | Jellyfin decoded it on the PC. That format is not enabled, or PipeWire refused it | Run `--check`. Check that the format is on in *Client Settings > Audio*. For TrueHD/DTS-HD, try `--alsa-direct` |
| Receiver shows PCM 2.0 on a surround file | Stereo downmix: channels set to 2.0, or the stereo HDMI profile is active | Run `--check`; reconfigure; check that the receiver (not only the TV) is connected |
| Playback info shows *Transcoding* (audio) | The server converted the audio before sending it | In Jellyfin, check the client's audio settings, and that the server user is allowed direct play. Bitstreaming is impossible while the server transcodes audio |
| Silence on Dolby/DTS, PCM works | The receiver or HDMI path rejects the bitstream, often TrueHD/DTS-HD through PipeWire | Try `--alsa-direct`. Check the receiver's input is set to HDMI (not ARC/optical). Check the receiver's HDMI audio settings (e.g. "HDMI audio out" set to AMP, not TV) |

## Direct ALSA mode (TrueHD and DTS-HD MA fallback)

```bash
bash JellyfinPassthrough.sh --configure --alsa-direct
```

This writes the same WirePlumber rule, but points Jellyfin at the ALSA HDMI
device itself (`alsa/hdmi:CARD=<card>,DEV=<port>`, taken from what is connected,
never guessed). mpv then talks to the hardware without PipeWire in between,
which is the most reliable route for TrueHD and DTS-HD MA.

Things to know:

- PipeWire keeps running. An HDMI device can only be used by one program at a
  time, though. PipeWire releases an idle HDMI sink after a few seconds, so
  Jellyfin can open it. If something is still playing through the HDMI sink
  (for example Titans Shell navigation sounds, or a browser tab), Jellyfin
  can't open it and falls back to automatic output.
- For an HTPC where all sound goes through the receiver, the PipeWire route
  (the default) is simpler. Try ALSA direct only if TrueHD/DTS-HD fail there.
- To switch back, run `--configure` again without `--alsa-direct`, or
  `--rollback`.

## Troubleshooting

**"No NVIDIA GPU found" or "the HDMI audio function is missing".**
The GTX 1650's HDMI audio is a second PCI function (`01:00.1` on most boards).
On some NVIDIA cards it is hidden when no HDMI device is powered on at boot.
Power the receiver and TV on before the PC, or reboot with them on. Check with
`lspci -nn | grep -i nvidia`: there should be an *Audio device* line using
`snd_hda_intel` (`lspci -k`). The tool does not change kernel or PCI settings.

**"nouveau is loaded".**
The open-source nouveau driver does not do HDMI audio well on this card. Install
the proprietary driver (`nvidia` or `nvidia-open` with `nvidia-utils`) and
reboot. The tool only reports this. It never installs or removes drivers.

**"No HDMI port reports a connected device".**
Turn the receiver and TV on, check that the receiver is on the PC's input, and
run `--check` again. A receiver in standby with HDMI pass-through may still not
report itself to the PC.

**"The receiver/TV is not reporting its audio capabilities (no valid ELD)".**
Turn the receiver on before the TV. Unplug and replug the HDMI cable at the PC.
Check the receiver's HDMI settings (audio output set to AMP, not TV). `diagnose.sh`
shows the raw ELD files from `/proc/asound/card*/eld#*`.

**Only stereo PCM is reported (e.g. the TV's name appears).**
The PC sees the TV, not the receiver. Connect PC > receiver > TV. If the PC is
connected straight to the TV, set the TV's ARC/eARC output to passthrough. Even
then, TVs usually report only what they pass on themselves.

**Validation says a codec is not enabled on the sink.**
The WirePlumber rule did not load. Check that WirePlumber is version 0.5 or
newer (`wireplumber --version`), and that the file exists in
`~/.config/wireplumber/wireplumber.conf.d/`. Then run
`systemctl --user restart wireplumber` and `--check` again. A file with a
syntax error is reported by `journalctl --user -u wireplumber -b`.

**The profile changes back to stereo after the receiver is switched off and on.**
The rule's profile priorities should prevent this. If WirePlumber had already
stored a profile for this device, pick the surround profile once in *System
Settings > Sound* (or with `wpctl set-profile`). WirePlumber then remembers it.

**Jellyfin settings went back to the old values.**
Jellyfin Desktop was running during `--configure` and saved its own settings on
exit. Close it and run `--configure` again. The tool refuses to apply while it
detects Jellyfin running.

**Jellyfin reset all its settings and a `.broken` file appeared.**
Jellyfin does that when the settings file's version does not match. The tool
keeps the version number, so this should not be caused by it. Restore with
`--rollback`, and report the `jellyfin-desktop.conf.broken` file.

**Sound works, but a few seconds of audio are lost at the start of a track.**
Many receivers need a moment to lock onto a new bitstream format. That is normal
receiver behaviour, not a configuration fault.

## Undoing the changes

```bash
bash JellyfinPassthrough.sh --list-backups
bash JellyfinPassthrough.sh --rollback              # newest backup set
bash JellyfinPassthrough.sh --rollback 20260101-120000
```

Rollback restores each backed-up Jellyfin settings file byte for byte (with its
original permissions). It deletes the WirePlumber rule if the tool created it,
restarts WirePlumber (with your OK), and switches the HDMI card back to the
profile it had before. A restored set is renamed `<set>.restored` so it is not
restored twice.

To remove the tool's effect by hand: delete
`~/.config/wireplumber/wireplumber.conf.d/51-titans-jellyfin-passthrough.conf`,
run `systemctl --user restart wireplumber`, and set *Client Settings > Audio*
in Jellyfin Desktop back to *Basic*.

## Files, logs and backups

| Path | Contents |
| --- | --- |
| `JellyfinPassthrough.sh` | Main script (entry point, GUI menu) |
| `jellyfin-passthrough/diagnose.sh` | Read-only diagnostic report |
| `jellyfin-passthrough/lib/common.sh` | Logging, confirmations, dry run, backups, restore |
| `jellyfin-passthrough/lib/detect.sh` | System, dependency, GPU, driver, PipeWire, HDMI and Jellyfin detection |
| `jellyfin-passthrough/lib/configure.sh` | Plan, apply, validate, test playback, rollback |
| `jellyfin-passthrough/lib/jp_helper.py` | Reads ELD, `pw-dump` and Jellyfin's JSON; writes the rule and settings |
| `jellyfin-passthrough/examples/` | Example WirePlumber rule and Jellyfin audio section |
| `~/.local/state/titans-jellyfin-passthrough/logs/` | One detailed log per run |
| `~/.local/state/titans-jellyfin-passthrough/backups/<time>/` | Backed-up files, `manifest.tsv`, the previous card profile |

## How it works

1. **Detect.** It reads `lspci` for the GPU and its HDMI audio function, and
   the driver from `/proc/driver/nvidia/version` (or `nvidia-smi`). Versions of
   PipeWire and WirePlumber come from the running services. The ELD in
   `/proc/asound/card*/eld#*` is the receiver's own list of audio formats,
   channel counts and sample rates. `pw-dump` gives the HDMI device, its
   profiles, which port is connected, and its sinks.
2. **Plan.** It picks the connected port and that port's ELD. From the ELD it
   chooses the formats to bitstream and the best profile the receiver can
   take: 7.1, 5.1 or stereo PCM (`output:hdmi-surround71[-extraN]` and so on).
   The sink name is derived from those.
3. **Apply.** It backs up every file first and writes atomically (temporary
   file, then rename). It sets Jellyfin's `audio` section, which Jellyfin
   passes to its built-in mpv as `audio-device`, `audio-spdif` and
   `audio-channels`. It writes the WirePlumber rule (`monitor.alsa.rules`
   setting `iec958.codecs`, and `device.profile.priority.rules`), switches the
   profile and restarts WirePlumber.
4. **Validate.** It reads PipeWire again, checks that the profile is active and
   that the sink lists the chosen formats, then shows Jellyfin's resulting
   settings.

Jellyfin Desktop sets mpv's audio options itself, so `mpv.conf` cannot be used
for them. Jellyfin's own settings file is the right place.

### Testing the tool on another PC

On a PC without an NVIDIA card, pass the vendor of that PC's GPU:

```bash
bash JellyfinPassthrough.sh --check --gpu-vendor 0x1002
bash jellyfin-passthrough/diagnose.sh --gpu-vendor 0x1002
```

A monitor without speakers reports only stereo PCM, so `--configure` stops
with "nothing can be bitstreamed". That is the correct result.
