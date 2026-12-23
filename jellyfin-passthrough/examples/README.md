# Example configuration

These files show what `JellyfinPassthrough.sh --configure` writes for a GTX 1650
(HDMI audio at PCI `01:00.1`, receiver on HDMI port 0, receiver advertising
AC3, E-AC3, DTS, DTS-HD and TrueHD with 8-channel 192 kHz LPCM). Your PCI
address, port and formats may differ, so let the script write the real files.

| File | Real location |
| --- | --- |
| `51-titans-jellyfin-passthrough.conf` | `~/.config/wireplumber/wireplumber.conf.d/` |
| `jellyfin-desktop.conf.example.json` | the `"audio"` section of `~/.local/share/jellyfin-desktop/profiles/<id>/jellyfin-desktop.conf` |

Only the `"audio"` section is changed. The other sections and the `"version"`
number of your file are kept as they are (Jellyfin resets a file whose version
it does not expect). The version shown above is a placeholder.

With `--alsa-direct`, `"device"` becomes `"alsa/hdmi:CARD=NVidia,DEV=0"` instead
(the card id and DEV number come from `aplay -L` on your PC).
