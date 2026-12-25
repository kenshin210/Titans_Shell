"""Find out whether the firewall of this PC blocks KDE Connect, and allow it.

Knows firewalld and ufw. Everything here blocks, so it belongs in a background
task. Nothing is changed unless allow_kde_connect() is called.
"""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

PORTS = "1714-1764"
SERVICE = "kdeconnect"
UFW_CONFIG = Path("/etc/ufw/ufw.conf")
ZONE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")


@dataclass(frozen=True)
class Block:
    """The firewall that keeps KDE Connect out."""

    firewall: str  # "firewalld" or "ufw"
    zone: str = ""
    # False for ufw: only an administrator can read its rules.
    certain: bool = True


def _run(command, timeout=10):
    try:
        return subprocess.run(
            command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, check=False,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError) as error:
        return subprocess.CompletedProcess(command, 127, "", str(error))


def _network_interface():
    """The interface that leads to the network, or an empty string."""
    match = re.search(r"\bdev (\S+)", _run(["ip", "route", "show", "default"]).stdout)
    return match.group(1) if match else ""


def _firewalld_block():
    """Look at the zone this PC's network is in."""
    interface = _network_interface()
    zone = ""
    if interface:
        zone = _run(["firewall-cmd", f"--get-zone-of-interface={interface}"]).stdout.strip()
    if not ZONE_NAME.fullmatch(zone):
        zone = _run(["firewall-cmd", "--get-default-zone"]).stdout.strip()
    if not ZONE_NAME.fullmatch(zone):
        return None

    def query(option):
        return _run(["firewall-cmd", f"--zone={zone}", option])

    details = query("--list-all")
    if details.returncode != 0 or re.search(r"^\s*target: ACCEPT$", details.stdout, re.MULTILINE):
        return None
    if query(f"--query-service={SERVICE}").returncode == 0:
        return None
    if all(query(f"--query-port={PORTS}/{protocol}").returncode == 0 for protocol in ("tcp", "udp")):
        return None
    return Block("firewalld", zone)


def kde_connect_block():
    """Return the Block that keeps KDE Connect out, or None when there is none."""
    if shutil.which("firewall-cmd") and _run(["firewall-cmd", "--state"]).returncode == 0:
        return _firewalld_block()
    try:
        enabled = re.search(r"^\s*ENABLED=yes\s*$", UFW_CONFIG.read_text(encoding="utf-8"), re.MULTILINE)
    except (OSError, UnicodeError):
        return None
    if enabled and shutil.which("ufw"):
        return Block("ufw", certain=False)
    return None


def allow_command(block):
    """Command that lets KDE Connect in, now and after a restart (one approval)."""
    prefix = []
    if os.geteuid() != 0:
        pkexec = shutil.which("pkexec")
        if pkexec is None:
            raise RuntimeError("administrator access is not available (polkit is not installed)")
        prefix = [pkexec]
    if block.firewall == "ufw":
        ports = PORTS.replace("-", ":")
        return [*prefix, "/bin/sh", "-c", f"ufw allow {ports}/tcp && ufw allow {ports}/udp"]
    if not ZONE_NAME.fullmatch(block.zone):
        raise RuntimeError("the firewall zone could not be read")
    # Changing the saved and the running rules separately avoids a reload, which
    # would drop temporary rules of other programs.
    return [
        *prefix, "/bin/sh", "-c",
        'firewall-cmd --permanent --zone="$1" --add-service="$2" && firewall-cmd --zone="$1" --add-service="$2"',
        "titans-firewall", block.zone, SERVICE,
    ]


def allow_kde_connect(block):
    """Let KDE Connect through the firewall; raises RuntimeError when that fails."""
    result = _run(allow_command(block), timeout=300)
    if result.returncode in (126, 127) and "pkexec" in str(result.args[0]):
        raise RuntimeError("administrator access was not given")
    if result.returncode != 0:
        reason = (result.stderr or result.stdout or f"exit code {result.returncode}").strip()
        raise RuntimeError(reason[-300:])
