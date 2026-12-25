import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen
from urllib.parse import quote

from PyQt6.QtCore import QFileSystemWatcher, QObject, QTimer, pyqtSignal

from Application.core import modules
from Application.core.config import PROJECT_ROOT
from Application.core.dependencies import check_dependencies, install_dependencies
from Application.core.file_check import (
    MANIFEST_NAME,
    build_files,
    check_shell,
    is_build_file_name,
    is_update_file_name,
    is_user_file_name,
    make_manifest,
    make_release_manifest,
)
from Application.core.notification_system import notify
from Application.ui.Settings.AsyncTask import TaskRunnerMixin
from Application.ui.Settings.DebugLogging import log_error, log_warning


GITHUB_REPOSITORY = "kenshin210/Titans_Shell"
UPDATE_CHANNELS = ("Stable", "Beta", "Custom")
DEFAULT_UPDATE_CHANNEL = "Stable"
UPDATE_INTERVAL_MS = 6 * 60 * 60 * 1000
MAX_API_RESPONSE_BYTES = 5_000_000
MAX_ARCHIVE_BYTES = 100_000_000
MAX_ARCHIVE_FILE_BYTES = 50_000_000
MAX_VERSION_BYTES = 64
RESTART_FREE_FILES = {
    "ArchModuleInstall.sh", "SetupAutostart.sh", "InstallerDialogs.sh",
    "JellyfinPassthrough.sh", "generate_shell_manifest.py",
    "VERSION",
}
REQUIRED_BUILD_FILES = {
    "shell.py",
    "Application/shell.py",
    "Application/core/config.py",
    "Assets/Styles/shell.qss",
}


def _validate_build_files(files):
    """Reject sources missing essential Shell entry and configuration files."""
    if not isinstance(files, dict):
        raise ValueError("Update source has an invalid build file list.")
    missing = REQUIRED_BUILD_FILES - files.keys()
    if missing:
        raise ValueError("Update source is missing required shell files: " + ", ".join(sorted(missing)))


def _parse_version(content):
    """Decode and validate shell VERSION metadata bytes.

    Accepts versions such as "0.01" or "0.01 beta 2" and rejects oversized,
    non-UTF-8, or malformed content before it is trusted elsewhere.
    """
    if len(content) > MAX_VERSION_BYTES:
        raise ValueError("Shell VERSION metadata is too large.")
    try:
        version = content.decode("utf-8").strip()
    except UnicodeDecodeError as error:
        raise ValueError("Shell VERSION metadata must be UTF-8 text.") from error
    if not re.fullmatch(
        r"[0-9]+\.[0-9]+(?:\.[0-9]+)?(?: (?:alpha|beta|rc)(?: [0-9]+)?)?",
        version,
        re.IGNORECASE,
    ):
        raise ValueError("Invalid shell VERSION metadata; expected a version such as 0.01 beta.")
    return version


def _version_key(version):
    """Build a comparable sort key (numbers, stage, stage number) for a shell version.

    Pre-release stages order alpha < beta < rc < final.
    """
    parts = _parse_version(version.encode("utf-8")).split()
    numbers = tuple(int(part) for part in parts[0].split("."))
    numbers += (0,) * (3 - len(numbers))
    stage = {"alpha": 0, "beta": 1, "rc": 2}.get(
        parts[1].lower() if len(parts) > 1 else "",
        3,
    )
    return numbers, stage, int(parts[2]) if len(parts) > 2 else 0


def _remote_is_older(remote_version, installed_version):
    """Return True when both versions are known and GitHub's is older than the installed shell."""
    return (
        remote_version is not None
        and installed_version is not None
        and _version_key(remote_version) < _version_key(installed_version)
    )


def _read_url(url, accept, max_bytes):
    """Download a URL with a size limit, raising if the response exceeds it."""
    request = Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": "TitansShell",
        },
    )
    with urlopen(request, timeout=30) as response:
        content = response.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise ValueError(f"GitHub response exceeds the {max_bytes}-byte limit.")
    return content


def _read_json(url):
    """Fetch a GitHub API URL and return its JSON body, which must be an object."""
    content = _read_url(
        url,
        "application/vnd.github+json",
        MAX_API_RESPONSE_BYTES,
    )
    result = json.loads(content)
    if not isinstance(result, dict):
        raise ValueError("GitHub returned an unexpected response.")
    return result


