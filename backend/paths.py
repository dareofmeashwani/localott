"""
Path resolution for both dev and frozen (PyInstaller --onefile) execution.

In a frozen build `__file__` points at a temp extraction dir (`sys._MEIPASS`)
that is wiped on every run, so read-only bundled assets and persistent writable
state must be resolved from different roots. In dev, everything stays next to
the source tree exactly as before.
"""

import os
import shutil
import sys
from pathlib import Path

_IS_FROZEN = getattr(sys, "frozen", False)
_WIN = sys.platform.startswith("win")


def is_frozen() -> bool:
    return bool(_IS_FROZEN)


def resource_dir() -> Path:
    """Root for read-only assets bundled with the app (frontend, binaries)."""
    if _IS_FROZEN:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def data_root() -> Path:
    """
    Root for persistent, writable state (library metadata, profiles, downloads).

    Frozen: ``~/.localott`` by default, overridable via the ``LOCALOTT_HOME`` env
    var. Dev: the backend source dir, preserving the existing ``backend/data`` and
    ``backend/downloads`` layout.
    """
    if _IS_FROZEN:
        override = os.getenv("LOCALOTT_HOME")
        root = Path(override).expanduser() if override else Path.home() / ".localott"
        root.mkdir(parents=True, exist_ok=True)
        return root
    return Path(__file__).resolve().parent


def bundled_bin(name: str) -> str | None:
    """
    Absolute path to a native helper binary (ffmpeg/ffprobe/aria2c).

    Frozen: prefer the copy bundled under ``<resource_dir>/bin``; fall back to
    ``PATH``. Dev: look it up on ``PATH``.
    """
    if _IS_FROZEN:
        exe = resource_dir() / "bin" / (f"{name}.exe" if _WIN else name)
        if exe.exists():
            if not _WIN:
                # The executable bit can be dropped when PyInstaller unpacks a
                # binary into a subdirectory (notably on Linux onefile builds);
                # restore it so the helper can actually be launched.
                try:
                    exe.chmod(exe.stat().st_mode | 0o111)
                except OSError:
                    pass
            return str(exe)
    return shutil.which(name)
