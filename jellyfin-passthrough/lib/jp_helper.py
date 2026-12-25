#!/usr/bin/env python3
"""Parsing and JSON helpers for the Jellyfin HDMI passthrough scripts.

Bash drives the workflow; this helper does the parts that need real parsing:
HDMI ELD data from /proc/asound, the PipeWire object graph from pw-dump, and
Jellyfin Desktop's JSON settings file. Every subcommand prints JSON (or plain
text for config fragments) on stdout and never changes anything unless the
subcommand name says so (jellyfin-set).
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# ELD short audio descriptor coding types (CEA-861) as printed by the kernel.
ELD_CODECS = {
    1: "LPCM", 2: "AC3", 3: "MPEG1", 4: "MP3", 5: "MPEG2", 6: "AAC-LC", 7: "DTS",
    8: "ATRAC", 9: "DSD", 10: "EAC3", 11: "DTS-HD", 12: "TRUEHD", 13: "DST", 14: "WMAPRO",
}
# Codecs mpv/Jellyfin can bitstream, keyed by ELD name.
PASSTHROUGH_KEYS = {"AC3": "ac3", "EAC3": "eac3", "DTS": "dts", "DTS-HD": "dts-hd", "TRUEHD": "truehd"}
# PipeWire iec958.codecs names (pipewire-props(7)).
IEC958_NAMES = {"ac3": "AC3", "eac3": "EAC3", "dts": "DTS", "dts-hd": "DTSHD", "truehd": "TRUEHD"}
PROFILE_ID = re.compile(r"^[0-9a-f]{32}$")


def read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# ---------------------------------------------------------------- ALSA / ELD
def alsa_cards():
    """All sound cards with their PCI vendor, id and HDMI PCM devices."""
    cards = []
    for card_dir in sorted(Path("/proc/asound").glob("card[0-9]*")):
        number = int(card_dir.name[4:])
        sys_dev = Path(f"/sys/class/sound/card{number}/device")
        vendor = read_text(sys_dev / "vendor").strip().lower()
        try:
            pci = os.path.basename(os.path.realpath(sys_dev))
        except OSError:
            pci = ""
        driver = os.path.basename(os.path.realpath(sys_dev / "driver")) if (sys_dev / "driver").exists() else ""
        hdmi_pcms = []
        for pcm in sorted(card_dir.glob("pcm*p"), key=lambda p: int(p.name[3:-1])):
            info = read_text(pcm / "info")
            name = re.search(r"^name: (.*)$", info, re.M)
            if name and "HDMI" in name.group(1).upper():
                hdmi_pcms.append({"device": int(pcm.name[3:-1]), "name": name.group(1).strip()})
        # ALSA's hdmi:CARD=x,DEV=n names count HDMI PCMs in device order.
        for index, pcm in enumerate(hdmi_pcms):
            pcm["alsa_dev_index"] = index
        cards.append({
            "card": number,
            "id": read_text(card_dir / "id").strip(),
            "vendor": vendor,
            "pci": pci,
            "driver": driver,
            "hdmi_pcms": hdmi_pcms,
            "elds": parse_elds(card_dir),
        })
    return cards


def parse_elds(card_dir):
    """Parse every eld#codec.pin file of a card."""
    elds = []
    for path in sorted(card_dir.glob("eld#*")):
        fields = {}
        for line in read_text(path).splitlines():
            if "\t" in line:
                key, value = line.split("\t", 1)
                fields[key.strip()] = value.strip()
        sads = []
        for index in range(int(fields.get("sad_count", "0") or 0)):
            coding = fields.get(f"sad{index}_coding_type", "")
            code = re.search(r"\[0x([0-9a-f]+)\]", coding)
            code = int(code.group(1), 16) if code else 0
            rates = [int(r) for r in re.findall(r"\b(\d{5,6})\b", fields.get(f"sad{index}_rates", ""))]
            bits = [int(b) for b in re.findall(r"\b(16|20|24)\b", fields.get(f"sad{index}_bits", ""))]
            sads.append({
                "codec": ELD_CODECS.get(code, coding or "unknown"),
                "raw": coding,
                "channels": int(fields.get(f"sad{index}_channels", "0") or 0),
                "rates": rates,
                "bits": bits,
            })
        elds.append({
            "file": str(path),
            "pin": path.name[4:],
            "present": fields.get("monitor_present") == "1",
            "valid": fields.get("eld_valid") == "1",
            "monitor_name": fields.get("monitor_name", ""),
            "connection": fields.get("connection_type", ""),
            "sads": sads,
        })
    return elds


