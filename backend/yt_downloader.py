"""
YouTube downloader using yt-dlp subprocess.

Supports:
  • Single videos  — queued as one parent item with one sub-item
  • Playlists      — queued as one parent item with N sub-items downloaded
                     sequentially; each sub-item gets its own progress

Progress is read from yt-dlp stdout in real time and stored on the item so
the frontend poller picks it up immediately.

Cancellation:
  remove(item_id) flags the item as cancelled AND kills any running subprocess
  for that item.  Partial files on disk are NOT deleted.
"""

import json
import hashlib
import re
import scanner
import subprocess
import threading
import uuid
from datetime import datetime
from pathlib import Path

_DOWNLOADS_DIR = Path(__file__).parent / "downloads"
_STORE         = Path(__file__).parent / "data" / "downloads_yt.json"

_queue: list[dict] = []
_lock  = threading.Lock()
_worker: threading.Thread | None = None

# Track the subprocess that is currently running so we can kill it on cancel.
_proc_lock   = threading.Lock()
_active_proc: subprocess.Popen | None = None
_active_id:   str | None = None          # parent item id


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
        print(f"[yt_downloader] save failed: {e}")


def _load() -> None:
    global _queue
    if not _STORE.exists():
        return
    try:
        data = json.loads(_STORE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return
        for item in data:
            if item.get("status") in ("downloading", "fetching", "queued"):
                item["status"]    = "error"
                item["error"]     = "Interrupted (server restarted)"
                item["cancelled"] = False
            for sub in item.get("items", []):
                if sub.get("status") in ("downloading", "queued"):
                    sub["status"] = "error"
                    sub["error"]  = "Interrupted"
        _queue = data
    except Exception as e:
        print(f"[yt_downloader] load failed: {e}")


_load()


# ── public API ────────────────────────────────────────────────────────────────

def add(url: str) -> dict:
    item: dict = {
        "id":           "yt_" + str(uuid.uuid4())[:8],
        "source":       "youtube",
        "url":          url,
        "title":        url,            # resolved when download starts
        "type":         "video",        # "video" | "playlist"
        "status":       "queued",
        "progress":     0,
        "speed_bps":    0,
        "eta_seconds":  None,
        "items":        [],             # sub-items (always at least one)
        "total_count":  1,
        "done_count":   0,
        "failed_count": 0,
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
    global _active_proc, _active_id
    with _lock:
        for i, item in enumerate(_queue):
            if item["id"] == item_id:
                item["cancelled"] = True
                _queue.pop(i)
                with _proc_lock:
                    if _active_id == item_id and _active_proc is not None:
                        try:
                            _active_proc.kill()
                        except Exception:
                            pass
                break
        else:
            return False
    _save()
    return True


def retry(item_id: str) -> bool:
    """Reset a failed/errored item (and its failed sub-items) back to queued and re-run."""
    with _lock:
        for item in _queue:
            if item["id"] == item_id and item.get("status") == "error":
                item.update(
                    status="queued",
                    error=None,
                    cancelled=False,
                    progress=0,
                    speed_bps=0,
                    eta_seconds=None,
                    done_count=0,
                    failed_count=0,
                    completed_at=None,
                )
                for sub in item.get("items", []):
                    if sub.get("status") in ("error", "cancelled"):
                        sub.update(
                            status="queued",
                            error=None,
                            progress=0,
                            speed_bps=0,
                            eta_seconds=None,
                        )
                break
        else:
            return False
    _save()
    _ensure_worker()
    return True


def retry_sub(item_id: str, sub_id: str) -> bool:
    """Retry a single failed video within a playlist download."""
    with _lock:
        for item in _queue:
            if item["id"] != item_id:
                continue
            for sub in item.get("items", []):
                if sub["id"] == sub_id and sub.get("status") == "error":
                    sub.update(
                        status="queued",
                        error=None,
                        progress=0,
                        speed_bps=0,
                        eta_seconds=None,
                    )
                    item["failed_count"] = max(0, item.get("failed_count", 0) - 1)
                    if item.get("status") in ("done", "error"):
                        item.update(
                            status="queued",
                            error=None,
                            completed_at=None,
                        )
                    break
            else:
                return False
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
    if item.get("cancelled"):
        return

    ytdlp_bin = _find_ytdlp()
    if ytdlp_bin is None:
        item.update(
            status="error",
            error="yt-dlp not found. Run: pip install yt-dlp",
        )
        _save()
        return

    _DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

    # Retry path: type + items already known — skip expensive info fetch
    already_known = bool(item.get("type") and item.get("items"))

    try:
        if already_known:
            info = None
        else:
            item["status"] = "fetching"
            info = _fetch_info(ytdlp_bin, item["url"])
            if item.get("cancelled"):
                return
            if not info:
                raise RuntimeError("Could not retrieve video info from YouTube")

        is_playlist = (item["type"] == "playlist") if already_known else (info.get("_type") == "playlist")

        if is_playlist:
            if not already_known:
                item["type"]  = "playlist"
                item["title"] = info.get("title") or "YouTube Playlist"

            playlist_dir = _DOWNLOADS_DIR / _safe_name(item["title"])
            playlist_dir.mkdir(parents=True, exist_ok=True)

            if not item.get("items"):
                entries = [e for e in (info.get("entries") or []) if e]
                item["total_count"] = len(entries)
                sub_items = [_make_sub(e) for e in entries]
                item["items"] = sub_items
            else:
                sub_items = item["items"]

            item["status"] = "downloading"

            for sub in sub_items:
                if item.get("cancelled"):
                    if sub["status"] == "queued":
                        sub["status"] = "cancelled"
                    continue
                if sub["status"] == "done":
                    continue  # skip already-completed videos (retry path)
                _download_one(ytdlp_bin, item, sub, sub["url"], playlist_dir)

        else:
            if not already_known:
                item["type"]  = "video"
                item["title"] = info.get("title") or "YouTube Video"
                item["total_count"] = 1

            item["status"] = "downloading"

            if not item.get("items"):
                sub = {
                    "id":          item["id"] + "_v",
                    "title":       item["title"],
                    "url":         item["url"],
                    "status":      "queued",
                    "progress":    0,
                    "filename":    None,
                    "size_total":  0,
                    "size_done":   0,
                    "speed_bps":   0,
                    "eta_seconds": None,
                    "error":       None,
                }
                item["items"] = [sub]

            sub = item["items"][0]
            if sub["status"] != "done":
                _download_one(ytdlp_bin, item, sub, item["url"], _DOWNLOADS_DIR)

        if item.get("cancelled"):
            return

        done   = sum(1 for s in item["items"] if s["status"] == "done")
        failed = sum(1 for s in item["items"] if s["status"] == "error")
        item["done_count"]   = done
        item["failed_count"] = failed

        if failed == 0:
            item.update(
                status="done", progress=100, speed_bps=0, eta_seconds=None,
                completed_at=datetime.now().isoformat(),
            )
        elif done == 0:
            item.update(status="error", error=f"All {failed} download(s) failed")
        else:
            item.update(
                status="done", progress=100, speed_bps=0, eta_seconds=None,
                error=f"{failed} of {done + failed} video(s) failed",
                completed_at=datetime.now().isoformat(),
            )
        _save()

    except Exception as e:
        item.update(status="error", error=str(e))
        _save()


def _make_sub(entry: dict) -> dict:
    vid_id = entry.get("id") or ""
    url = (
        entry.get("url")
        or entry.get("webpage_url")
        or (f"https://www.youtube.com/watch?v={vid_id}" if vid_id else "")
    )
    return {
        "id":          "yt_" + str(uuid.uuid4())[:8],
        "title":       entry.get("title") or vid_id or "Untitled",
        "url":         url,
        "status":      "queued",
        "progress":    0,
        "filename":    None,
        "size_total":  0,
        "size_done":   0,
        "speed_bps":   0,
        "eta_seconds": None,
        "error":       None,
    }


# ── info fetch ────────────────────────────────────────────────────────────────

def _cookie_args() -> list[str]:
    """Return yt-dlp cookie flags based on saved settings, or empty list."""
    try:
        import storage as _storage
        ck = _storage.get_yt_cookies()
        if ck.get("file"):
            return ["--cookies", ck["file"]]
        if ck.get("browser"):
            return ["--cookies-from-browser", ck["browser"]]
    except Exception:
        pass
    return []


def _fetch_info(ytdlp: str, url: str) -> dict | None:
    """Return video/playlist metadata dict.  Never downloads anything."""
    try:
        r = subprocess.run(
            [ytdlp, "--flat-playlist", "--dump-single-json", "--no-warnings",
             "--no-check-certificate"] + _cookie_args() + [url],
            capture_output=True, text=True, timeout=45,
        )
        if r.returncode != 0 or not r.stdout.strip():
            return None
        return json.loads(r.stdout)
    except Exception:
        return None


# ── single-video download ─────────────────────────────────────────────────────

def _download_one(ytdlp: str, parent: dict, sub: dict, url: str,
                  dest_dir: Path = _DOWNLOADS_DIR):
    global _active_proc, _active_id

    if parent.get("cancelled"):
        sub["status"] = "cancelled"
        return

    sub["status"] = "downloading"

    cmd = [
        ytdlp,
        "--no-playlist",
        "--no-check-certificate",
        # Broader format chain: mp4+m4a preferred, any merge accepted, plain best fallback
        "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
        "--merge-output-format", "mp4",
        "-o", str(dest_dir / "%(title)s.%(ext)s"),
        "--newline",
        # NOTE: --no-warnings removed so ERROR lines reach us for diagnostics
        "--no-color",
        "--retries", "3",
        "--fragment-retries", "3",
        "--extractor-retries", "3",
    ] + _cookie_args() + [url]

    try:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
        with _proc_lock:
            _active_proc = proc
            _active_id   = parent["id"]

        error_lines: list[str] = []

        for line in proc.stdout:
            if parent.get("cancelled"):
                proc.kill()
                sub["status"] = "cancelled"
                _clear_active()
                return
            stripped = line.strip()
            _parse_line(stripped, sub)
            _sync_parent(parent)
            if stripped.startswith("ERROR:"):
                error_lines.append(stripped)
                print(f"[yt-dlp] {stripped}", flush=True)

        proc.wait()
        _clear_active()

        if parent.get("cancelled"):
            sub["status"] = "cancelled"
            return

        if proc.returncode == 0:
            vid_id = None
            if sub.get("filename"):
                full = str(dest_dir / sub["filename"])
                vid_id = hashlib.md5(full.encode()).hexdigest()
                scanner.add_video_file(full, str(dest_dir))
            sub.update(status="done", progress=100, speed_bps=0, eta_seconds=None,
                       video_id=vid_id)
            parent["done_count"] = parent.get("done_count", 0) + 1
        else:
            err_msg = f"yt-dlp exited with code {proc.returncode}"
            if error_lines:
                # Use the first ERROR: line; strip verbose "[extractor] id: " prefix
                raw = error_lines[0]
                clean = re.sub(r'^ERROR:\s*(\[[\w:]+\]\s*)?([\w_\-]{4,30}:\s*)?', '', raw).strip()
                err_msg = clean or raw
            print(f"[yt-dlp] FAILED {url!r}: {err_msg}", flush=True)
            sub.update(status="error", error=err_msg)
            parent["failed_count"] = parent.get("failed_count", 0) + 1

        _sync_parent(parent)
        _save()

    except Exception as e:
        _clear_active()
        sub.update(status="error", error=str(e))
        parent["failed_count"] = parent.get("failed_count", 0) + 1
        _sync_parent(parent)
        _save()


def _clear_active():
    global _active_proc, _active_id
    with _proc_lock:
        _active_proc = None
        _active_id   = None


# ── progress line parsing ─────────────────────────────────────────────────────

# [download]  45.2% of   1.23GiB at   5.50MiB/s ETA 02:15
_RE_PROGRESS = re.compile(
    r'\[download\]\s+([\d.]+)%\s+of\s+~?\s*([\d.]+)\s*(\w+)\s+at\s+([\d.]+)\s*([\w/]+)\s+ETA\s+(\d+):(\d+)',
    re.IGNORECASE,
)
# [download] Destination: /path/to/file.mp4
_RE_DEST  = re.compile(r'\[download\] Destination:\s+(.+)', re.IGNORECASE)
# [Merger] Merging formats into "file.mp4"
_RE_MERGE = re.compile(
    r'\[(?:Merger|ffmpeg)\] (?:Merging formats into|Destination:)\s+"?(.+?)"?\s*$',
    re.IGNORECASE,
)


def _parse_line(line: str, sub: dict):
    if not line:
        return

    m = _RE_PROGRESS.match(line)
    if m:
        pct   = float(m.group(1))
        total = _to_bytes(float(m.group(2)), m.group(3))
        speed = _to_bytes(float(m.group(4)), m.group(5))
        eta   = int(m.group(6)) * 60 + int(m.group(7))

        sub["size_total"]  = total
        sub["size_done"]   = round(total * pct / 100) if total else 0
        sub["speed_bps"]   = speed
        sub["eta_seconds"] = eta
        sub["progress"]    = min(99, round(pct))
        return

    m2 = _RE_DEST.match(line)
    if m2:
        sub["filename"] = Path(m2.group(1).strip()).name
        return

    m3 = _RE_MERGE.match(line)
    if m3:
        sub["filename"] = Path(m3.group(1).strip()).name


def _to_bytes(val: float, unit: str) -> int:
    u = unit.upper()
    if "GIB" in u or "GB" in u:
        return int(val * 1024 ** 3)
    if "MIB" in u or "MB" in u:
        return int(val * 1024 ** 2)
    if "KIB" in u or "KB" in u:
        return int(val * 1024)
    return int(val)


def _sync_parent(parent: dict):
    items = parent.get("items") or []
    total = len(items)
    if not total:
        return

    done   = sum(1 for s in items if s["status"] == "done")
    active = [s for s in items if s["status"] == "downloading"]

    parent["done_count"]   = done
    parent["failed_count"] = sum(1 for s in items if s["status"] == "error")

    if active:
        cur = active[0]
        parent["speed_bps"]   = cur.get("speed_bps", 0)
        parent["eta_seconds"] = cur.get("eta_seconds")
        frac = done + cur.get("progress", 0) / 100
        parent["progress"]    = round(frac / total * 100)
    else:
        parent["speed_bps"]   = 0
        parent["eta_seconds"] = None
        parent["progress"]    = round(done / total * 100)


# ── yt-dlp binary discovery ───────────────────────────────────────────────────

def _safe_name(title: str) -> str:
    """Return a filesystem-safe directory name derived from a playlist title."""
    import re as _re
    safe = _re.sub(r'[^\w\s\-]', '', title, flags=_re.UNICODE)
    safe = _re.sub(r'\s+', ' ', safe).strip()
    safe = safe.replace(' ', '_')
    return safe[:80] or "playlist"


def _find_ytdlp() -> str | None:
    """Return path to yt-dlp binary, preferring the venv's copy."""
    import shutil
    from pathlib import Path as _P

    # 1. Venv-local binary (most reliable)
    venv_bin = _P(__file__).parent / ".venv" / "bin" / "yt-dlp"
    if venv_bin.exists():
        return str(venv_bin)

    # 2. Anywhere on PATH
    found = shutil.which("yt-dlp")
    if found:
        return found

    # 3. Same Python as the server
    import sys
    sitebin = _P(sys.executable).parent / "yt-dlp"
    if sitebin.exists():
        return str(sitebin)

    return None
