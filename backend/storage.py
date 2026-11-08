import json
import threading
from pathlib import Path

_FILE = Path(__file__).parent / "data" / "settings.json"
_lock = threading.Lock()


def _ensure_dir() -> None:
    _FILE.parent.mkdir(parents=True, exist_ok=True)


def _read() -> dict:
    if _FILE.exists():
        try:
            return json.loads(_FILE.read_text())
        except Exception:
            pass
    return {}


def _write(data: dict) -> None:
    _ensure_dir()
    tmp = _FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(_FILE)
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
