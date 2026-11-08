"""
Persistent metadata cache for the video library.

Stores scanned_paths + full video db so the server can boot
instantly without rescanning, and background updates are persisted.
"""

import json
import threading
from pathlib import Path

_FILE = Path(__file__).parent / "data" / "metadata.json"
_lock = threading.Lock()


def exists() -> bool:
    return _FILE.exists()


def load() -> dict:
    """Return raw dict: {version, scanned_paths, videos}. Empty dict on error."""
    try:
        return json.loads(_FILE.read_text())
    except Exception:
        return {}


def save(db: dict, scanned_paths: list[str]) -> None:
    """Atomically write metadata to disk (write-tmp then rename)."""
    _FILE.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "version":       1,
        "scanned_paths": list(scanned_paths),
        "videos":        dict(db),
    }
    tmp = _FILE.with_suffix(".tmp")
    with _lock:
        try:
            tmp.write_text(json.dumps(data))
            tmp.replace(_FILE)
        except Exception as e:
            tmp.unlink(missing_ok=True)
            print(f"[metadata] Failed to save: {e}")
            raise