def eld_summary(eld):
    """Derive passthrough codecs and PCM limits from one ELD."""
    codecs = {sad["codec"] for sad in eld["sads"]}
    lpcm = [sad for sad in eld["sads"] if sad["codec"] == "LPCM"]
    max_pcm_channels = max((sad["channels"] for sad in lpcm), default=2)
    max_pcm_rate = max((max(sad["rates"], default=48000) for sad in lpcm), default=48000)
    passthrough = [key for name, key in PASSTHROUGH_KEYS.items() if name in codecs]
    if "dts-hd" in passthrough and "dts" not in passthrough:
        passthrough.append("dts")  # DTS-HD streams always carry a DTS core.
    notes = []
    hbr_ok = max_pcm_channels >= 8 and max_pcm_rate >= 192000
    for key in ("truehd", "dts-hd"):
        if key in passthrough and not hbr_ok:
            notes.append(f"{key} is advertised but 8-channel 192 kHz LPCM is not, so HDMI high bit rate "
                         "audio may be unavailable; it was left out.")
            passthrough.remove(key)
    return {
        "codecs": sorted(codecs),
        "passthrough": [k for k in ("ac3", "eac3", "dts", "dts-hd", "truehd") if k in passthrough],
        "max_pcm_channels": max_pcm_channels,
        "max_pcm_rate": max_pcm_rate,
        "hbr_capable": hbr_ok,
        "notes": notes,
    }


def cmd_alsa(args):
    cards = alsa_cards()
    if args.vendor:
        cards = [c for c in cards if c["vendor"] == args.vendor.lower()]
    for card in cards:
        for eld in card["elds"]:
            if eld["present"] and eld["valid"]:
                eld["summary"] = eld_summary(eld)
    print(json.dumps(cards, indent=2))


# ---------------------------------------------------------------- PipeWire
def pw_dump(path):
    if path:
        return json.loads(Path(path).read_text())
    output = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=15, check=True).stdout
    return json.loads(output)


def params(obj, name):
    return ((obj.get("info") or {}).get("params") or {}).get(name) or []


def cmd_pipewire(args):
    """HDMI devices of one GPU vendor, their profiles, routes and sink nodes."""
    objects = pw_dump(args.dump)
    vendor = (args.vendor or "").lower()
    devices = []
    for obj in objects:
        if obj.get("type") != "PipeWire:Interface:Device":
            continue
        props = (obj.get("info") or {}).get("props") or {}
        if props.get("device.api") != "alsa":
            continue
        if vendor and str(props.get("device.vendor.id", "")).lower() != vendor:
            continue
        profiles = [{
            "index": p.get("index"), "name": p.get("name"), "description": p.get("description"),
            "available": p.get("available"), "priority": p.get("priority"),
        } for p in params(obj, "EnumProfile")]
        active = params(obj, "Profile")
        routes = [{
            "name": r.get("name"), "description": r.get("description"),
            "available": r.get("available"), "direction": r.get("direction"),
        } for r in params(obj, "EnumRoute")]
        devices.append({
            "id": obj.get("id"),
            "name": props.get("device.name"),
            "description": props.get("device.description") or props.get("device.nick"),
            "bus_path": props.get("device.bus-path"),
            "alsa_card": props.get("api.alsa.card"),
            "vendor": props.get("device.vendor.id"),
            "product": props.get("device.product.name"),
            "active_profile": active[0].get("name") if active else None,
            "profiles": [p for p in profiles if str(p["name"]).startswith(("output:hdmi", "off"))],
            "hdmi_routes": [r for r in routes if "hdmi" in str(r["name"]).lower()],
            "sinks": [],
        })
    by_id = {d["id"]: d for d in devices}
    for obj in objects:
        if obj.get("type") != "PipeWire:Interface:Node":
            continue
        props = (obj.get("info") or {}).get("props") or {}
        device = by_id.get(props.get("device.id"))
        if device is None or props.get("media.class") != "Audio/Sink":
            continue
        node_props = params(obj, "Props")
        codecs = None
        for entry in node_props:
            if "iec958Codecs" in entry:
                codecs = entry["iec958Codecs"]
        device["sinks"].append({
            "id": obj.get("id"),
            "name": props.get("node.name"),
            "description": props.get("node.description"),
            "alsa_card": props.get("alsa.card") or props.get("api.alsa.pcm.card"),
            "alsa_device": props.get("alsa.device") or props.get("api.alsa.pcm.device"),
            "alsa_path": props.get("api.alsa.path"),
            "profile_name": props.get("device.profile.name"),
            "channels": props.get("audio.channels"),
            "iec958_codecs": codecs,
            "configured_iec958": props.get("iec958.codecs"),
            "state": (obj.get("info") or {}).get("state"),
        })
    print(json.dumps(devices, indent=2))


