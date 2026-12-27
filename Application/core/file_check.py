"""Shell build and pacman package integrity checks."""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from Application.core import admin_helper
from Application.core.config import PROJECT_ROOT
from Application.core.packages import valid_package_name

MANIFEST_NAME = "shell-files.sha256.json"
ROOT_BUILD_FILES = {
    "shell.py",
    "launcher.py",
    "LinuxStartup.sh",
    "ArchModuleInstall.sh",
    "SetupAutostart.sh",
    "InstallerDialogs.sh",
    "JellyfinPassthrough.sh",
    "generate_shell_manifest.py",
    "VERSION",
}
BUILD_ASSET_FOLDERS = {"Icons", "Sounds", "Styles"}
# Standalone tools shipped with the shell (not imported by it).
TOOL_FOLDERS = {"jellyfin-passthrough"}
# Installed as root by ArchModuleInstall.sh.
PACKAGING_FILES = ("packaging/admin/titans-helper", "packaging/admin/org.titans.shell.policy")
TOOL_SUFFIXES = {".sh", ".py", ".conf", ".json", ".md"}
# Other files of the repository. Updates keep them current, but the shell runs
# without them, so the file check does not report them.
EXTRA_ROOT_FILES = ("LICENSE", "README.md", ".gitignore", "Titans-Shell.desktop")
EXTRA_FOLDERS = ("documents", "Assets/Inputs")
NEVER_UPDATED_PARTS = {".git", ".venv", "venv", "__pycache__"}


def is_build_file_name(name):
    """Return True when the relative path names a file that belongs to the shell build.

    Accepts the known root build files, Python files under Application/, and
    assets inside the tracked Assets folders, rejecting absolute or escaping paths.
    """
    if not isinstance(name, str):
        return False
    path = Path(name)
    if path.is_absolute() or ".." in path.parts:
        return False
    if name in ROOT_BUILD_FILES or name in PACKAGING_FILES:
        return True
    if path.parts[:1] == ("Application",):
        return path.suffix == ".py"
    if len(path.parts) > 1 and path.parts[0] in TOOL_FOLDERS:
        return path.suffix in TOOL_SUFFIXES and "__pycache__" not in path.parts
    return (
        len(path.parts) > 2
        and path.parts[0] == "Assets"
        and path.parts[1] in BUILD_ASSET_FOLDERS
    )


def is_update_file_name(name):
    """Return True when an update may install, replace or remove this repository file.

    Accepts every safe relative path except the manifest (written by the
    updater), Git data, the virtual environment and Python caches.
    """
    if not isinstance(name, str) or not name or name == MANIFEST_NAME:
        return False
    if "\\" in name or any(ord(char) < 32 or ord(char) == 127 for char in name):
        return False
    parts = name.split("/")
    return not (
        any(part in ("", ".", "..") or part in NEVER_UPDATED_PARTS for part in parts)
        or parts[0].startswith(".titans-update-")
        or name.endswith((".pyc", ".pyo"))
    )


def is_user_file_name(name):
    """Return True for controller profiles, which the user can edit in Settings."""
    return name.startswith("Assets/Inputs/")


def build_files(root):
    """Collect the sorted relative paths of every file that makes up the shell build."""
    files = [
        root / "shell.py", root / "launcher.py", root / "LinuxStartup.sh", root / "ArchModuleInstall.sh",
        root / "SetupAutostart.sh", root / "InstallerDialogs.sh", root / "JellyfinPassthrough.sh",
        root / "generate_shell_manifest.py",
    ]
    for folder in TOOL_FOLDERS:
        files.extend(
            path for path in (root / folder).rglob("*")
            if path.is_file() and is_build_file_name(path.relative_to(root).as_posix())
        )
    files.extend(root / name for name in PACKAGING_FILES if (root / name).is_file())
    files.extend((root / "Application").rglob("*.py"))
    if (root / "VERSION").is_file():
        files.append(root / "VERSION")
    for folder in ("Icons", "Sounds", "Styles"):
        files.extend(path for path in (root / "Assets" / folder).rglob("*") if path.is_file())
    return sorted(path.relative_to(root).as_posix() for path in files)


