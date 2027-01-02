"""
High-performance sequential download queue.

Each download:
  1. HEAD request → Content-Length + Accept-Ranges check
  2. File ≥ MIN_PARALLEL_BYTES and server supports ranges:
       split into N byte-range chunks, download in parallel,
       reassemble temp parts → final file
  3. Otherwise: single-stream with large read buffer

Progress: live speed (bytes/s), ETA, and percent.
Queue is processed one download at a time.
Retries each chunk up to MAX_RETRIES times with exponential back-off.
"""

import concurrent.futures
import hashlib
import json
import scanner
import shutil
import ssl
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from paths import data_root
import storage

_STORE         = data_root() / "data" / "downloads_direct.json"

_queue: list[dict] = []
_lock  = threading.Lock()
_worker: threading.Thread | None = None


class _Cancelled(Exception):
    pass

_PARALLEL_CHUNKS     = 4
_MIN_PARALLEL_BYTES  = 10 * 1024 * 1024   # 10 MB
_READ_BUF            = 512 * 1024          # 512 KB

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE
_SPEED_WINDOW        = 40                  # samples for sliding-window speed
_MAX_RETRIES         = 3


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
        print(f"[downloader] save failed: {e}")


def _load() -> None:
    global _queue
    if not _STORE.exists():
        return
    try:
        data = json.loads(_STORE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return
        for item in data:
            if item.get("status") in ("downloading", "queued"):
                item["status"]    = "error"
                item["error"]     = "Interrupted (server restarted)"
                item["cancelled"] = False
        _queue = data
    except Exception as e:
        print(f"[downloader] load failed: {e}")


_load()


# ── public API ────────────────────────────────────────────────────────────────

def downloads_dir() -> Path:
    d = storage.download_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _resolve_dest(save_path: str) -> Path:
    """Resolve save_path (relative subfolder) under the downloads root.
    Falls back to the root if save_path is empty or escapes the root."""
    base = downloads_dir()
    if save_path:
        candidate = (base / save_path).resolve()
        if str(candidate).startswith(str(base.resolve())):
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
    return base


def add(url: str, save_path: str = "") -> dict:
    raw_name = url.split("?")[0].rstrip("/").split("/")[-1] or "video"
    item: dict = {
        "id":           str(uuid.uuid4())[:8],
        "source":       "direct",
        "url":          url,
        "filename":     raw_name,
        "save_path":    save_path,
        "status":       "queued",
        "progress":     0,
        "size_total":   0,
        "size_done":    0,
        "speed_bps":    0,
        "eta_seconds":  None,
        "parallel":     False,
        "error":        None,
        "added_at":     datetime.now().isoformat(),
        "completed_at": None,
        "cancelled":    False,
    }
    with _lock:
        _queue.append(item)
    _save()
    _ensure_worker()
    return item


def get_all() -> list[dict]:
    with _lock:
        return list(_queue)


def remove(item_id: str) -> bool:
    """Remove a download entry.  Partial files are never deleted.
    If the download is in progress, signals cancellation so the thread stops."""
    with _lock:
        for i, item in enumerate(_queue):
            if item["id"] == item_id:
                item["cancelled"] = True   # signal thread to stop (no-op if not downloading)
                _queue.pop(i)
                break
        else:
            return False
    _save()
    return True


def retry(item_id: str) -> bool:
    """Reset a failed/errored item back to queued and re-run it."""
    with _lock:
        for item in _queue:
            if item["id"] == item_id and item.get("status") == "error":
                item.update(
                    status="queued",
                    error=None,
                    cancelled=False,
                    progress=0,
                    size_done=0,
                    speed_bps=0,
                    eta_seconds=None,
                    completed_at=None,
                )
                break
        else:
            return False
    _save()
    _ensure_worker()
    return True


# ── worker ────────────────────────────────────────────────────────────────────

def _ensure_worker():
    global _worker
    with _lock:
        if _worker and _worker.is_alive():
            return
        _worker = threading.Thread(target=_run, daemon=True)
        _worker.start()


def _run():
    while True:
        item = _next_queued()
        if not item:
            return
        _download(item)


def _next_queued() -> dict | None:
    with _lock:
        for item in _queue:
            if item["status"] == "queued":
                return item
    return None


# ── download orchestrator ─────────────────────────────────────────────────────

def _download(item: dict):
    item["status"] = "downloading"
    dest_dir = _resolve_dest(item.get("save_path", ""))

    safe_name = "".join(c for c in item["filename"] if c.isalnum() or c in "._- ").strip() or "video"
    dest = dest_dir / safe_name
    ctr = 1
    while dest.exists():
        stem, ext = Path(safe_name).stem, Path(safe_name).suffix
        dest = dest_dir / f"{stem}_{ctr}{ext}"
        ctr += 1
    item["filename"] = dest.name

    try:
        content_length, range_ok = _head(item["url"])
        item["size_total"] = content_length

        if range_ok and content_length >= _MIN_PARALLEL_BYTES:
            item["parallel"] = True
            _parallel_download(item, dest, content_length)
        else:
            _stream_download(item, dest, content_length)

        item.update(status="done", progress=100, speed_bps=0,
                    eta_seconds=None, completed_at=datetime.now().isoformat(),
                    video_id=hashlib.md5(str(dest).encode()).hexdigest())
        scanner.add_video_file(str(dest), str(dest_dir))
        _save()

    except _Cancelled:
        # Item already removed from _queue by remove(); no save needed.
        for pf in dest.parent.glob(f"{dest.name}.part*"):
            pf.unlink(missing_ok=True)
    except Exception as e:
        item.update(status="error", error=str(e))
        dest.unlink(missing_ok=True)
        for pf in dest.parent.glob(f"{dest.name}.part*"):
            pf.unlink(missing_ok=True)
        _save()


# ── HEAD probe ────────────────────────────────────────────────────────────────

def _head(url: str) -> tuple[int, bool]:
    try:
        req = Request(url, method="HEAD",
                      headers={"User-Agent": "LocalOtt/2.0"})
        with urlopen(req, timeout=15, context=_SSL_CTX) as r:
            length = int(r.headers.get("Content-Length") or 0)
            ranges = r.headers.get("Accept-Ranges", "none").lower() == "bytes"
            return length, ranges
    except Exception:
        return 0, False


# ── single-stream download ────────────────────────────────────────────────────

def _stream_download(item: dict, dest: Path, content_length: int):
    win: deque = deque(maxlen=_SPEED_WINDOW)
    done = 0

    def _attempt():
        nonlocal done
        req = _make_req(item["url"])
        with urlopen(req, timeout=60, context=_SSL_CTX) as resp:
            total = content_length or int(resp.headers.get("Content-Length") or 0)
            item["size_total"] = total
            with open(dest, "wb") as f:
                while True:
                    buf = resp.read(_READ_BUF)
                    if not buf:
                        break
                    if item.get("cancelled"):
                        raise _Cancelled()
                    f.write(buf)
                    done += len(buf)
                    _tick(item, done, total, win)

    _retry(_attempt)


# ── parallel chunk download ───────────────────────────────────────────────────

def _parallel_download(item: dict, dest: Path, content_length: int):
    chunk = content_length // _PARALLEL_CHUNKS
    ranges = [
        (i * chunk, (i + 1) * chunk - 1 if i < _PARALLEL_CHUNKS - 1 else content_length - 1)
        for i in range(_PARALLEL_CHUNKS)
    ]
    parts      = [dest.parent / f"{dest.name}.part{i}" for i in range(_PARALLEL_CHUNKS)]
    done_bytes = [0] * _PARALLEL_CHUNKS
    win: deque = deque(maxlen=_SPEED_WINDOW)
    lock       = threading.Lock()

    def _dl_chunk(idx: int):
        start, end = ranges[idx]
        part = parts[idx]

        def _attempt():
            req = _make_req(item["url"], {"Range": f"bytes={start}-{end}"})
            with urlopen(req, timeout=60, context=_SSL_CTX) as resp:
                with open(part, "wb") as f:
                    while True:
                        buf = resp.read(_READ_BUF)
                        if not buf:
                            break
                        if item.get("cancelled"):
                            raise _Cancelled()
                        f.write(buf)
                        with lock:
                            done_bytes[idx] += len(buf)
                            _tick(item, sum(done_bytes), content_length, win)

        _retry(_attempt)

    with concurrent.futures.ThreadPoolExecutor(max_workers=_PARALLEL_CHUNKS) as pool:
        futs = [pool.submit(_dl_chunk, i) for i in range(_PARALLEL_CHUNKS)]
        for f in concurrent.futures.as_completed(futs):
            f.result()  # re-raises chunk errors

    # Reassemble parts in order
    with open(dest, "wb") as out:
        for part in parts:
            with open(part, "rb") as pf:
                shutil.copyfileobj(pf, out, length=_READ_BUF * 4)
            part.unlink(missing_ok=True)


# ── helpers ───────────────────────────────────────────────────────────────────

def _make_req(url: str, extra: dict | None = None) -> Request:
    headers = {"User-Agent": "LocalOtt/2.0"}
    if extra:
        headers.update(extra)
    return Request(url, headers=headers)


def _tick(item: dict, done: int, total: int, win: deque):
    now = time.monotonic()
    win.append((now, done))

    speed = 0.0
    eta   = None
    if len(win) >= 2:
        t0, b0 = win[0]
        t1, b1 = win[-1]
        dt = t1 - t0
        if dt > 0.1:
            speed = max(0.0, (b1 - b0) / dt)
            if speed > 0 and total > done:
                eta = round((total - done) / speed)

    item["size_done"]   = done
    item["speed_bps"]   = round(speed)
    item["eta_seconds"] = eta
    item["progress"]    = min(99, round(done / total * 100)) if total else 0


def _retry(fn, max_tries: int = _MAX_RETRIES):
    last: Exception | None = None
    for attempt in range(max_tries):
        try:
            fn()
            return
        except (URLError, OSError) as e:
            last = e
            if attempt < max_tries - 1:
                time.sleep(2 ** attempt)   # 1 s, 2 s
    raise last or RuntimeError("Download failed after retries")