def cmd_wp_fragment(args):
    """WirePlumber 0.5 fragment: IEC958 codecs on the HDMI sinks, HDMI profile preference."""
    codecs = ["PCM"] + [IEC958_NAMES[c] for c in args.codecs.split(",") if c in IEC958_NAMES]
    profiles = [p for p in args.profiles.split(",") if p]
    quote = lambda items: " ".join(json.dumps(i) for i in items)  # noqa: E731
    print(f"""# Titans Jellyfin HDMI passthrough ({args.device_description})
# Written by JellyfinPassthrough.sh. Remove with: JellyfinPassthrough.sh --rollback
#
# 1. Lets the HDMI sinks of this GPU accept these encoded (IEC958) formats.
#    PCM keeps normal desktop audio working; nothing is forced on other devices.
# 2. When the HDMI device (re)appears, e.g. after the receiver or TV powers
#    on, WirePlumber prefers these profiles, best first.

monitor.alsa.rules = [
  {{
    matches = [
      {{ node.name = "~{args.node_prefix}.*" }}
    ]
    actions = {{
      update-props = {{
        iec958.codecs = [ {quote(codecs)} ]
      }}
    }}
  }}
]

device.profile.priority.rules = [
  {{
    matches = [
      {{ device.name = {json.dumps(args.device_name)} }}
    ]
    actions = {{
      update-props = {{
        priorities = [ {quote(profiles)} ]
      }}
    }}
  }}
]""")


# ---------------------------------------------------------------- Jellyfin Desktop
def data_roots():
    home = Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    return [
        ("native", data / "jellyfin-desktop"),
        ("flatpak", home / ".var/app/org.jellyfin.JellyfinDesktop/data/jellyfin-desktop"),
    ]


def cmd_jellyfin_find(_args):
    """Every jellyfin-desktop.conf: per-profile (2.x) and legacy single-file layouts."""
    found = []
    for install, root in data_roots():
        if not root.is_dir():
            continue
        candidates = [(root / "jellyfin-desktop.conf", None)]
        profiles = root / "profiles"
        if profiles.is_dir():
            for entry in sorted(profiles.iterdir()):
                if entry.is_dir() and PROFILE_ID.match(entry.name):
                    name = ""
                    try:
                        name = json.loads(read_text(entry / "profile.json") or "{}").get("name", "")
                    except ValueError:
                        pass
                    candidates.append((entry / "jellyfin-desktop.conf", {"id": entry.name, "name": name}))
        for path, profile in candidates:
            if path.is_file():
                info = {"install": install, "path": str(path), "profile": profile}
                try:
                    conf = json.loads(read_text(path))
                    info["version"] = conf.get("version")
                    info["audio"] = (conf.get("sections") or {}).get("audio", {})
                except ValueError as error:
                    info["error"] = f"not valid JSON: {error}"
                found.append(info)
    print(json.dumps(found, indent=2))


