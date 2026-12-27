"""The only way Titans gets administrator rights.

Titans itself never runs as root. The few jobs that need it are done by a small
program that belongs to root, titans-helper, which ArchModuleInstall.sh installs
together with its polkit policy. This module asks polkit (pkexec) to start it
with the name of a job. The person at the PC is not asked for a password; that was
given once, to the installer. There is no way to pass a command, and no fallback: when
the helper is missing, the user is told to run the installer.
"""

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

from Application.core import packages

HELPER = Path("/usr/lib/titans-shell/titans-helper")
POLICY = Path("/usr/share/polkit-1/actions/org.titans.shell.policy")
# The oldest helper this Titans can work with.
MINIMUM_VERSION = 2
INSTALL_HINT = "Run this once in the Titans folder: bash ArchModuleInstall.sh --helper"

# Job name -> what its arguments are, or None when it takes none.
JOBS = {
    "system-update": None,
    "package-check": None,
    "package-repair": "packages",
    "install-package": "packages",
    "remove-package": "packages",
    "check-kdeconnect-firewall": None,
    "open-kdeconnect-firewall": None,
    "set-hostname": "hostname",
}

HOST_NAME_PART = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")

# Exit codes of pkexec itself.
CANCELLED = 126
NOT_AUTHORIZED = 127
# Exit codes of the helper from here on mean that it refused or could not do the job.
FIRST_HELPER_CODE = 64


class AdminError(RuntimeError):
    """A job was not started or did not succeed; the text is for the user."""


_checked = (None, "")


def problem():
    """Why administrator jobs are not possible on this PC, or '' when they are."""
    global _checked
    if not shutil.which("pkexec"):
        return "Administrator jobs need polkit (pkexec), which is not installed."
    try:
        info = HELPER.stat()
        POLICY.stat()
    except OSError:
        return "The Titans admin helper is not installed. " + INSTALL_HINT
    if not _is_trusted(info):
        return "The Titans admin helper has wrong permissions. " + INSTALL_HINT
    state = (info.st_mtime_ns, info.st_size, info.st_ino)
    if _checked[0] != state:
        _checked = (state, _version_problem())
    return _checked[1]


def _is_trusted(info):
    """True for a program that belongs to root and that nobody else can change."""
    return info.st_uid == 0 and stat.S_ISREG(info.st_mode) and not info.st_mode & 0o022 and bool(info.st_mode & 0o001)


def _version_problem():
    """Ask the helper for its version; that needs no administrator rights."""
    try:
        result = subprocess.run(
            [str(HELPER), "version"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=10, check=False,
        )
        version = int(result.stdout) if result.returncode == 0 else 0
    except (OSError, ValueError, subprocess.SubprocessError):
        version = 0
    return "" if version >= MINIMUM_VERSION else "The Titans admin helper is too old. " + INSTALL_HINT


def valid_host_name(name):
    """True for a name this PC can have: letters, numbers and hyphens, in parts separated by dots."""
    return (isinstance(name, str) and len(name) <= 253
            and all(HOST_NAME_PART.fullmatch(part) for part in name.split(".")))


def command(job, names=()):
    """The command that asks polkit to start the helper with this job."""
    names = list(names)
    if job not in JOBS:
        raise AdminError(f"Titans has no administrator job named {job!r}.")
    if bool(names) != bool(JOBS[job]) or (JOBS[job] == "hostname" and len(names) != 1):
        raise AdminError(f"The job {job} was started with the wrong arguments.")
    valid = valid_host_name if JOBS[job] == "hostname" else packages.valid_package_name
    for name in names:
        if not valid(name):
            raise AdminError(f"Not a valid name: {name!r}")
    reason = problem()
    if reason:
        raise AdminError(reason)
    # Without a password window, pkexec would wait for an answer in a terminal nobody sees.
    return [shutil.which("pkexec"), "--disable-internal-agent", str(HELPER), job, *names]


def failure_text(return_code, output):
    """Explain to the user why a job did not succeed."""
    output = (output or "").strip()
    if return_code == CANCELLED:
        return "The password was not given, so nothing was changed."
    if return_code == NOT_AUTHORIZED:
        if "authentication agent" in output.lower():
            return ("Titans could not ask for the administrator password: no password window "
                    "(polkit agent) is running in this desktop session.")
        return "Administrator access was not given, so nothing was changed."
    if return_code >= FIRST_HELPER_CODE:
        lines = [line.partition(": ")[2] for line in output.splitlines() if line.startswith("titans-helper: ")]
        if lines:
            return lines[-1]
    return packages.explain_failure(output) or f"The job failed (exit code {return_code})."


def run(job, names=(), accept=(0,)):
    """Do a job and wait for it; call this from a background thread.

    Returns the CompletedProcess, or raises AdminError with a text for the user.
    There is no time limit: a running
    pacman cannot and must not be stopped from here.
    """
    arguments = command(job, names)
    try:
        result = subprocess.run(
            arguments, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
            check=False, env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise AdminError(f"The administrator job could not be started: {error}") from error
    if result.returncode not in accept:
        raise AdminError(failure_text(result.returncode, result.stderr.strip() or result.stdout))
    return result
