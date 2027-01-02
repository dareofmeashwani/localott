"""
YouTube downloader using yt-dlp Python API.

Supports:
  • Single videos  — queued as one parent item with one sub-item
  • Playlists      — queued as one parent item with N sub-items downloaded
                     sequentially; each sub-item gets its own progress

Progress is received via yt-dlp progress hooks in real time.

Cancellation:
  remove(item_id) sets a cancel flag; the running download's progress hook
  detects it and raises DownloadCancelled to abort cleanly.
"""

import json
import hashlib
import re
import scanner
import threading
import uuid
from datetime import datetime
from pathlib import Path

import yt_dlp
import yt_dlp.utils

from paths import bundled_bin, data_root
import storage

_STORE         = data_root() / "data" / "downloads_yt.json"


def _downloads_dir() -> Path:
    d = storage.download_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _resolve_dest(save_path: str) -> Path:
    """Resolve save_path (relative subfolder) under the downloads root."""
    base = _downloads_dir()
    if save_path:
        candidate = (base / save_path).resolve()
        if str(candidate).startswith(str(base.resolve())):
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
    return base

_queue: list[dict] = []
_lock  = threading.Lock()
_worker: threading.Thread | None = None

_cancel_lock  = threading.Lock()
_cancel_flags: dict[str, bool] = {}   # parent item_id -> True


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

