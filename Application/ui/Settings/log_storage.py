from collections import deque
from pathlib import Path
import threading


MAX_LOG_FILE_BYTES = 5 * 1024 * 1024
MAX_LOG_ENTRY_CHARS = 8192
_LOG_FILE_LOCK = threading.RLock()
_TRUNCATION_MARKER = "\n[truncated]"


def bound_log_fields(message, details=""):
    """Keep one in-memory log entry within a fixed character budget."""
    message = str(message).strip()
    details = str(details).strip() if details else ""
    if len(message) + len(details) > MAX_LOG_ENTRY_CHARS:
        if len(message) >= MAX_LOG_ENTRY_CHARS - len(_TRUNCATION_MARKER):
            message = message[:MAX_LOG_ENTRY_CHARS - len(_TRUNCATION_MARKER)] + _TRUNCATION_MARKER
            details = ""
        else:
            remaining = MAX_LOG_ENTRY_CHARS - len(message)
            details = details[:remaining - len(_TRUNCATION_MARKER)] + _TRUNCATION_MARKER
    return message, details


def _trim_to_limit(path):
    with path.open("rb") as log_file:
        log_file.seek(0, 2)
        size = log_file.tell()
        log_file.seek(max(0, size - MAX_LOG_FILE_BYTES))
        tail = log_file.read(MAX_LOG_FILE_BYTES)
    if size > MAX_LOG_FILE_BYTES:
        first_newline = tail.find(b"\n")
        tail = tail[first_newline + 1:] if first_newline >= 0 else b""
    with path.open("wb") as log_file:
        log_file.write(tail)


def append_log_line(path: Path, line: str):
    """Append a log record while keeping the current file and one backup bounded."""
    path = Path(path)
    backup_path = path.with_name(path.name + ".1")
    encoded_size = len(line.encode("utf-8"))

    with _LOG_FILE_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            size = path.stat().st_size
            if size > MAX_LOG_FILE_BYTES:
                _trim_to_limit(path)
                size = path.stat().st_size
            if size + encoded_size > MAX_LOG_FILE_BYTES:
                backup_path.unlink(missing_ok=True)
                path.replace(backup_path)
        with path.open("a", encoding="utf-8") as log_file:
            log_file.write(line)


def clear_log_file(path: Path, line: str):
    """Replace the current log and remove its rotated backup."""
    path = Path(path)
    backup_path = path.with_name(path.name + ".1")
    with _LOG_FILE_LOCK:
        backup_path.unlink(missing_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(line, encoding="utf-8")


def read_recent_log_lines(path: Path, limit: int):
    """Read at most the bounded tail of a log file and return its latest lines."""
    path = Path(path)
    if limit <= 0:
        return []
    with _LOG_FILE_LOCK:
        with path.open("rb") as log_file:
            log_file.seek(0, 2)
            size = log_file.tell()
            offset = max(0, size - MAX_LOG_FILE_BYTES)
            log_file.seek(offset)
            tail = log_file.read(MAX_LOG_FILE_BYTES)
    if offset:
        first_newline = tail.find(b"\n")
        tail = tail[first_newline + 1:] if first_newline >= 0 else b""
    lines = tail.decode("utf-8", errors="replace").splitlines(keepends=True)
    return deque(lines, maxlen=limit)


def echo(text):
    """Print a line; the terminal Titans was started from may be gone, for example while the PC shuts down."""
    try:
        print(text)
    except (OSError, ValueError):
        pass
