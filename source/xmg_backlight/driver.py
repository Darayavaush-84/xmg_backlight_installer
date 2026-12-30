"""Exclusive hardware lock and UI-safe log formatting."""

from __future__ import annotations

import fcntl
import html
import os
import time
from contextlib import contextmanager

from .constants import CONFIG_DIR
from .storage import ensure_config_dir

HARDWARE_LOCK_TIMEOUT_SECONDS = 8.0
HARDWARE_LOCK_PATH = os.path.join(CONFIG_DIR, "hardware.lock")


class HardwareBusyError(TimeoutError):
    pass


LOG_COLORS = {
    "info": "#e5e7eb",
    "cmd": "#7dd3fc",
    "stdout": "#c7f9cc",
    "stderr": "#fca5a5",
    "error": "#f87171",
}


def format_log(text, level="info"):
    color = LOG_COLORS.get(level, LOG_COLORS["info"])
    return f'<span style="color:{color}">{html.escape(str(text))}</span>'


@contextmanager
def hardware_lock(timeout: float = HARDWARE_LOCK_TIMEOUT_SECONDS):
    ensure_config_dir()
    descriptor = os.open(
        HARDWARE_LOCK_PATH,
        os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW,
        0o600,
    )
    os.fchmod(descriptor, 0o600)
    lock_file = os.fdopen(descriptor, "a+", encoding="utf-8")
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise HardwareBusyError("Timed out waiting for keyboard controller lock")
                time.sleep(0.05)
        yield
    finally:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        finally:
            lock_file.close()