def cmd_jellyfin_set(args):
    """Update keys of the audio section, preserving everything else and the version."""
    path = Path(args.file)
    conf = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(conf, dict) or "version" not in conf:
        sys.exit(f"{path}: no settings version found; start Jellyfin Desktop once and retry.")
    changes = json.loads(args.audio)
    audio = conf.setdefault("sections", {}).setdefault("audio", {})
    audio.update(changes)
    handle = tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8")
    with handle:
        json.dump(conf, handle, indent=4)
        handle.write("\n")
    os.chmod(handle.name, path.stat().st_mode & 0o777)
    os.replace(handle.name, path)
    print(json.dumps(audio, indent=2))


def cmd_jellyfin_preview(args):
    """Show what jellyfin-set would produce, without writing."""
    conf = json.loads(Path(args.file).read_text(encoding="utf-8"))
    audio = dict((conf.get("sections") or {}).get("audio", {}))
    before = dict(audio)
    audio.update(json.loads(args.audio))
    for key in sorted(set(before) | set(audio)):
        if before.get(key) != audio.get(key):
            print(f"  audio.{key}: {json.dumps(before.get(key))} -> {json.dumps(audio.get(key))}")


# ---------------------------------------------------------------- mpv test log
def cmd_mpv_result(args):
    """Read an mpv -v log and report the audio format the output actually opened."""
    text = read_text(args.log)
    opened = re.findall(r"\[ao(?:/\w+)?\] (?:AO: \[\w+\] )?(\d+Hz .*?)$", text, re.M)
    opened += re.findall(r"AO: \[(\w+)\] (\d+Hz [^\n]*)", text)
    spdif = re.findall(r"spdif-(\w+)", text)
    errors = re.findall(r"^.*(?:Could not open|Failed to initialize|ao.*error).*$", text, re.M | re.I)
    print(json.dumps({
        "spdif_formats": sorted(set(spdif)),
        "ao_lines": [" ".join(o) if isinstance(o, tuple) else o for o in opened][-5:],
        "errors": errors[-5:],
    }, indent=2))


# ---------------------------------------------------------------- plan
def choose_port(device, elds, wanted_port):
    """Pick the HDMI port (route index): explicit, else the one connected."""
    routes = device["hdmi_routes"]
    available = [r for r in routes if r.get("available") == "yes"]
    def index(route):
        match = re.search(r"(\d+)$", str(route["name"]))
        return int(match.group(1)) if match else 0
    if wanted_port is not None:
        return wanted_port, []
    if len(available) == 1:
        return index(available[0]), []
    if not available:
        return None, ["No HDMI port on this GPU reports a connected device. Turn the receiver "
                      "and TV on, check the cable, then run the check again."]
    ports = sorted(index(r) for r in available)
    return ports[0], [f"Several HDMI ports are connected ({ports}); using port {ports[0]}. "
                      "Pick another with --port N."]


