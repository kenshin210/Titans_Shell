# -*- coding: utf-8 -*-
from pathlib import Path
from datetime import datetime
import threading
import sys

from Application.ui.Settings.DebugLogging import migrate_legacy_config_dir
from Application.ui.Settings.log_storage import (
    append_log_line,
    bound_log_fields,
    clear_log_file,
    echo,
    read_recent_log_lines,
)

LOG_DIR = Path.home() / ".config" / "Titans-shell"
LOG_FILE = LOG_DIR / "application.log"

migrate_legacy_config_dir()

class ShellLogger:
    def __init__(self):
        """Initialize per-level and combined in-memory log stores, a listener
        list, and a lock, then load any existing log file from disk."""
        self.lock = threading.Lock()
        self.listeners = []
        self.logs = {
            "Critical": [],
            "Error": [],
            "Warning": [],
            "Information": []
        }
        self.all_logs = []
        self.init_storage()

    def init_storage(self):
        """Ensure the log directory exists and load prior entries from the log file."""
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            if LOG_FILE.exists():
                self.load_from_disk()
        except Exception as e:
            echo(f"[Logger Init Error]: {e}")

    def add_listener(self, callback):
        """Register a callback to be invoked with each new log entry."""
        with self.lock:
            if callback not in self.listeners:
                self.listeners.append(callback)

    def remove_listener(self, callback):
        """Unregister a previously added log listener callback."""
        with self.lock:
            if callback in self.listeners:
                self.listeners.remove(callback)

    def notify_listeners(self, entry):
        """Invoke every registered listener with the new entry, swallowing
        listener errors so logging never breaks the shell."""
        for cb in self.listeners:
            try:
                cb(entry)
            except Exception:
                pass

    def log(self, level, message, details=""):
        """Record a log entry everywhere it is needed.

        Appends to the capped per-level and combined in-memory lists, writes
        a formatted line to the log file, echoes to the console, and notifies
        listeners.
        """
        now = datetime.now()
        timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
        message, details = bound_log_fields(message, details)
        entry = {
            "timestamp": timestamp,
            "level": level,
            "message": message,
            "details": details
        }

        with self.lock:
            if level in self.logs:
                self.logs[level].append(entry)
                # Keep last 500 in memory per category
                if len(self.logs[level]) > 500:
                    self.logs[level].pop(0)

            self.all_logs.append(entry)
            if len(self.all_logs) > 2000:
                self.all_logs.pop(0)

            # Write to disk
            try:
                detail_str = f" | Details: {entry['details']}" if entry['details'] else ""
                append_log_line(
                    LOG_FILE,
                    f"[{timestamp}] [{level.upper()}] {entry['message']}{detail_str}\n",
                )
            except Exception as e:
                echo(f"[Log File Write Error]: {e}")

        # Also echo to console for CLI debugging
        echo(f"[{level.upper()}] {entry['message']}")
        if entry['details']:
            echo(f"   ↳ {entry['details']}")

        self.notify_listeners(entry)

    def critical(self, message, details=""):
        """Log a Critical-level entry."""
        self.log("Critical", message, details)

    def error(self, message, details=""):
        """Log an Error-level entry."""
        self.log("Error", message, details)

    def warning(self, message, details=""):
        """Log a Warning-level entry."""
        self.log("Warning", message, details)

    def info(self, message, details=""):
        """Log an Information-level entry."""
        self.log("Information", message, details)

    def get_logs(self, category=None):
        """Return a copy of the entries for a category, or all entries when no
        valid category is given."""
        with self.lock:
            if category and category in self.logs:
                return list(self.logs[category])
            return list(self.all_logs)

    def clear(self, category=None):
        """Clear one category's entries, or clear everything and reset the
        on-disk log file when no category is given."""
        with self.lock:
            if category and category in self.logs:
                self.logs[category].clear()
            else:
                for k in self.logs:
                    self.logs[k].clear()
                self.all_logs.clear()
                try:
                    clear_log_file(
                        LOG_FILE,
                        f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [INFORMATION] Logs cleared by user.\n",
                    )
                except Exception:
                    pass

    def load_from_disk(self):
        """Rebuild in-memory logs from the last 400 lines of the log file,
        parsing timestamp, level, message, and optional details from each
        formatted line and skipping anything unparsable."""
        if not LOG_FILE.exists():
            return
        try:
            for line in read_recent_log_lines(LOG_FILE, 400):
                line = line.strip()
                if not line.startswith("["):
                    continue
                try:
                    time_part = line[1:20]
                    rest = line[22:]
                    if rest.startswith("["):
                        lvl_end = rest.find("]")
                        lvl_str = rest[1:lvl_end]
                        msg_full = rest[lvl_end+2:]

                        # Match level
                        lvl_map = {
                            "CRITICAL": "Critical",
                            "ERROR": "Error",
                            "WARNING": "Warning",
                            "INFORMATION": "Information",
                            "INFO": "Information"
                        }
                        level = lvl_map.get(lvl_str.upper(), "Information")
                        msg = msg_full
                        details = ""
                        if " | Details: " in msg_full:
                            msg, details = msg_full.split(" | Details: ", 1)

                        entry = {
                            "timestamp": time_part,
                            "level": level,
                            "message": msg,
                            "details": details
                        }
                        if level in self.logs:
                            self.logs[level].append(entry)
                        self.all_logs.append(entry)
                except Exception:
                    continue
        except Exception as e:
            echo(f"[Log Disk Read Error]: {e}")

# Global singleton
logger = ShellLogger()

def log_critical(msg, details=""):
    """Log a Critical-level entry on the shared shell logger."""
    logger.critical(msg, details)

def log_error(msg, details=""):
    """Log an Error-level entry on the shared shell logger."""
    logger.error(msg, details)

def log_warning(msg, details=""):
    """Log a Warning-level entry on the shared shell logger."""
    logger.warning(msg, details)

def log_info(msg, details=""):
    """Log an Information-level entry on the shared shell logger."""
    logger.info(msg, details)

def install_excepthook():
    """Install a sys.excepthook that logs unhandled exceptions as Critical
    entries before deferring to the default hook."""
    def handle_exception(exc_type, exc_value, exc_traceback):
        """Log the unhandled exception with its traceback, letting
        KeyboardInterrupt pass through to the default hook untouched."""
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        import traceback
        tb = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        log_critical(f"Unhandled Exception: {exc_value}", details=tb)
        sys.__excepthook__(exc_type, exc_value, exc_traceback)

    sys.excepthook = handle_exception