def add(url: str, save_path: str = "") -> dict:
    item: dict = {
        "id":           "yt_" + str(uuid.uuid4())[:8],
        "source":       "youtube",
        "url":          url,
        "title":        url,
        "type":         "video",
        "save_path":    save_path,
        "status":       "queued",
        "progress":     0,
        "speed_bps":    0,
        "eta_seconds":  None,
        "items":        [],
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
    with _cancel_lock:
        _cancel_flags[item_id] = True
    with _lock:
        for i, item in enumerate(_queue):
            if item["id"] == item_id:
                item["cancelled"] = True
                _queue.pop(i)
                break
        else:
            return False
    _save()
    return True


def retry(item_id: str) -> bool:
    with _cancel_lock:
        _cancel_flags.pop(item_id, None)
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
    with _cancel_lock:
        _cancel_flags.pop(item_id, None)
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

    base_dir = _resolve_dest(item.get("save_path", ""))

    already_known = bool(item.get("type") and item.get("items"))

    try:
        if already_known:
            info = None
        else:
            item["status"] = "fetching"
            info = _fetch_info(item["url"])
            if item.get("cancelled"):
                return
            if not info:
                raise RuntimeError("Could not retrieve video info from YouTube")

        is_playlist = (item["type"] == "playlist") if already_known else (info.get("_type") == "playlist")

        if is_playlist:
            if not already_known:
                item["type"]  = "playlist"
                item["title"] = info.get("title") or "YouTube Playlist"

            playlist_dir = base_dir / _safe_name(item["title"])
            playlist_dir.mkdir(parents=True, exist_ok=True)

            if not item.get("items"):
                entries = [e for e in (info.get("entries") or []) if e]
                item["total_count"] = len(entries)
                item["items"] = [_make_sub(e, i + 1) for i, e in enumerate(entries)]

            item["status"] = "downloading"

            for sub in item["items"]:
                if item.get("cancelled"):
                    if sub["status"] == "queued":
                        sub["status"] = "cancelled"
                    continue
                if sub["status"] == "done":
                    continue
                _download_one(item, sub, sub["url"], playlist_dir)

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
                _download_one(item, sub, item["url"], base_dir)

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


def _make_sub(entry: dict, seq: int) -> dict:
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
        "seq":         seq,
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

def _cookie_opts() -> dict:
    """Return yt-dlp option dict for cookies, or empty dict."""
    try:
        import storage as _storage
        ck = _storage.get_yt_cookies()
        if ck.get("file"):
            return {"cookiefile": ck["file"]}
        if ck.get("browser"):
            return {"cookiesfrombrowser": (ck["browser"],)}
    except Exception:
        pass
    return {}


def _fetch_info(url: str) -> dict | None:
    """Return video/playlist metadata without downloading anything."""
    ydl_opts = {
        "flat_playlist":      True,
        "quiet":              True,
        "no_warnings":        True,
        "nocheckcertificate": True,
        **_cookie_opts(),
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(url, download=False)
    except Exception:
        return None


# ── single-video download ─────────────────────────────────────────────────────

def _download_one(parent: dict, sub: dict, url: str, dest_dir: Path | None = None):
    parent_id = parent["id"]

    if dest_dir is None:
        dest_dir = _downloads_dir()

    if parent.get("cancelled"):
        sub["status"] = "cancelled"
        return

    sub["status"] = "downloading"

    def progress_hook(d: dict):
        if _cancel_flags.get(parent_id):
            raise yt_dlp.utils.DownloadCancelled("cancelled by user")

        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done  = d.get("downloaded_bytes") or 0
            speed = d.get("speed") or 0
            eta   = d.get("eta")
            pct   = (done / total * 100) if total else 0

            sub["size_total"]  = int(total)
            sub["size_done"]   = int(done)
            sub["speed_bps"]   = int(speed)
            sub["eta_seconds"] = int(eta) if eta is not None else None
            sub["progress"]    = min(99, round(pct))
            _sync_parent(parent)

        elif status == "finished":
            fname = d.get("filename") or d.get("info_dict", {}).get("filepath")
            if fname:
                sub["filename"] = Path(fname).name

    ydl_opts: dict = {
        # Prefer up to 1440p (2560×1440).  Ordering:
        #   1. Best ≤1440p MP4 video + M4A audio  — cleanest merge, wide compat
        #   2. Best ≤1440p any-codec + best audio  — codec-agnostic fallback
        #   3. Best ≤1440p single-file MP4          — pre-merged stream
        #   4. Best ≤1440p single-file any          — broadest single-file match
        #   5. `best` without height cap            — final safety net for rare
        #      videos that only offer resolutions above 1440p
        "format": (
            "bestvideo[height<=1440][ext=mp4]+bestaudio[ext=m4a]/"
            "bestvideo[height<=1440]+bestaudio/"
            "best[height<=1440][ext=mp4]/"
            "best[height<=1440]/"
            "best"
        ),
        "merge_output_format": "mp4",
        "outtmpl":             str(dest_dir / (_seq_prefix(sub, parent.get("total_count", 1)) + "%(title)s.%(ext)s")),
        "noplaylist":          True,
        "nocheckcertificate":  True,
        "retries":             3,
        "fragment_retries":    3,
        "extractor_retries":   3,
        "quiet":               True,
        "no_warnings":         False,
        "progress_hooks":      [progress_hook],
        **_cookie_opts(),
    }

    _ffmpeg = bundled_bin("ffmpeg")
    if _ffmpeg:
        # Needed for merge_output_format (muxing video+audio) in a frozen build
        # where ffmpeg is bundled rather than on PATH.
        ydl_opts["ffmpeg_location"] = _ffmpeg

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)

        if parent.get("cancelled"):
            sub["status"] = "cancelled"
            return

        # Resolve the final filename from the info dict (most reliable after merge)
        if info:
            reqs = info.get("requested_downloads") or []
            if reqs:
                final = reqs[0].get("filepath") or reqs[0].get("filename")
                if final:
                    sub["filename"] = Path(final).name

        full   = str(dest_dir / sub["filename"]) if sub.get("filename") else None
        vid_id = None
        if full:
            vid_id = hashlib.md5(full.encode()).hexdigest()
            scanner.add_video_file(full, str(dest_dir))
            import thumbnails  # deferred — avoids circular import at module init
            out = thumbnails.THUMB_DIR / f"{vid_id}.jpg"
            if not out.exists():
                thumbnails.extract_bg(vid_id, full, out)

        sub.update(status="done", progress=100, speed_bps=0, eta_seconds=None, video_id=vid_id)
        parent["done_count"] = parent.get("done_count", 0) + 1

    except yt_dlp.utils.DownloadCancelled:
        sub["status"] = "cancelled"
        return

    except yt_dlp.utils.DownloadError as e:
        err_msg = re.sub(r'^ERROR:\s*(\[[\w:]+\]\s*)?([\w_\-]{4,30}:\s*)?', '', str(e)).strip()
        sub.update(status="error", error=err_msg or str(e))
        parent["failed_count"] = parent.get("failed_count", 0) + 1

    except Exception as e:
        sub.update(status="error", error=str(e))
        parent["failed_count"] = parent.get("failed_count", 0) + 1

    _sync_parent(parent)
    _save()


# ── helpers ───────────────────────────────────────────────────────────────────

def _seq_prefix(sub: dict, total: int = 1) -> str:
    seq = sub.get("seq")
    if seq is None:
        return ""
    width = max(len(str(total)), 1)
    return f"{seq:0{width}d}_"


def renumber_playlist(item_id: str) -> dict:
    """Rename already-downloaded playlist files to prepend sequence numbers.

    Returns {"renamed": N, "skipped": N, "errors": [...]}
    """
    with _lock:
        item = next((i for i in _queue if i["id"] == item_id), None)

    if not item:
        return {"error": "not found"}
    if item.get("type") != "playlist":
        return {"error": "not a playlist"}

    playlist_dir = _downloads_dir() / _safe_name(item["title"])
    renamed, skipped, errors = 0, 0, []
    total = len(item.get("items", []))

    for idx, sub in enumerate(item.get("items", []), start=1):
        if sub.get("status") != "done" or not sub.get("filename"):
            skipped += 1
            continue

        seq = sub.get("seq") or idx
        prefix = _seq_prefix({"seq": seq}, total)
        old_name = sub["filename"]

        if old_name.startswith(prefix):
            skipped += 1
            continue

        # Strip any existing sequence indicator (NN_ or "N Title" style) then re-prefix
        bare_name = re.sub(r'^\d+[\s_]+', '', old_name)
        new_name  = prefix + bare_name

        old_path = playlist_dir / old_name
        new_path = playlist_dir / new_name

        if not old_path.exists():
            errors.append(f"{old_name}: file not found")
            skipped += 1
            continue

        if new_path.exists():
            errors.append(f"{old_name}: target {new_name} already exists")
            skipped += 1
            continue

        try:
            old_path.rename(new_path)
            scanner.remove_video_by_path(str(old_path))
            scanner.add_video_file(str(new_path), str(playlist_dir))

            new_vid_id = hashlib.md5(str(new_path).encode()).hexdigest()
            with _lock:
                sub["filename"] = new_name
                sub["video_id"] = new_vid_id
                sub["seq"] = seq
            renamed += 1
        except Exception as e:
            errors.append(f"{old_name}: {e}")

    if renamed:
        _save()

    return {"renamed": renamed, "skipped": skipped, "errors": errors}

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


def _safe_name(title: str) -> str:
    safe = re.sub(r'[^\w\s\-]', '', title, flags=re.UNICODE)
    safe = re.sub(r'\s+', ' ', safe).strip().replace(' ', '_')
    return safe[:80] or "playlist"