def validate_custom_source(repository, branch):
    """Reject unsafe owner/repository names and invalid Git branch names.

    Prevents path traversal and Git ref injection before the values are used
    in GitHub URLs or git commands.
    """
    if not isinstance(repository, str) or not re.fullmatch(
        r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}",
        repository,
    ) or repository.split("/")[1] in (".", ".."):
        raise ValueError("Enter a public GitHub repository as owner/repository.")
    if (
        not isinstance(branch, str) or not branch or branch == "@"
        or branch.startswith(("-", "/")) or branch.endswith(("/", "."))
        or ".." in branch or "@{" in branch or "//" in branch
        or any(ord(char) < 33 or ord(char) == 127 or char in "~^:?*[\\" for char in branch)
        or any(part.startswith(".") or part.endswith(".lock") for part in branch.split("/"))
    ):
        raise ValueError("Enter a valid Git branch name.")


def fetch_branch_tree(branch, repository=GITHUB_REPOSITORY):
    """Fetch a branch's files and version from the GitHub API.

    Resolves the branch head, walks the full repository tree, keeps
    every file an update may install with its blob hash, and verifies the VERSION
    file against its tree hash. Returns the commit sha, message, files and version.
    """
    validate_custom_source(repository, branch)
    api_url = f"https://api.github.com/repos/{repository}"
    ref = _read_json(f"{api_url}/git/ref/heads/{quote(branch, safe='')}")
    ref_object = ref.get("object")
    if not isinstance(ref_object, dict) or ref_object.get("type") != "commit":
        raise ValueError(f"GitHub did not return a valid {branch} branch ref.")
    ref_sha = ref_object.get("sha")
    if not isinstance(ref_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", ref_sha):
        raise ValueError(f"GitHub did not return a valid {branch} branch commit.")
    commit = _read_json(f"{api_url}/commits/{ref_sha}")
    commit_sha = commit.get("sha")
    tree_sha = commit.get("commit", {}).get("tree", {}).get("sha")
    if not all(isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha)
               for sha in (commit_sha, tree_sha)) or commit_sha != ref_sha:
        raise ValueError(f"GitHub did not return a valid {branch} branch commit.")

    tree = _read_json(f"{api_url}/git/trees/{tree_sha}?recursive=1")
    if tree.get("truncated"):
        raise ValueError("GitHub's repository tree response was truncated.")
    entries = tree.get("tree")
    if not isinstance(entries, list):
        raise ValueError("GitHub did not return a valid repository tree.")

    files = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        path = entry.get("path")
        if not is_update_file_name(path):
            continue
        if entry.get("type") != "blob" or entry.get("mode") not in {"100644", "100755"}:
            if not is_build_file_name(path):
                continue  # a folder, or a link among the extra files
            raise ValueError(f"Unsupported shell file type in GitHub tree: {path}")
        file_sha = entry.get("sha")
        if not isinstance(file_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", file_sha):
            raise ValueError(f"GitHub did not return a valid file hash for {path}.")
        files[path] = file_sha
    if not files:
        raise ValueError(f"GitHub's {branch} branch contains no shell build files.")
    _validate_build_files(files)

    version = None
    if "VERSION" in files:
        content = _read_url(
            f"https://raw.githubusercontent.com/{repository}/{commit_sha}/VERSION",
            "text/plain", MAX_VERSION_BYTES,
        )
        if _git_blob_sha(content) != files["VERSION"]:
            raise ValueError("GitHub VERSION metadata hash mismatch.")
        version = _parse_version(content)
    else:
        log_warning(f"GitHub {repository} branch {branch} does not provide VERSION metadata.")
    message = commit.get("commit", {}).get("message", "")
    return {
        "sha": commit_sha,
        "message": message.splitlines()[0] if isinstance(message, str) and message else "",
        "files": files,
        "version": version,
    }


def _git_blob_sha(content):
    """Compute the Git blob SHA-1 of file content for comparison with GitHub tree hashes."""
    header = f"blob {len(content)}\0".encode("ascii")
    return hashlib.sha1(header + content).hexdigest()


def _safe_build_path(name):
    """Return ``name`` as a relative POSIX path, rejecting traversal and unsupported files."""
    if name == MANIFEST_NAME:
        return PurePosixPath(name)
    if not is_update_file_name(name):
        raise ValueError(f"Unsafe or unsupported shell path: {name}")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name:
        raise ValueError(f"Unsafe shell path: {name}")
    return path


def _kept_user_files(root, remote_files, manifest):
    """Controller profiles an update must leave alone.

    A profile is replaced or removed only while it is still exactly as it was
    installed; one the user changed stays, and one the user deleted stays gone.
    """
    kept = set()
    for name in filter(is_user_file_name, set(remote_files) | set(manifest)):
        path = root / name
        if not path.is_file():
            if name in manifest:
                kept.add(name)
            continue
        content = path.read_bytes()
        if (
            _git_blob_sha(content) != remote_files.get(name)
            and hashlib.sha256(content).hexdigest() != manifest.get(name)
        ):
            kept.add(name)
    return kept


def _changed_manifest_files(before, after):
    """List file names whose hashes differ between two shell manifests."""
    return sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))


