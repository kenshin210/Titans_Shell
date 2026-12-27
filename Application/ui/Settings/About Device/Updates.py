import codecs
import re
import shutil
from importlib import import_module
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from Application.styles import load_stylesheet
from Application.ui.Settings.AsyncTask import TaskRunnerMixin, run_command
from Application.ui.Settings.DebugLogging import log_error, log_info, log_warning
from Application.core import admin_helper
from Application.core.github_update import GitHubUpdateService, UPDATE_CHANNELS
from Application.core.privilege_manager import get_privilege_manager

device_styles = import_module("Application.ui.Settings.About Device.DeviceStyles")


def is_arch_based():
    """Return True when /etc/os-release identifies an Arch-based distribution
    via its ID or ID_LIKE fields."""
    try:
        lines = Path("/etc/os-release").read_text(encoding="utf-8").lower().splitlines()
    except OSError:
        return False
    for line in lines:
        if line.startswith(("id=", "id_like=")):
            if "arch" in line.split("=", 1)[1].strip('"').split():
                return True
    return False


class SystemUpdate(QObject):
    changed = pyqtSignal()

    def __init__(self, parent):
        """Initialize the shared update task state: process handle, status and
        output buffers, progress tracking, and privilege audit bookkeeping."""
        super().__init__(parent)
        self.process = None
        self.status = ""
        self.output = ""
        self.total = 0
        self.started = 0
        self.progress = None
        self.progress_text = "Waiting to update"
        self._pending = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.audit_operation = None
        self.audit_operation_id = None

    def start(
        self,
        job,
        names=(),
        operation="update",
        audit_operation=None,
        audit_operation_id=None,
    ):
        """Start an update or repair job of the admin helper in a QProcess.

        Resets progress state, merges stdout/stderr with a C locale for stable
        parsing, and records audit details for completion reporting.
        """
        if self.process is not None:
            return
        self.operation = operation
        self.audit_operation = audit_operation
        self.audit_operation_id = audit_operation_id
        self.status = f"{'Repairing packages' if operation == 'repair' else 'Updating'}... authenticate if prompted."
        self.output = ""
        self.total = self.started = 0
        self.progress = None
        self.progress_text = "Preparing repair..." if operation == "repair" else "Preparing update..."
        self._pending = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            command = admin_helper.command(job, names)
        except admin_helper.AdminError as error:
            log_warning(f"System {operation} was not started: {error}")
            self.status = str(error)
            self.progress = 0
            self.progress_text = f"{operation.title()} failed"
            if not self._finish_audit("failed", None):
                self.status += " Privilege audit log could not be updated."
            self.changed.emit()
            return
        process = QProcess(self)
        self.process = process
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("LC_ALL", "C")
        process.setProcessEnvironment(environment)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._read_output)
        process.finished.connect(self._finished)
        process.errorOccurred.connect(self._error)
        process.setStandardInputFile(QProcess.nullDevice())
        self.changed.emit()
        process.start(command[0], command[1:])

    def _read_output(self):
        """Decode new process output incrementally, append it to the capped
        output buffer, and parse each complete line for progress updates."""
        text = self._decoder.decode(bytes(self.process.readAllStandardOutput()))
        if not text:
            return
        self.output = (self.output + text)[-200000:]
        self._pending += text
        lines = re.split(r"[\r\n]", self._pending)
        self._pending = lines.pop()
        for line in lines:
            self._parse_line(line)
        self.changed.emit()

    def _parse_line(self, line):
        """Update progress from a pacman output line.

        Captures the total package count, counts per-package install/upgrade
        actions to compute a percentage, and switches to an indeterminate
        "finishing" phase when post-transaction hooks begin.
        """
        match = re.search(r"\bPackages \((\d+)\)", line)
        if match:
            self.total = int(match.group(1))
        if re.search(r"^\s*(?:\(\s*\d+/\s*\d+\)\s*)?"
                     r"(?:installing|upgrading|reinstalling|downgrading|removing)\s+\S+", line):
            self.started += 1
            if self.total:
                self.progress = min(99, (self.started - 1) * 100 // self.total)
                self.progress_text = f"Package {min(self.started, self.total)} of {self.total}"
        elif line.startswith(":: Running post-transaction hooks"):
            self.progress = None
            self.progress_text = "Finishing repair..." if self.operation == "repair" else "Finishing update..."

    def _finished(self, exit_code, exit_status):
        """Handle process completion: flush remaining output, set the final
        status/progress based on the exit code, record the privilege audit
        outcome, and release the QProcess."""
        self._read_output()
        tail = self._decoder.decode(b"", final=True)
        if tail:
            self.output = (self.output + tail)[-200000:]
            self._pending += tail
        if self._pending:
            self._parse_line(self._pending)
        succeeded = exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0
        cancelled = exit_status == QProcess.ExitStatus.NormalExit and exit_code == admin_helper.CANCELLED
        if succeeded:
            log_info(f"System {self.operation} completed.")
            self.status = (
                "Package repair complete. Run File Check again to verify; restart if core packages changed."
                if self.operation == "repair"
                else "Update complete. Restart the device to apply kernel and core updates."
            )
            self.progress = 100
            self.progress_text = "Repair complete" if self.operation == "repair" else "Update complete"
        else:
            log_warning(f"System {self.operation} exited with code {exit_code} ({exit_status.name}).")
            if exit_status == QProcess.ExitStatus.NormalExit and exit_code >= admin_helper.FIRST_HELPER_CODE:
                # Not from pacman: the password question or the helper itself ended it.
                self.status = admin_helper.failure_text(exit_code, self.output)
            else:
                self.status = f"{self.operation.title()} failed (exit code {exit_code}). See the log below."
            self.progress = 0
            self.progress_text = f"{self.operation.title()} {'cancelled' if cancelled else 'failed'}"
        if not self._finish_audit(
            "succeeded" if succeeded else "cancelled" if cancelled else "failed", exit_code,
        ):
            self.status += " Privilege audit log could not be updated."
        self._release_process()

    def _error(self, error):
        """Handle QProcess errors, treating FailedToStart as fatal (audit and
        release the process) and merely reporting other process errors."""
        if error == QProcess.ProcessError.FailedToStart:
            log_error(f"System {self.operation} failed to start: {self.process.errorString()}")
            self.status = f"Could not start the {self.operation} command: {self.process.errorString()}"
            self.progress = 0
            self.progress_text = f"{self.operation.title()} failed"
            if not self._finish_audit("failed", None):
                self.status += " Privilege audit log could not be updated."
            self._release_process()
        else:
            log_warning(f"System update process error: {self.process.errorString()}")
            self.status = f"Update process error: {self.process.errorString()}"
            self.changed.emit()

    def _finish_audit(self, status, return_code):
        """Record the operation outcome in the privilege audit log once,
        returning True when no audit is pending or logging succeeds."""
        if self.audit_operation_id is None:
            return True
        from Application.core.privilege_manager import get_privilege_manager

        operation_id = self.audit_operation_id
        operation = self.audit_operation
        self.audit_operation_id = None
        return get_privilege_manager().complete_operation(
            operation_id,
            operation,
            status,
            return_code=return_code,
        )

    def _release_process(self):
        """Clear and schedule deletion of the finished QProcess, then notify listeners."""
        process = self.process
        self.process = None
        process.deleteLater()
        self.changed.emit()


class SystemUpdateWidget(QWidget, TaskRunnerMixin):
    def __init__(self, shell=None):
        """Build the System Update settings page.

        Reuses shell-wide SystemUpdate and GitHubUpdateService instances, and
        creates controls for shell updates (channel, custom source, install)
        and pacman system updates (check, update, progress, output log).
        """
        super().__init__()
        self.shell = shell
        owner = shell if shell is not None else QApplication.instance()
        self.owner = owner
        if not hasattr(owner, "_system_update"):
            owner._system_update = SystemUpdate(owner)
        self.update_task = owner._system_update
        if not hasattr(owner, "_shell_update_service"):
            owner._shell_update_service = GitHubUpdateService(owner, auto_start=False)
        self.shell_update_service = owner._shell_update_service
        theme_color = shell.get_theme_color() if shell else "#DC143C"

        layout = QVBoxLayout(self)
        device_styles.style_device_page(self, layout)
        # Page style first, then the shared shell button/list styles on top.
        self.setStyleSheet(self.styleSheet() + load_stylesheet(theme_color=theme_color))
        layout.addWidget(device_styles.create_device_page_title("System Update"))

        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        shell_update_title = QLabel("Shell updates")
        layout.addWidget(shell_update_title)
        self.installed_version_label = QLabel()
        self.next_version_label = QLabel()
        self.installed_version_label.setWordWrap(True)
        self.next_version_label.setWordWrap(True)
        layout.addWidget(self.installed_version_label)
        layout.addWidget(self.next_version_label)
        channel_row = QHBoxLayout()
        channel_row.addWidget(QLabel("Update channel:"))
        self.update_channel_combo = QComboBox()
        self.update_channel_combo.addItems(UPDATE_CHANNELS)
        self.update_channel_combo.setCurrentText(self.shell_update_service.channel)
        self.update_channel_combo.currentTextChanged.connect(self._set_update_channel)
        channel_row.addWidget(self.update_channel_combo)
        channel_row.addStretch()
        layout.addLayout(channel_row)
        self.custom_source_row = QWidget()
        custom_layout = QHBoxLayout(self.custom_source_row)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        custom_layout.addWidget(QLabel("GitHub repository:"))
        self.custom_repository = QLineEdit()
        self.custom_repository.setPlaceholderText("owner/repository")
        repository = self.shell_update_service.custom_repository
        self.custom_repository.setText(repository if isinstance(repository, str) else "")
        custom_layout.addWidget(self.custom_repository)
        custom_layout.addWidget(QLabel("Branch:"))
        self.custom_branch = QLineEdit()
        self.custom_branch.setPlaceholderText("main")
        branch = self.shell_update_service.custom_branch
        self.custom_branch.setText(branch if isinstance(branch, str) else "")
        custom_layout.addWidget(self.custom_branch)
        self.apply_custom_button = QPushButton("Apply Custom Source")
        self.apply_custom_button.setObjectName("soundDisplayButton")
        self.apply_custom_button.clicked.connect(self._apply_custom_source)
        custom_layout.addWidget(self.apply_custom_button)
        layout.addWidget(self.custom_source_row)
        self.custom_repository.textChanged.connect(self._sync_shell_update)
        self.custom_branch.textChanged.connect(self._sync_shell_update)
        self.shell_update_status = QLabel()
        self.shell_update_status.setWordWrap(True)
        layout.addWidget(self.shell_update_status)
        shell_actions = QHBoxLayout()
        self.check_shell_button = QPushButton("Check GitHub")
        self.install_shell_button = QPushButton("Install Shell Update")
        for button in (self.check_shell_button, self.install_shell_button):
            button.setObjectName("soundDisplayButton")
            shell_actions.addWidget(button)
        shell_actions.addStretch()
        layout.addLayout(shell_actions)
        self.check_shell_button.clicked.connect(self.shell_update_service.check)
        self.install_shell_button.clicked.connect(self.start_shell_update)
        self.dependency_status = QLabel()
        self.dependency_status.setWordWrap(True)
        layout.addWidget(self.dependency_status)
        dependency_actions = QHBoxLayout()
        self.install_dependencies_button = QPushButton("Install Missing Packages")
        self.install_dependencies_button.setObjectName("soundDisplayButton")
        self.install_dependencies_button.clicked.connect(self.install_missing_dependencies)
        dependency_actions.addWidget(self.install_dependencies_button)
        dependency_actions.addStretch()
        layout.addLayout(dependency_actions)

        actions = QHBoxLayout()
        self.check_button = QPushButton("Check for Updates")
        self.update_button = QPushButton("Update System")
        for button in (self.check_button, self.update_button):
            button.setObjectName("soundDisplayButton")
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        self.check_button.clicked.connect(self.check_updates)
        self.update_button.clicked.connect(self.start_update)

        self.progress_label = QLabel("Waiting to update")
        layout.addWidget(self.progress_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Pending updates and update progress appear here.")
        layout.addWidget(self.output, stretch=1)

        self.pacman = shutil.which("pacman")
        self.privilege_manager = get_privilege_manager()

        if not is_arch_based() or not self.pacman:
            self.status.setText("System updates are only available on Arch-based systems with pacman.")
            self.check_button.setEnabled(False)
            self.update_button.setEnabled(False)
        elif not self.privilege_manager.check_operation_access("system_update")[0]:
            self.status.setText(
                "System updates are not possible: "
                + self.privilege_manager.check_operation_access("system_update")[1]
            )
            self.update_button.setEnabled(False)
        else:
            self.status.setText("Press Check for Updates to see what is available.")
        self.update_task.changed.connect(self._sync_update)
        self.shell_update_service.changed.connect(self._sync_shell_update)
        if self.update_task.status:
            self._sync_update()
        self._sync_shell_update()

    def _set_update_channel(self, branch):
        """Switch the shell update channel, reverting the combo box and warning
        the user if the service rejects the branch; "Custom" defers to the
        custom source fields."""
        if branch == "Custom":
            self._sync_shell_update()
            return
        try:
            self.shell_update_service.set_branch(branch)
        except (RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Shell Update Channel", str(error))
            self.update_channel_combo.blockSignals(True)
            self.update_channel_combo.setCurrentText(self.shell_update_service.channel)
            self.update_channel_combo.blockSignals(False)
        self._sync_shell_update()

    def _apply_custom_source(self):
        """Apply the entered custom GitHub repository/branch as the shell
        update source, warning the user on validation errors."""
        try:
            self.shell_update_service.set_custom_source(
                self.custom_repository.text(), self.custom_branch.text(),
            )
        except (RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Custom Shell Source", str(error))
        self._sync_shell_update()

    def _custom_source_pending(self):
        """Return True when "Custom" is selected but the entered repository or
        branch has not yet been applied to the shell update service."""
        return self.update_channel_combo.currentText() == "Custom" and (
            self.shell_update_service.channel != "Custom"
            or self.custom_repository.text().strip() != self.shell_update_service.custom_repository
            or self.custom_branch.text().strip() != self.shell_update_service.custom_branch
        )

    def start_shell_update(self):
        """Confirm and install a shell update from GitHub.

        Skips when the service is busy, no update is available, a custom
        source is unapplied, or a package operation/file check is running;
        the confirmation warns about trusting the source and removed files.
        """
        file_check = getattr(self.owner, "_file_check", None)
        if (
            self.shell_update_service.busy
            or not self.shell_update_service.available
            or self._custom_source_pending()
            or self.update_task.process is not None
            or (file_check and file_check.busy)
        ):
            return
        removed = (self.shell_update_service.remote_info or {}).get("removed_files", [])
        removal_notice = (
            f"\nThis update removes {len(removed)} file(s) that are no longer in the source: "
            f"{', '.join(removed[:5])}{'...' if len(removed) > 5 else ''}"
            if removed else ""
        )
        answer = QMessageBox.question(
            self,
            "Install shell update",
            f"Download and install shell files from GitHub "
            f"{self.shell_update_service.repository}, branch "
            f"{self.shell_update_service.branch}?\n\n"
            f"Installed version: {self.shell_update_service.current_version or 'Unavailable'}\n"
            f"Update version: {(self.shell_update_service.remote_info or {}).get('version') or 'Not provided by source'}\n\n"
            f"Only install sources you trust; this will run their code.{removal_notice}\n"
            "You will be asked to restart only if the update requires it.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.shell_update_service.install()

    def install_missing_dependencies(self):
        """Confirm and install the packages the last check found missing."""
        file_check = getattr(self.owner, "_file_check", None)
        report = self.shell_update_service.dependencies
        if (
            self.shell_update_service.busy
            or report is None
            or not report.missing
            or self.update_task.process is not None
            or (file_check and file_check.busy)
        ):
            return
        answer = QMessageBox.question(
            self,
            "Install missing packages",
            f"Install these packages?\n\n{report.summary()}\n\n"
            "System packages come from the Arch repositories and Python packages from PyPI.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.shell_update_service.install_missing_dependencies()

    def check_updates(self):
        """Asynchronously query pending package updates.

        Prefers checkupdates (fresh, read-only sync) over pacman -Qu (local
        database only) and shows the pending package list and count.
        """
        file_check = getattr(self.owner, "_file_check", None)
        if self.update_task.process is not None or (file_check and file_check.busy):
            return
        self.status.setText("Checking for updates...")
        self.check_button.setEnabled(False)
        self.update_button.setEnabled(False)
        self.output.clear()
        checkupdates = shutil.which("checkupdates")

        def work():
            """Run the update query command, returning its result and whether
            the check was fresh (checkupdates) or local (pacman -Qu)."""
            if checkupdates:
                # checkupdates syncs a temporary database, so it never touches the live one.
                return run_command([checkupdates], timeout=120), True
            return run_command([self.pacman, "-Qu"], timeout=30), False

        def done(result):
            """Interpret the update query result, accounting for the tools'
            "nothing pending" exit codes, and display the pending packages."""
            self.check_button.setEnabled(True)
            self.update_button.setEnabled(
                self.privilege_manager.check_operation_access("system_update")[0]
            )
            if isinstance(result, Exception):
                self.status.setText(f"Could not check for updates: {result}")
                return
            command_result, fresh = result
            packages = command_result.stdout.strip()
            # checkupdates exits 2 and pacman -Qu exits 1 when nothing is pending.
            none_pending_code = 2 if fresh else 1
            if command_result.returncode not in (0, none_pending_code):
                self.status.setText(f"Could not check for updates: {command_result.stderr.strip()}")
                return
            if not packages:
                self.status.setText("The system is up to date." if fresh else "No updates in the local package database.")
                return
            count = len(packages.splitlines())
            note = "" if fresh else " (install pacman-contrib for a fresh check)"
            self.status.setText(f"{count} update(s) available{note}.")
            self.output.setPlainText(packages)

        self.run_async(work, done)

    def start_update(self):
        """Confirm and start a full system update (pacman -Syu) through the
        shared update task after privilege authorization succeeds."""
        file_check = getattr(self.owner, "_file_check", None)
        if self.update_task.process is not None or (file_check and file_check.busy):
            return
        if self.shell_update_service.installing:
            self.status.setText("Wait for the shell update or package installation to finish first.")
            return
        answer = QMessageBox.question(
            self,
            "Update system",
            "Run a full system update (pacman -Syu)?\n\nThis can take several minutes. "
            "Do not power off the device while it runs.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        allowed, reason, audit_operation_id = self.privilege_manager.authorize_operation(
            "system_update"
        )
        if not allowed:
            self.status.setText(f"System update denied: {reason}")
            self.update_button.setEnabled(False)
            return

        log_info("Starting system update.")
        self.update_task.start(
            "system-update",
            audit_operation="system_update",
            audit_operation_id=audit_operation_id,
        )


    def _sync_update(self):
        """Mirror the shared update task's status, output, and progress into
        the widget, auto-scrolling the log and updating related controls."""
        self.status.setText(self.update_task.status)
        self.output.setPlainText(self.update_task.output)
        self.output.verticalScrollBar().setValue(self.output.verticalScrollBar().maximum())
        self._sync_controls()
        self.progress_label.setText(self.update_task.progress_text)
        if self.update_task.progress is None:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(self.update_task.progress)
        self._sync_shell_update()

    def _sync_shell_update(self):
        """Refresh the shell update section: channel selection, version labels,
        custom source visibility, status text, and button enablement based on
        the update service state and any unapplied custom source."""
        if not self._custom_source_pending():
            self.update_channel_combo.blockSignals(True)
            self.update_channel_combo.setCurrentText(self.shell_update_service.channel)
            self.update_channel_combo.blockSignals(False)
        custom = self.update_channel_combo.currentText() == "Custom"
        pending = self._custom_source_pending()
        self.installed_version_label.setText(
            f"Installed version: {self.shell_update_service.current_version or 'Unavailable'}"
        )
        if pending:
            next_version = "Apply the custom source first"
        elif self.shell_update_service.busy and not self.shell_update_service.installing:
            next_version = "Checking..."
        elif self.shell_update_service.remote_info is None:
            next_version = "Unknown (check GitHub)"
        elif not self.shell_update_service.available:
            next_version = "No update available"
        else:
            next_version = self.shell_update_service.remote_info.get("version") or "Not provided by source"
        self.next_version_label.setText(f"Next update version: {next_version}")
        self.custom_source_row.setVisible(custom)
        self.custom_source_row.setEnabled(not self.shell_update_service.busy)
        self.shell_update_status.setText(
            "Apply the custom source before checking or installing updates."
            if pending else self.shell_update_service.status
        )
        report = self.shell_update_service.dependencies
        if self.shell_update_service.dependency_message:
            dependency_text = self.shell_update_service.dependency_message
        elif report is None:
            dependency_text = "Not checked yet. They are checked together with GitHub."
        else:
            dependency_text = report.summary()
        self.dependency_status.setText(f"Dependencies: {dependency_text}")
        self.install_dependencies_button.setVisible(report is not None and bool(report.missing))
        self.install_dependencies_button.setEnabled(
            not self.shell_update_service.busy and self.update_task.process is None
        )
        self.update_channel_combo.setEnabled(not self.shell_update_service.busy)
        self.check_shell_button.setEnabled(not self.shell_update_service.busy and not pending)
        self.install_shell_button.setEnabled(
            not self.shell_update_service.busy
            and self.shell_update_service.available
            and self.update_task.process is None
            and not pending
        )

    def _sync_controls(self):
        """Enable or disable the check/update buttons based on running tasks,
        pacman availability, Arch detection, and privilege access."""
        file_check = getattr(self.owner, "_file_check", None)
        available = self.update_task.process is None and not (file_check and file_check.busy)
        can_update = (
            self.privilege_manager
            and self.privilege_manager.check_operation_access("system_update")[0]
        )
        self.check_button.setEnabled(available and bool(self.pacman) and is_arch_based())
        self.update_button.setEnabled(
            available and bool(self.pacman) and is_arch_based() and can_update
        )
