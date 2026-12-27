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

from Application.core import admin_helper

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


def _firewalld_block():
    """Let the admin helper look at the zone of this PC's network, which needs no password.

    Asking firewalld directly would open a password window on many systems.
    """
    state, _, zone = admin_helper.run("check-kdeconnect-firewall").stdout.strip().partition(" ")
    return Block("firewalld", zone) if state == "blocked" and ZONE_NAME.fullmatch(zone) else None


def kde_connect_block():
    """Return the Block that keeps KDE Connect out, or None; raises AdminError when it cannot be seen."""
    # systemd is asked, not "firewall-cmd --state": even that opens a password window on Arch.
    if shutil.which("firewall-cmd") and _run(["systemctl", "is-active", "--quiet", "firewalld.service"]).returncode == 0:
        return _firewalld_block()
    try:
        enabled = re.search(r"^\s*ENABLED=yes\s*$", UFW_CONFIG.read_text(encoding="utf-8"), re.MULTILINE)
    except (OSError, UnicodeError):
        return None
    if enabled and shutil.which("ufw"):
        return Block("ufw", certain=False)
    return None


def allow_kde_connect():
    """Let KDE Connect through the firewall, now and after a restart; raises AdminError when that fails."""
    admin_helper.run("open-kdeconnect-firewall")