def _is_sound_asset(name):
    """Return True for files under Assets/Sounds, which can be reloaded without a restart."""
    return PurePosixPath(name).parts[:2] == ("Assets", "Sounds")


def _is_tool_file(name):
    """Return True for standalone tools the running shell never imports."""
    return PurePosixPath(name).parts[:1] == ("jellyfin-passthrough",)


class GitHubUpdateService(QObject, TaskRunnerMixin):
    changed = pyqtSignal()
    installed = pyqtSignal()
    # An installed update needs packages this PC does not have.
    packages_needed = pyqtSignal()
    # The attempt to install missing packages ended (see ``dependency_message``).
    packages_finished = pyqtSignal(bool)

    def __init__(self, owner=None, root=PROJECT_ROOT, auto_start=True):
        """Set up update state, watch the VERSION file, record the runtime
        manifest, and schedule periodic GitHub update checks."""
        super().__init__(owner if isinstance(owner, QObject) else None)
        self.owner = owner
        self.root = Path(root).resolve()
        self.busy = False
        self.installing = False
        self.available = False
        self.restart_required = False
        self.status = "GitHub update check has not run yet."
        self.remote_info = None
        self.dependencies = None
        self.dependency_message = ""
        self.current_version = self._read_installed_version()
        self._version_watcher = QFileSystemWatcher(self)
        if self.root.is_dir():
            self._version_watcher.addPath(str(self.root))
        self._watch_version_file()
        self._version_watcher.fileChanged.connect(self._refresh_installed_version)
        self._version_watcher.directoryChanged.connect(self._refresh_installed_version)
        try:
            self._runtime_manifest = make_manifest(self.root)
        except OSError as error:
            self._runtime_manifest = None
            log_warning(f"Could not record shell files at startup: {error}")
        self._timer = QTimer(self)
        self._timer.setInterval(UPDATE_INTERVAL_MS)
        self._timer.timeout.connect(self.check)
        self._first_check = QTimer(self)
        self._first_check.setSingleShot(True)
        self._first_check.timeout.connect(self.check)
        config = getattr(owner, "config", None)
        if auto_start and (not isinstance(config, dict) or modules.is_active(config, "update_checks")):
            self.set_automatic(True)

    def set_automatic(self, enabled):
        """Turn the checks that run by themselves on or off."""
        if enabled:
            self._timer.start()
            self._first_check.start(15_000)
        else:
            self._timer.stop()
            self._first_check.stop()

    def _read_installed_version(self):
        """Read and parse the installed shell's VERSION file, or None if unavailable."""
        try:
            return _parse_version((self.root / "VERSION").read_bytes())
        except (OSError, ValueError) as error:
            log_warning(f"Installed shell version is unavailable: {error}")
            return None

    def _watch_version_file(self):
        """Add the VERSION file to the file watcher once it exists."""
        path = str(self.root / "VERSION")
        if os.path.isfile(path) and path not in self._version_watcher.files():
            self._version_watcher.addPath(path)

    def _refresh_installed_version(self, _path):
        """React to VERSION file changes by re-reading the installed version
        and re-evaluating any cached update-check result."""
        self._watch_version_file()
        version = self._read_installed_version()
        if version != self.current_version:
            self.current_version = version
            if self.remote_info is not None and not self.busy:
                self._complete_check(self.remote_info)
            else:
                self.changed.emit()

    @property
    def channel(self):
        """The configured update channel, falling back to Stable when invalid."""
        config = getattr(self.owner, "config", None)
        branch = (
            config.get("_shell_update_branch", DEFAULT_UPDATE_CHANNEL)
            if isinstance(config, dict)
            else DEFAULT_UPDATE_CHANNEL
        )
        if branch not in UPDATE_CHANNELS:
            log_warning(f"Invalid shell update channel {branch!r}; using Stable.")
            return DEFAULT_UPDATE_CHANNEL
        return branch

    @property
    def custom_repository(self):
        """The configured custom GitHub repository (owner/name), or empty."""
        config = getattr(self.owner, "config", None)
        return config.get("_shell_custom_repository", "") if isinstance(config, dict) else ""

    @property
    def custom_branch(self):
        """The configured custom branch name, defaulting to main."""
        config = getattr(self.owner, "config", None)
        return config.get("_shell_custom_branch", "main") if isinstance(config, dict) else "main"

    @property
    def branch(self):
        """The Git branch to update from: the channel name, or the custom branch."""
        return self.custom_branch if self.channel == "Custom" else self.channel

    @property
    def repository(self):
        """The GitHub repository to update from: official, or the custom one."""
        return self.custom_repository if self.channel == "Custom" else GITHUB_REPOSITORY

    def set_branch(self, branch):
        """Switch to the Stable or Beta update channel, persist the choice,
        and start a fresh update check."""
        if branch not in UPDATE_CHANNELS[:2]:
            raise ValueError(f"Unsupported shell update channel: {branch}")
        if self.busy:
            raise RuntimeError("Wait for the current shell update task to finish.")
        config = getattr(self.owner, "config", None)
        if not isinstance(config, dict):
            raise RuntimeError("Shell update settings are unavailable.")
        if config.get("_shell_update_branch", DEFAULT_UPDATE_CHANNEL) == branch:
            return

        config["_shell_update_branch"] = branch
        save_config = getattr(self.owner, "save_config_file", None)
        if callable(save_config):
            save_config()
        self.available = False
        self.remote_info = None
        self.status = f"Checking the {branch} update channel..."
        self.changed.emit()
        self.check()

    def set_custom_source(self, repository, branch):
        """Switch to the Custom channel with a validated repository and
        branch, persist the settings, and start a fresh update check."""
        if self.busy:
            raise RuntimeError("Wait for the current shell update task to finish.")
        if not isinstance(repository, str) or not isinstance(branch, str):
            raise ValueError("Enter a public GitHub repository and branch.")
        repository, branch = repository.strip(), branch.strip()
        validate_custom_source(repository, branch)
        config = getattr(self.owner, "config", None)
        if not isinstance(config, dict):
            raise RuntimeError("Shell update settings are unavailable.")
        if (self.channel, self.custom_repository, self.custom_branch) == ("Custom", repository, branch):
            return
        config.update({
            "_shell_update_branch": "Custom",
            "_shell_custom_repository": repository,
            "_shell_custom_branch": branch,
        })
        save_config = getattr(self.owner, "save_config_file", None)
        if callable(save_config):
            save_config()
        self.available = False
        self.remote_info = None
        self.status = f"Checking {repository} branch {branch}..."
        self.changed.emit()
        self.check()

    def check(self):
        """Start an asynchronous GitHub update check for the active source,
        together with a check for missing dependencies, unless one is already
        running."""
        if self.busy:
            return
        branch, repository, channel = self.branch, self.repository, self.channel
        try:
            validate_custom_source(repository, branch)
        except ValueError as error:
            self.available = False
            self.remote_info = None
            self.status = f"Could not check GitHub for shell updates: {error}"
            log_warning(self.status)
            self.changed.emit()
            return
        self.busy = True
        self.status = f"Checking GitHub {repository} branch {branch} for shell updates..."
        self.changed.emit()
        self.run_async(
            lambda: self._check_all(branch, repository, channel), self._complete_all_checks,
        )

    def _check_all(self, branch, repository, channel):
        """Check the dependencies and GitHub on a worker thread.

        Returns (dependency report, remote info or exception), so missing
        packages are still reported when GitHub cannot be reached.
        """
        report = check_dependencies(self.root)
        try:
            return report, self._check_remote(branch, repository, channel)
        except Exception as error:
            return report, error

    def _complete_all_checks(self, result):
        """Store the dependency report, then apply the GitHub result."""
        if isinstance(result, Exception):
            self._complete_check(result)
            return
        report, remote_result = result
        self._set_dependencies(report)
        self._complete_check(remote_result)

    def _set_dependencies(self, report):
        """Keep a new dependency report and announce newly missing packages once."""
        self.dependencies = report
        self.dependency_message = ""
        for error in report.errors:
            log_warning(error)
        config = getattr(self.owner, "config", None)
        if not isinstance(config, dict):
            return
        missing = list(report.missing)
        if report.errors or config.get("_missing_dependencies_notified", []) == missing:
            return
        config["_missing_dependencies_notified"] = missing
        save_config = getattr(self.owner, "save_config_file", None)
        if callable(save_config):
            save_config()
        if missing:
            log_warning(report.summary())
            self._send_notification(
                "Titans Shell is missing dependencies",
                f"{', '.join(missing)}. Install them in Settings > About Device > System Update.",
            )

    def install_missing_dependencies(self):
        """Install the packages the last check found missing, then check again."""
        report = self.dependencies
        if self.busy or report is None or not report.missing:
            return
        operation_id = None
        if report.system:
            from Application.core.privilege_manager import get_privilege_manager

            allowed, reason, operation_id = get_privilege_manager().authorize_operation("system_update")
            if not allowed:
                self.dependency_message = f"Could not install the missing packages: {reason}"
                self.changed.emit()
                self.packages_finished.emit(False)
                return
        self.busy = True
        self.installing = True
        self.dependency_message = "Installing missing packages... authenticate if prompted."
        self.changed.emit()

        def work():
            """Install, then check again; returns (failure or None, new report)."""
            failure = None
            try:
                install_dependencies(report)
            except Exception as error:
                failure = error
            return failure, check_dependencies(self.root)

        self.run_async(
            work, lambda result: self._complete_dependency_install(report, operation_id, result),
        )

    def _complete_dependency_install(self, requested, operation_id, result):
        """Show the outcome of a dependency install on the UI thread."""
        self.busy = False
        self.installing = False
        failure, report = (result, requested) if isinstance(result, Exception) else result
        if operation_id is not None:
            from Application.core.privilege_manager import get_privilege_manager

            installed = not set(requested.system) & set(report.system) and not report.errors
            get_privilege_manager().complete_operation(
                operation_id, "system_update", "succeeded" if installed else "failed",
            )
        self._set_dependencies(report)
        if failure is not None:
            self.dependency_message = f"Could not install everything. {failure}"
            log_error(self.dependency_message)
        elif not report.missing:
            self.dependency_message = "Missing packages installed. Restart Titans Shell to use them."
        self.changed.emit()
        self.packages_finished.emit(failure is None and not report.missing and not report.errors)

    def _check_remote(self, branch, repository, channel):
        """Compare the remote branch tree with local build-file hashes.

        Runs on a worker thread; returns the remote info extended with the
        changed and removed file lists.
        """
        remote = fetch_branch_tree(branch, repository)
        try:
            manifest = self._read_manifest()
        except (OSError, ValueError):
            manifest = {}
        names = set(build_files(self.root))
        names.update(
            name for name in set(remote["files"]) | set(manifest)
            if is_update_file_name(name) and (self.root / name).is_file()
        )
        kept = _kept_user_files(self.root, remote["files"], manifest)
        local_files = {
            name: _git_blob_sha((self.root / name).read_bytes()) for name in names - kept
        }
        changed_files = sorted(
            name
            for name in (set(remote["files"]) | set(local_files)) - kept
            if remote["files"].get(name) != local_files.get(name)
        )
        return {**remote, "branch": branch, "repository": repository,
                "channel": channel, "changed_files": changed_files,
                "removed_files": sorted(set(local_files) - set(remote["files"]))}

    def _read_manifest(self):
        """Read the installed manifest, raising ValueError when it is not valid."""
        manifest = json.loads((self.root / MANIFEST_NAME).read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or not manifest:
            raise ValueError("The installed shell manifest is invalid.")
        return manifest

    def _edited_build_files(self, remote_files, manifest):
        """Shell files changed on this PC since they were installed.

        Missing files are not listed (the update restores them), nor are files
        that already match GitHub.
        """
        edited = []
        for name in build_files(self.root):
            content = (self.root / name).read_bytes()
            if (
                name in manifest
                and hashlib.sha256(content).hexdigest() != manifest[name]
                and _git_blob_sha(content) != remote_files.get(name)
            ):
                edited.append(name)
        return edited

    def _complete_check(self, result):
        """Apply an update-check result on the UI thread.

        Marks an update available only when files changed and the remote
        version is not older; updates the status text and notifies once.
        """
        self.busy = False
        if isinstance(result, Exception):
            self.available = False
            self.remote_info = None
            self.status = f"Could not check GitHub for shell updates: {result}"
            log_warning(self.status)
        else:
            self.remote_info = result
            older = _remote_is_older(result.get("version"), self.current_version)
            self.available = bool(result["changed_files"]) and not older
            if self.available:
                self.status = (
                    f"Shell update available on GitHub {result['repository']} "
                    f"branch {result['branch']} "
                    f"({result['sha'][:7]}; {len(result['changed_files'])} changed files)."
                )
                self._notify_available(result["sha"], result["branch"], result["repository"])
            elif older:
                self.status = (
                    f"The shell is up to date; GitHub {result['repository']} branch "
                    f"{result['branch']} has an older version ({result['version']})."
                )
            else:
                self.status = (
                    f"The shell is up to date with GitHub {result['repository']} branch {result['branch']}."
                )
        self.changed.emit()

    def _notify_available(self, commit_sha, branch, repository):
        """Show a desktop notification for a newly seen update commit.

        Remembers the notified commit per source in the shell config so the
        same update is only announced once.
        """
        config = getattr(self.owner, "config", None)
        notified = config.get("_github_shell_update_notified", {}) if isinstance(config, dict) else {}
        key = branch if repository == GITHUB_REPOSITORY else f"{repository}/{branch}"
        previous_sha = notified.get(key) if isinstance(notified, dict) else None
        if previous_sha == commit_sha:
            return

        if isinstance(config, dict):
            config["_github_shell_update_notified"] = {
                **(notified if isinstance(notified, dict) else {}),
                key: commit_sha,
            }
            save_config = getattr(self.owner, "save_config_file", None)
            if callable(save_config):
                save_config()

        self._send_notification(
            "Titans Shell update available",
            f"GitHub {repository} branch {branch} has a new shell update ({commit_sha[:7]}).",
        )

    def _send_notification(self, title, message):
        """Show a desktop notification, logging when that is not possible."""
        notify(title, message)

    def install(self):
        """Start installing the confirmed available update asynchronously."""
        self._refresh_installed_version(str(self.root / "VERSION"))
        if self.busy or not self.available or self.remote_info is None:
            return
        self.busy = True
        self.installing = True
        self.status = "Installing the confirmed GitHub shell update..."
        self.changed.emit()
        remote_info = self.remote_info
        self.run_async(
            lambda: self._install_and_check(remote_info),
            self._complete_install,
        )

    def _install_and_check(self, remote_info):
        """Install the update, then check whether it needs packages that are missing."""
        result = self._install_remote(remote_info)
        return {**result, "dependencies": check_dependencies(self.root)}

    def _complete_install(self, result):
        """Finish an install on the UI thread and decide whether a restart is needed.

        Compares installed files with the manifest recorded at startup;
        restart-free files and refreshable sound assets avoid a restart.
        """
        self.busy = False
        self.installing = False
        if isinstance(result, Exception):
            self.status = f"Shell update failed: {result}"
            log_error(self.status)
        else:
            self.available = False
            self.remote_info = None
            if result.get("dependencies") is not None:
                self._set_dependencies(result["dependencies"])
            self.current_version = self._read_installed_version()
            installed_manifest = result.get("installed_manifest")
            changed_files = result.get("changed_files")
            if (
                self._runtime_manifest is None
                or not isinstance(installed_manifest, dict)
                or not isinstance(changed_files, list)
            ):
                self.restart_required = True
            else:
                runtime_changes = _changed_manifest_files(
                    self._runtime_manifest,
                    {name: digest for name, digest in installed_manifest.items() if is_build_file_name(name)},
                )
                all_changes = set(changed_files) | set(runtime_changes)
                self.restart_required = self.restart_required or any(
                    name not in RESTART_FREE_FILES and not _is_sound_asset(name)
                    and not _is_tool_file(name)
                    and (is_build_file_name(name) or is_user_file_name(name))
                    for name in all_changes
                )
                sound_changes = [name for name in all_changes if _is_sound_asset(name)]
                if sound_changes:
                    player = getattr(self.owner, "nav_sound", None)
                    forget = getattr(player, "forget", None)
                    if not callable(forget):
                        log_warning("Could not refresh navigation sounds; restart is required.")
                        self.restart_required = True
                    else:
                        try:
                            for name in sound_changes:
                                forget(self.root / name)
                        except (OSError, RuntimeError) as error:
                            log_warning(f"Could not refresh navigation sounds: {error}")
                            self.restart_required = True
            self.status = (
                f"Shell update installed from GitHub {result.get('repository', GITHUB_REPOSITORY)} "
                f"branch {result['branch']} "
                f"({result['sha'][:7]}). "
                + ("Restart Titans Shell to apply it." if self.restart_required
                   else "Update complete; no shell restart is needed.")
            )
        self.changed.emit()
        if isinstance(result, Exception):
            return
        if self.dependencies is not None and self.dependencies.missing:
            self.packages_needed.emit()
        if self.restart_required:
            self.installed.emit()

    def _install_remote(self, remote_info):
        """Install the update on a worker thread via Git or archive download.

        Refuses to downgrade, then picks a Git fast-forward for checkouts or
        a verified archive replacement otherwise.
        """
        if not self.root.is_dir():
            raise RuntimeError(f"Shell installation directory does not exist: {self.root}")
        _validate_build_files(remote_info.get("files"))
        if _remote_is_older(remote_info.get("version"), self._read_installed_version()):
            raise RuntimeError("The selected source has an older shell version. Check again before installing.")
        if (self.root / ".git").exists():
            return self._update_git_checkout(remote_info)
        return self._update_archive(remote_info)

    def _run_git(self, *args):
        """Run a git command in the shell root without prompts, raising on failure."""
        result = subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        if result.returncode:
            message = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(message or "Git command failed.")
        return result.stdout.strip()

    def _update_git_checkout(self, remote_info):
        """Update a Git checkout of the shell to the checked commit.

        Requires a clean working tree, fetches and fast-forwards (or detaches
        for custom sources), rewrites the manifest atomically, and verifies
        the shell files afterwards.
        """
        if self._run_git(
            "status", "--porcelain", "--untracked-files=normal", "--",
            ".", f":(exclude){MANIFEST_NAME}", ":(exclude)Assets/Inputs",
        ):
            raise RuntimeError(
                "This Git checkout has local changes. Preserve them and update it manually."
            )

        previous_manifest = make_release_manifest(self.root)
        branch = remote_info["branch"]
        repository = remote_info.get("repository", GITHUB_REPOSITORY)
        validate_custom_source(repository, branch)
        self._run_git("fetch", "--no-tags", f"https://github.com/{repository}.git", f"refs/heads/{branch}")
        if remote_info.get("version") is not None and self._run_git("rev-parse", "FETCH_HEAD") != remote_info["sha"]:
            raise RuntimeError("The versioned update changed since the check. Check again before installing.")
        if remote_info.get("channel") == "Custom" and self._run_git("rev-parse", "FETCH_HEAD") != remote_info["sha"]:
            raise RuntimeError("The custom branch changed since the update check. Check again before installing.")
        # The manifest is written again below. Changed controller profiles are
        # put aside for the switch, then put back.
        profiles = {
            name: (self.root / name).read_bytes() if (self.root / name).is_file() else None
            for name in self._run_git("diff", "--name-only", "-z", "HEAD", "--", "Assets/Inputs").split("\0")
            if name
        }
        own_files = [*profiles]
        if self._run_git("ls-files", "--", MANIFEST_NAME):
            own_files.append(MANIFEST_NAME)
        if own_files:
            self._run_git("checkout", "HEAD", "--", *own_files)
        try:
            if remote_info.get("channel") == "Custom":
                self._run_git("switch", "--detach", "FETCH_HEAD")
            elif self._run_git("branch", "--list", branch):
                self._run_git("switch", branch)
                self._run_git("merge", "--ff-only", "FETCH_HEAD")
            else:
                self._run_git("switch", "--create", branch, "FETCH_HEAD")
            # Recorded before the user's own profiles return, so they are not
            # mistaken for files that came with the shell.
            installed_manifest = {
                name: digest for name, digest in make_release_manifest(self.root).items()
                if not is_user_file_name(name) or name in remote_info["files"]
            }
        finally:
            for name, content in profiles.items():
                if content is None:
                    (self.root / name).unlink(missing_ok=True)
                else:
                    (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                    (self.root / name).write_bytes(content)
        if (self.root / "VERSION").is_file():
            _parse_version((self.root / "VERSION").read_bytes())
        manifest_path = self.root / MANIFEST_NAME
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=self.root,
            prefix=".shell-manifest-",
            suffix=".tmp",
            delete=False,
        ) as manifest_file:
            temporary_manifest = Path(manifest_file.name)
            json.dump(installed_manifest, manifest_file, indent=2, sort_keys=True)
            manifest_file.write("\n")
        try:
            os.replace(temporary_manifest, manifest_path)
        finally:
            temporary_manifest.unlink(missing_ok=True)
        errors, _ = check_shell(self.root)
        if errors:
            raise RuntimeError(
                "The GitHub update completed, but shell verification failed: "
                + "; ".join(errors[:5])
            )
        return {
            "sha": self._run_git("rev-parse", "HEAD"),
            "branch": branch,
            "repository": repository,
            "mode": "git",
            "changed_files": _changed_manifest_files(previous_manifest, installed_manifest),
            "installed_manifest": installed_manifest,
        }

    def _remove_empty_folders(self, removed_names):
        """Remove folders that are empty now that their last file was removed."""
        for name in removed_names:
            for parent in (self.root / name).parents:
                if parent == self.root:
                    break
                try:
                    parent.rmdir()
                except OSError:
                    break

    def _update_archive(self, remote_info):
        """Update a non-Git shell installation from a GitHub zip archive.

        Downloads the commit archive, verifies every file hash and size,
        stages the new files, backs up existing ones, and swaps them in with
        a rollback if installation or verification fails.
        """
        repository = remote_info.get("repository", GITHUB_REPOSITORY)
        validate_custom_source(repository, remote_info["branch"])
        if not re.fullmatch(r"[0-9a-f]{40}", remote_info["sha"]):
            raise ValueError("Invalid GitHub commit hash.")
        old_manifest = self._read_manifest()
        edited = self._edited_build_files(remote_info["files"], old_manifest)
        if edited:
            raise RuntimeError(
                "These shell files were changed on this PC and would be overwritten. "
                "Restore them before updating: " + "; ".join(edited[:5])
            )

        archive_data = _read_url(
            f"https://codeload.github.com/{repository}/zip/{remote_info['sha']}",
            "application/zip",
            MAX_ARCHIVE_BYTES,
        )
        remote_files = remote_info["files"]
        staged_data = {}

        with zipfile.ZipFile(BytesIO(archive_data)) as archive:
            names = archive.namelist()
            top_level = {
                PurePosixPath(name).parts[0]
                for name in names
                if PurePosixPath(name).parts
            }
            if len(top_level) != 1:
                raise ValueError("GitHub archive has an unexpected directory structure.")
            prefix = next(iter(top_level)) + "/"
            total_size = 0
            for name, expected_sha in remote_files.items():
                safe_path = _safe_build_path(name)
                archive_name = prefix + safe_path.as_posix()
                try:
                    info = archive.getinfo(archive_name)
                except KeyError as error:
                    raise ValueError(f"GitHub archive is missing {name}.") from error
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode) or info.is_dir():
                    raise ValueError(f"GitHub archive contains an unsafe entry for {name}.")
                if info.file_size > MAX_ARCHIVE_FILE_BYTES:
                    raise ValueError(f"GitHub archive file is too large: {name}")
                total_size += info.file_size
                if total_size > MAX_ARCHIVE_BYTES:
                    raise ValueError("GitHub archive contains too much shell data.")
                content = archive.read(info)
                if _git_blob_sha(content) != expected_sha:
                    raise ValueError(f"GitHub archive hash mismatch for {name}.")
                staged_data[name] = content

        if "VERSION" in staged_data:
            _parse_version(staged_data["VERSION"])
        kept = _kept_user_files(self.root, remote_files, old_manifest)
        for name in kept:
            staged_data.pop(name, None)
        manifest = {
            name: hashlib.sha256(content).hexdigest()
            for name, content in staged_data.items()
        }
        manifest.update({name: old_manifest[name] for name in kept if name in old_manifest})
        manifest_content = (
            json.dumps(manifest, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")
        with tempfile.TemporaryDirectory(
            prefix=".titans-update-",
            dir=self.root,
        ) as temporary_directory:
            temporary_root = Path(temporary_directory)
            for name, content in staged_data.items():
                stage_path = temporary_root / "stage" / name
                stage_path.parent.mkdir(parents=True, exist_ok=True)
                stage_path.write_bytes(content)
                if name.endswith((".sh", ".desktop")):
                    # Files uploaded on the GitHub website have no executable flag.
                    stage_path.chmod(0o755)
            staged_manifest = temporary_root / "stage" / MANIFEST_NAME
            staged_manifest.write_bytes(manifest_content)

            # Everything installed before, or lying in the shell's own folders, that
            # the repository no longer has.
            removed_names = (
                (set(old_manifest) | set(build_files(self.root))) - set(remote_files) - kept
            )
            target_names = sorted(set(staged_data) | removed_names | {MANIFEST_NAME})
            original_exists = {}
            for name in target_names:
                target = self.root / _safe_build_path(name)
                if target.is_symlink():
                    raise ValueError(f"Refusing to replace a symlink: {name}")
                original_exists[name] = target.exists()
                if target.exists():
                    if not target.is_file():
                        raise ValueError(f"Refusing to replace a non-file: {name}")
                    backup = temporary_root / "backup" / name
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, backup)

            try:
                for name in sorted(staged_data):
                    target = self.root / _safe_build_path(name)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(temporary_root / "stage" / name, target)
                os.replace(staged_manifest, self.root / MANIFEST_NAME)
                for name in removed_names:
                    (self.root / _safe_build_path(name)).unlink(missing_ok=True)
                errors, _ = check_shell(self.root)
                if errors:
                    raise RuntimeError(
                        "Updated shell failed verification: " + "; ".join(errors[:5])
                    )
            except Exception as error:
                rollback_errors = []
                for name in reversed(target_names):
                    target = self.root / _safe_build_path(name)
                    try:
                        if original_exists[name]:
                            backup = temporary_root / "backup" / name
                            if backup.exists():
                                os.replace(backup, target)
                        elif target.exists():
                            target.unlink()
                    except OSError as rollback_error:
                        rollback_errors.append(f"{name}: {rollback_error}")
                if rollback_errors:
                    raise RuntimeError(
                        f"{error}; rollback was incomplete: {'; '.join(rollback_errors)}"
                    ) from error
                raise
            self._remove_empty_folders(removed_names)

        return {
            "sha": remote_info["sha"],
            "branch": remote_info["branch"],
            "repository": repository,
            "mode": "archive",
            "changed_files": _changed_manifest_files(old_manifest, manifest),
            "installed_manifest": manifest,
        }
