import json
import threading
from pathlib import Path

from paths import data_root

_FILE = data_root() / "data" / "settings.json"
_lock = threading.Lock()
_cache: dict | None = None


def default_download_dir() -> Path:
    """System-defined fallback used when the user hasn't configured a path."""
    return data_root() / "downloads"


def _ensure_dir() -> None:
    _FILE.parent.mkdir(parents=True, exist_ok=True)


def _read() -> dict:
    global _cache
    if _cache is not None:
        return dict(_cache)
    if _FILE.exists():
        try:
            _cache = json.loads(_FILE.read_text())
            return dict(_cache)
        except Exception:
            pass
    _cache = {}
    return {}


def _write(data: dict) -> None:
    global _cache
    _ensure_dir()
    tmp = _FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(_FILE)
        _cache = data
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to save settings: {e}") from e


def get_paths() -> list[str]:
    with _lock:
        return _read().get("video_paths", [])


def set_paths(paths: list[str]) -> None:
    with _lock:
        data = _read()
        data["video_paths"] = paths
        _write(data)


def get_yt_cookies() -> dict:
    with _lock:
        return _read().get("yt_cookies", {"browser": "", "file": ""})


def set_yt_cookies(browser: str, file: str) -> None:
    with _lock:
        data = _read()
        data["yt_cookies"] = {"browser": browser, "file": file}
        _write(data)


def get_download_dir() -> str:
    """Raw user-configured download path, or '' when none is set."""
    with _lock:
        return _read().get("download_dir", "")


def set_download_dir(path: str) -> None:
    with _lock:
        data = _read()
        data["download_dir"] = path
        _write(data)


def download_dir() -> Path:
    """Effective base directory for all downloads & uploads.

    Returns the user-configured path when set, otherwise the system default.
    """
    configured = get_download_dir()
    return Path(configured).expanduser() if configured else default_download_dir()
