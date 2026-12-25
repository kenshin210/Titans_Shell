"""Find and install missing Titans Shell dependencies.

The package lists are read from ArchModuleInstall.sh, so the installer stays
the only place where they are kept, and an update that adds a package to the
installer is picked up here too.
"""

import importlib
import importlib.metadata
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from Application.core import packages
from Application.core.config import PROJECT_ROOT

INSTALLER_NAME = "ArchModuleInstall.sh"
# Installed by the setup script, but not reported: any Arch kernel (linux-lts,
# linux-zen...) will do, and no Titans feature uses docker.
NOT_REPORTED = {"linux", "docker"}
# Import names that differ from the pip package name. Looking for the module
# also accepts variants such as opencv-python-headless.
MODULE_NAMES = {
    "dbus-next": "dbus_next",
    "opencv-python": "cv2",
    "pygame-ce": "pygame",
}
PIP_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


@dataclass(frozen=True)
class DependencyReport:
    """Result of a dependency check; ``errors`` lists what could not be checked."""

    system: tuple = ()
    python: tuple = ()
    errors: tuple = ()

    @property
    def missing(self):
        """Every missing package name, system packages first."""
        return self.system + self.python

    def summary(self):
        """One or more sentences describing the result for the update page."""
        parts = []
        if self.system:
            parts.append(f"Missing system packages: {', '.join(self.system)}.")
        if self.python:
            parts.append(f"Missing Python packages: {', '.join(self.python)}.")
        parts.extend(self.errors)
        return " ".join(parts) or "All dependencies are installed."


def _read_list(script, name, valid):
    """Read the bash array ``name`` (one package per line) from the installer text."""
    match = re.search(rf"^{name}=\(\n(.*?)^\)", script, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError(f"{INSTALLER_NAME} has no {name} list.")
    names = [line.split("#", 1)[0].strip() for line in match.group(1).splitlines()]
    names = [entry for entry in names if entry]
    invalid = [entry for entry in names if not valid(entry)]
    if invalid or not names:
        raise ValueError(f"{INSTALLER_NAME} has an invalid {name} list.")
    return names


def required_packages(root=PROJECT_ROOT):
    """Return the (system, Python) package lists of the installer script."""
    script = (Path(root) / INSTALLER_NAME).read_text(encoding="utf-8")
    system = _read_list(script, "PACMAN_PACKAGES", packages.valid_package_name)
    python = _read_list(script, "PYTHON_PACKAGES", PIP_NAME_PATTERN.fullmatch)
    return [name for name in system if name not in NOT_REPORTED], python


def _missing_system(names):
    """System packages pacman does not have (packages provided by others count as installed)."""
    if not shutil.which("pacman"):
        raise RuntimeError("System packages were not checked: pacman is not available.")
    result = packages.run_pacman(["-T", "--", *names], timeout=30)
    if result.returncode not in (0, 127) or (result.returncode == 127 and not result.stdout.strip()):
        raise RuntimeError(f"System packages were not checked: {result.stderr.strip() or 'pacman failed'}.")
    listed = set(result.stdout.split())
    return tuple(name for name in names if name in listed)


def _python_installed(name):
    """True when the package can be found by the Python that runs Titans, without importing it."""
    try:
        if importlib.util.find_spec(MODULE_NAMES.get(name, name)) is not None:
            return True
    except (ImportError, ValueError):
        pass
    try:
        importlib.metadata.distribution(name)
        return True
    except importlib.metadata.PackageNotFoundError:
        return False


def check_dependencies(root=PROJECT_ROOT):
    """Check every dependency. Never raises: problems are listed in the report."""
    try:
        system_names, python_names = required_packages(root)
    except (OSError, ValueError) as error:
        return DependencyReport(errors=(f"Dependencies were not checked: {error}",))
    importlib.invalidate_caches()
    python = tuple(name for name in python_names if not _python_installed(name))
    try:
        return DependencyReport(_missing_system(system_names), python)
    except RuntimeError as error:
        return DependencyReport((), python, (str(error),))


def _run(command, label, timeout):
    """Run one install command, raising RuntimeError with the end of its output on failure."""
    try:
        result = subprocess.run(
            command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"{label}: {error}") from error
    if result.returncode:
        reason = (result.stderr or result.stdout or f"exit code {result.returncode}").strip()
        if "pacman" in map(os.path.basename, command):
            reason = packages.explain_failure(reason)
        raise RuntimeError(f"{label}: {reason[-500:]}")


def install_dependencies(report):
    """Install what ``report`` lists as missing; one failing group does not stop the other."""
    failures = []
    if report.system:
        try:
            prefix = packages.elevation_prefix()
            if prefix is None:
                raise RuntimeError("System packages: administrator access is not available.")
            _run([*prefix, shutil.which("pacman") or "pacman", "-S", "--needed", "--noconfirm",
                  "--", *report.system], "System packages", 1800)
        except RuntimeError as error:
            failures.append(str(error))
    if report.python:
        try:
            if sys.prefix == sys.base_prefix:
                raise RuntimeError(
                    f"Python packages: Titans is not running from its .venv. Run {INSTALLER_NAME} instead."
                )
            _run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                  "--no-input", *report.python], "Python packages", 1800)
        except RuntimeError as error:
            failures.append(str(error))
    if failures:
        raise RuntimeError(" ".join(failures))