def make_manifest(root):
    """Build a manifest mapping each shell build file to its SHA-256 digest."""
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in build_files(root)}


def make_release_manifest(root):
    """Build the manifest shipped with a release, which also lists the extra files."""
    paths = [root / name for name in EXTRA_ROOT_FILES]
    for folder in EXTRA_FOLDERS:
        paths.extend((root / folder).rglob("*"))
    names = (path.relative_to(root).as_posix() for path in paths if path.is_file())
    extra = {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in names if is_update_file_name(name)
    }
    return {**make_manifest(root), **extra}


def check_shell(root=PROJECT_ROOT):
    """Verify the integrity of the Titans Shell installation against its manifest.

    Validates the checksum manifest, compares it with the files on disk,
    checks SHA-256 digests, and compiles Python sources to catch corruption.
    Returns a list of error messages and the number of files examined.
    """
    errors = []
    try:
        manifest = json.loads((root / MANIFEST_NAME).read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or not manifest:
            raise ValueError("manifest is empty or invalid")
        for name, digest in manifest.items():
            if not isinstance(name, str):
                raise ValueError("manifest contains an invalid entry")
            path = Path(name)
            if (
                path.is_absolute() or ".." in path.parts
                or not isinstance(digest, str) or len(digest) != 64
                or any(char not in "0123456789abcdef" for char in digest)
            ):
                raise ValueError("manifest contains an invalid entry")
    except (OSError, ValueError, TypeError) as error:
        manifest = {}
        errors.append(f"Checksum manifest could not be read: {error}")

    actual = set(build_files(root))
    for name in sorted({name for name in manifest if is_build_file_name(name)} | actual):
        path = root / name
        if name not in manifest:
            errors.append(f"Not in build manifest: {name}")
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(root.resolve()) or not resolved.is_file():
                raise OSError("not a regular file inside the build")
            data = resolved.read_bytes()
        except OSError as error:
            errors.append(f"Cannot read {name}: {error}")
            continue
        if name in manifest and hashlib.sha256(data).hexdigest() != manifest[name]:
            errors.append(f"Checksum mismatch: {name}")
        if name.endswith(".py"):
            try:
                compile(data, name, "exec", dont_inherit=True)
            except (SyntaxError, ValueError) as error:
                errors.append(f"Python syntax error in {name}: {error}")
    return errors, len(actual)


def check_packages(pacman):
    """Verify every installed pacman package with `pacman -Qkk`.

    Lists installed packages, runs the full verification as an administrator job, confirms
    each package completed and the package set did not change mid-check.
    Returns the package list, pacman's exit code, and the combined output.
    """
    env = {**os.environ, "LC_ALL": "C"}

    def run(arguments):
        """Run a command with C locale and capture its output without raising."""
        return subprocess.run(arguments, capture_output=True, text=True, errors="replace",
                              timeout=3600, check=False, env=env)

    listing = run([pacman, "-Qq"])
    if listing.returncode != 0:
        raise RuntimeError(f"Could not list installed packages: {listing.stderr.strip()}")
    packages = listing.stdout.splitlines()
    if not packages or not all(valid_package_name(name) for name in packages):
        raise RuntimeError("The installed package list is empty or invalid.")
    result = admin_helper.run("package-check", accept=(0, 1))  # 1: differences were found
    output = "\n".join(part for part in (result.stdout, result.stderr) if part)
    completed = set(re.findall(
        r"^([^:\s]+): (?:\d+ total files?, \d+ altered files?|no mtree file)$",
        result.stdout, re.MULTILINE,
    ))
    if set(packages) != completed or re.search(r"^error:", output, re.MULTILINE):
        raise RuntimeError(f"Package verification was incomplete:\n{output}")
    after = run([pacman, "-Qq"])
    if after.returncode != 0 or set(after.stdout.splitlines()) != set(packages):
        raise RuntimeError("The installed package list changed during verification; run the check again.")
    return packages, result.returncode, output
