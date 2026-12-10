"""
Upload tracker — manages video files uploaded via the web UI.

Files are streamed to the downloads directory. Progress is tracked
in memory and persisted to uploads.json so the status page can poll it.
"""

import hashlib
import json
import re
import scanner
import threading
import uuid
from datetime import datetime
from pathlib import Path

from paths import data_root
import storage

_STORE         = data_root() / "data" / "uploads.json"


def downloads_dir() -> Path:
    d = storage.download_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d

_queue: list[dict] = []
_lock  = threading.Lock()


# ── persistence ───────────────────────────────────────────────────────────────

def _save() -> None:
    with _lock:
        snapshot = list(_queue)
    try:
        _STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STORE.with_suffix(".tmp")
        tmp.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        tmp.replace(_STORE)
    except Exception as e:
        print(f"[uploader] save failed: {e}")


def _load() -> None:
    global _queue
    if not _STORE.exists():
        return
    try:
        data = json.loads(_STORE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return
        for item in data:
            if item.get("status") in ("uploading", "queued"):
                item["status"] = "error"
                item["error"]  = "Interrupted (server restarted)"
        _queue = data
    except Exception as e:
        print(f"[uploader] load failed: {e}")


_load()


# ── helpers ───────────────────────────────────────────────────────────────────

def _safe_name(name: str) -> str:
    safe = re.sub(r'[^\w\s\-.]', '', name, flags=re.UNICODE)
    safe = re.sub(r'\s+', ' ', safe).strip()
    return safe or "upload"


def safe_dest(directory: Path, filename: str) -> Path:
    """Return a non-conflicting path inside directory."""
    dest = directory / filename
    if not dest.exists():
        return dest
    stem   = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while True:
        candidate = directory / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


# ── public API ────────────────────────────────────────────────────────────────

def prepare(filename: str, size: int, subfolder: str = "") -> dict:
    """Register an upload entry before the bytes arrive. Returns the item dict."""
    safe = _safe_name(filename)
    item: dict = {
        "id":           "up_" + str(uuid.uuid4())[:8],
        "source":       "upload",
        "type":         "video",
        "title":        safe,
        "filename":     safe,
        "subfolder":    subfolder,
        "status":       "queued",
        "progress":     0,
        "size_total":   size,
        "size_done":    0,
        "speed_bps":    0,
        "eta_seconds":  None,
        "error":        None,
        "video_id":     None,
        "added_at":     datetime.now().isoformat(),
        "completed_at": None,
    }
    with _lock:
        _queue.append(item)
    _save()
    return item


def start(upload_id: str) -> dict | None:
    with _lock:
        item = next((i for i in _queue if i["id"] == upload_id), None)
        if item:
            item["status"] = "uploading"
    return item


def update_progress(upload_id: str, done: int, total: int, speed: int = 0) -> None:
    with _lock:
        item = next((i for i in _queue if i["id"] == upload_id), None)
        if not item:
            return
        item["size_done"]  = done
        item["size_total"] = total
        item["speed_bps"]  = speed
        item["progress"]   = min(99, round(done / total * 100)) if total else 0


def finish(upload_id: str, file_path: str) -> None:
    import thumbnails  # deferred — avoids circular import at module init
    vid_id    = hashlib.md5(file_path.encode()).hexdigest()
    base_path = str(downloads_dir())
    scanner.add_video_file(file_path, base_path)
    out = thumbnails.THUMB_DIR / f"{vid_id}.jpg"
    if not out.exists():
        thumbnails.extract_bg(vid_id, file_path, out)
    with _lock:
        item = next((i for i in _queue if i["id"] == upload_id), None)
        if item:
            item.update(
                status       = "done",
                progress     = 100,
                speed_bps    = 0,
                eta_seconds  = None,
                video_id     = vid_id,
                filename     = Path(file_path).name,
                completed_at = datetime.now().isoformat(),
            )
    _save()


def fail(upload_id: str, error: str) -> None:
    with _lock:
        item = next((i for i in _queue if i["id"] == upload_id), None)
        if item:
            item.update(status="error", error=error, speed_bps=0)
    _save()


def get_all() -> list[dict]:
    with _lock:
        return list(_queue)


def remove(upload_id: str) -> bool:
    with _lock:
        for i, item in enumerate(_queue):
            if item["id"] == upload_id:
                _queue.pop(i)
                break
        else:
            return False
    _save()
    return True