def cmd_plan(args):
    """Combine ALSA, ELD and PipeWire data into one configuration plan."""
    vendor = args.vendor.lower()
    problems, notes = [], []
    cards = [c for c in alsa_cards() if c["vendor"] == vendor]
    devices_json = subprocess.run([sys.executable, "-I", "-B", __file__, "pipewire", "--vendor", vendor]
                                  + (["--dump", args.dump] if args.dump else []),
                                  capture_output=True, text=True, check=True).stdout
    devices = json.loads(devices_json)
    plan = {"vendor": vendor, "problems": problems, "notes": notes}
    if not cards:
        problems.append(f"No ALSA sound card belongs to the GPU (PCI vendor {vendor}). The GPU's "
                        "HDMI audio function may be disabled or not bound to snd_hda_intel.")
        print(json.dumps(plan, indent=2)); return
    if not devices:
        problems.append("PipeWire has no device for the GPU's HDMI audio. Check that PipeWire and "
                        "WirePlumber are running (systemctl --user status pipewire wireplumber).")
        print(json.dumps(plan, indent=2)); return
    device = devices[0]
    card = next((c for c in cards if c["pci"] and c["pci"] in str(device.get("bus_path"))), cards[0])
    port, port_notes = choose_port(device, card["elds"], args.port)
    plan.update({
        "device_name": device["name"], "device_description": device["description"],
        "bus_path": device["bus_path"], "alsa_card": card["card"], "alsa_card_id": card["id"],
        "active_profile": device["active_profile"], "port": port,
    })
    if port is None:
        problems.extend(port_notes)
        print(json.dumps(plan, indent=2)); return
    notes.extend(port_notes)
    # ELD: the connected sink's capabilities.
    valid = [e for e in card["elds"] if e["present"] and e["valid"]]
    eld = None
    if len(valid) == 1:
        eld = valid[0]
    elif valid:
        by_pin = [e for e in valid if e["pin"].endswith(f".{port}")]
        eld = by_pin[0] if by_pin else valid[0]
        notes.append("Several displays report capabilities (ELD); using "
                     f"{eld['monitor_name'] or eld['pin']}.")
    if eld is None:
        problems.append("The receiver/TV is not reporting its audio capabilities (no valid ELD). "
                        "Power the receiver on before the TV and replug HDMI if needed.")
        print(json.dumps(plan, indent=2)); return
    summary = eld_summary(eld)
    notes.extend(summary["notes"])
    plan["eld"] = {"monitor_name": eld["monitor_name"], "pin": eld["pin"], "file": eld["file"],
                   "sads": eld["sads"], **summary}
    if not summary["passthrough"]:
        notes.append(f"'{eld['monitor_name']}' advertises no Dolby/DTS formats, so nothing can be "
                     "bitstreamed to it. Connect the receiver (not only the TV) and check its HDMI "
                     "input/ARC settings.")
    suffix = "" if port == 0 else f"-extra{port}"
    names = {p["name"] for p in device["profiles"]}
    order = ["hdmi-surround71", "hdmi-surround", "hdmi-stereo"]
    if summary["max_pcm_channels"] < 8:
        order.remove("hdmi-surround71")
    if summary["max_pcm_channels"] < 6:
        order.remove("hdmi-surround")
    profiles = [f"output:{base}{suffix}" for base in order if f"output:{base}{suffix}" in names]
    if not profiles:
        problems.append(f"PipeWire offers no HDMI output profile for port {port}.")
        print(json.dumps(plan, indent=2)); return
    target = profiles[0]
    node_prefix = str(device["name"]).replace("alsa_card.", "alsa_output.", 1)
    channels = ("7.1,5.1,2.0" if target.startswith("output:hdmi-surround71")
                else "5.1,2.0" if target.startswith("output:hdmi-surround") else "2.0")
    dev_index = next((p["alsa_dev_index"] for p in card["hdmi_pcms"] if p["alsa_dev_index"] == port), None)
    plan.update({
        "device_id": device["id"],
        "profile_indexes": {p["name"]: p["index"] for p in device["profiles"]},
        "profiles": profiles, "target_profile": target,
        "node_prefix": node_prefix,
        "sink_name": f"{node_prefix}.{target.split(':', 1)[1]}",
        "alsa_direct_device": f"hdmi:CARD={card['id']},DEV={port}" if dev_index is not None else None,
        "channels": channels,
        "passthrough": summary["passthrough"],
    })
    print(json.dumps(plan, indent=2))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("alsa"); p.add_argument("--vendor"); p.set_defaults(func=cmd_alsa)
    p = sub.add_parser("pipewire"); p.add_argument("--vendor"); p.add_argument("--dump"); p.set_defaults(func=cmd_pipewire)
    p = sub.add_parser("wp-fragment")
    for name in ("--device-name", "--device-description", "--node-prefix", "--codecs", "--profiles"):
        p.add_argument(name, required=True)
    p.set_defaults(func=cmd_wp_fragment)
    p = sub.add_parser("jellyfin-find"); p.set_defaults(func=cmd_jellyfin_find)
    p = sub.add_parser("jellyfin-set"); p.add_argument("file"); p.add_argument("audio"); p.set_defaults(func=cmd_jellyfin_set)
    p = sub.add_parser("jellyfin-preview"); p.add_argument("file"); p.add_argument("audio"); p.set_defaults(func=cmd_jellyfin_preview)
    p = sub.add_parser("plan"); p.add_argument("--vendor", required=True); p.add_argument("--dump")
    p.add_argument("--port", type=int); p.set_defaults(func=cmd_plan)
    p = sub.add_parser("mpv-result"); p.add_argument("log"); p.set_defaults(func=cmd_mpv_result)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
