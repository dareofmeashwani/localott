import hashlib
import subprocess
import threading
from pathlib import Path

from paths import bundled_bin

VIDEO_EXTENSIONS = {
    # Mainstream containers
    ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
    # MPEG family
    ".mpg", ".mpeg", ".mpe", ".mpv", ".mp2v", ".m1v", ".m2v",
    # Transport streams
    ".ts", ".m2ts", ".mts", ".tp", ".trp",
    # Mobile / cameras
    ".3gp", ".3g2", ".mod", ".tod",
    # Apple / QuickTime
    ".qt",
    # Microsoft
    ".asf", ".wtv",
    # Flash / Adobe
    ".f4v", ".f4p",
    # DVD / optical
    ".vob", ".vro",
    # Open / Ogg
    ".ogv", ".ogm", ".ogg",
    # Matroska variants
    ".mk3d",
    # Professional broadcast
    ".mxf", ".dv", ".gxf",
    # RealMedia
    ".rm", ".rmvb",
    # DivX / Xvid
    ".divx", ".xvid",
    # Raw video streams
    ".h264", ".h265", ".hevc", ".264", ".265", ".avc", ".vc1",
    # Raw YUV
    ".yuv", ".y4m",
    # Motion JPEG
    ".mjpg", ".mjpeg",
    # Animated image (large)
    ".gif",
    # Games / Bink
    ".bik", ".bk2", ".smk",
    # Classic animation
    ".fli", ".flc",
    # Other decoders ffmpeg ships
    ".amv", ".nsv", ".nut", ".ivf", ".drc", ".cavs",
    ".nuv", ".svi", ".vid",
}

# Files smaller than this are almost certainly source code / config, not video.
# Real video files (even a 3-second phone clip) are well above this threshold.
_MIN_VIDEO_BYTES = 500 * 1024  # 500 KB


def _is_mpeg_ts(fp: Path) -> bool:
    """True only for real MPEG Transport Stream .ts files.

    MPEG-TS packets are exactly 188 bytes and each begins with sync byte 0x47.
    TypeScript source files are ASCII text and never match this pattern.
    """
    try:
        with open(fp, "rb") as f:
            chunk = f.read(377)  # covers positions 0, 188, 376
        return (len(chunk) > 376
                and chunk[0] == 0x47
                and chunk[188] == 0x47
                and chunk[376] == 0x47)
    except OSError:
        return False

MIME_TYPES = {
    # MP4 family
    ".mp4":  "video/mp4",
    ".m4v":  "video/mp4",
    ".f4v":  "video/mp4",
    ".f4p":  "video/mp4",
    # WebM
    ".webm": "video/webm",
    # Matroska
    ".mkv":  "video/x-matroska",
    ".mk3d": "video/x-matroska",
    # AVI / DivX
    ".avi":  "video/x-msvideo",
    ".divx": "video/x-msvideo",
    ".xvid": "video/x-msvideo",
    # QuickTime
    ".mov":  "video/quicktime",
    ".qt":   "video/quicktime",
    # Windows Media
    ".wmv":  "video/x-ms-wmv",
    ".asf":  "video/x-ms-asf",
    ".wtv":  "video/x-ms-wmv",
    # Flash
    ".flv":  "video/x-flv",
    # MPEG-TS
    ".ts":   "video/mp2t",
    ".m2ts": "video/mp2t",
    ".mts":  "video/mp2t",
    ".tp":   "video/mp2t",
    ".trp":  "video/mp2t",
    # MPEG
    ".mpg":  "video/mpeg",
    ".mpeg": "video/mpeg",
    ".mpe":  "video/mpeg",
    ".mpv":  "video/mpeg",
    ".mp2v": "video/mpeg",
    ".m1v":  "video/mpeg",
    ".m2v":  "video/mpeg",
    ".vob":  "video/mpeg",
    ".vro":  "video/mpeg",
    ".mod":  "video/mpeg",
    ".tod":  "video/mpeg",
    # Mobile
    ".3gp":  "video/3gpp",
    ".3g2":  "video/3gpp2",
    # Open / Ogg
    ".ogv":  "video/ogg",
    ".ogm":  "video/ogg",
    ".ogg":  "video/ogg",
    # Professional
    ".mxf":  "application/mxf",
    ".gxf":  "video/x-gxf",
    ".dv":   "video/x-dv",
    # RealMedia
    ".rm":   "application/vnd.rn-realmedia",
    ".rmvb": "application/vnd.rn-realmedia-vbr",
    # Raw / codec streams
    ".h264": "video/mp4",
    ".h265": "video/mp4",
    ".hevc": "video/mp4",
    ".264":  "video/mp4",
    ".265":  "video/mp4",
    ".avc":  "video/mp4",
    ".vc1":  "video/mp4",
    # Motion JPEG
    ".mjpg":  "video/x-motion-jpeg",
    ".mjpeg": "video/x-motion-jpeg",
    # Animated
    ".gif":  "image/gif",
    # Raw YUV
    ".yuv":  "video/mp4",
    ".y4m":  "video/mp4",
    # Games / Bink / animation
    ".bik":  "video/mp4",
    ".bk2":  "video/mp4",
    ".smk":  "video/mp4",
    ".fli":  "video/x-fli",
    ".flc":  "video/x-fli",
    # Other
    ".amv":  "video/mp4",
    ".nsv":  "video/mp4",
    ".nut":  "video/mp4",
    ".ivf":  "video/mp4",
    ".drc":  "video/mp4",
    ".cavs": "video/mp4",
    ".nuv":  "video/mp4",
    ".svi":  "video/mp4",
    ".vid":  "video/mp4",
}

_db: dict[str, dict] = {}
_lock = threading.RLock()   # reentrant: scan() calls _scan_one_base()


# ── internal helpers ──────────────────────────────────────────────────────────

def _make_id(path: str) -> str:
    return hashlib.md5(path.encode()).hexdigest()


def _clean_title(stem: str) -> str:
    for ch in [".", "-", "_"]:
        stem = stem.replace(ch, " ")
    return " ".join(w.capitalize() for w in stem.split())


def _get_duration(path: str) -> float | None:
    ffprobe = bundled_bin("ffprobe")
    if not ffprobe:
        return None
    try:
        r = subprocess.run(
            [ffprobe, "-v", "quiet", "-show_entries",
             "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, timeout=5,
        )
        if r.returncode == 0:
            return float(r.stdout.strip())
    except Exception:
        pass
    return None


def _make_entry(fp: Path, base_str: str, stat) -> dict:
    try:
        rel_parts = fp.relative_to(base_str).parts
        category = rel_parts[0] if len(rel_parts) > 1 else "Uncategorized"
    except ValueError:
        category = "Uncategorized"

    ext = fp.suffix.lower()
    size = stat.st_size
    return {
        "id":        _make_id(str(fp)),
        "title":     _clean_title(fp.stem),
        "path":      str(fp),
        "base_path": base_str,
        "category":  category,
        "extension": ext.lstrip("."),
        "mime_type": MIME_TYPES.get(ext, "video/mp4"),
        "filename":  fp.name,
        "size":      size,
        "size_mb":   round(size / (1024 * 1024), 1),
        "mtime":     stat.st_mtime,
        "duration":  None,
    }


def _scan_one_base(base_str: str, target: dict) -> int:
    """Scan a single directory into target dict (no lock needed). Returns added count."""
    base = Path(base_str)
    if not base.exists():
        print(f"[scanner] Path not found, skipping: {base_str}")
        return 0

    print(f"[scanner] Scanning: {base_str}")
    added = 0
    for fp in base.rglob("*"):
        if fp.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        try:
            stat = fp.stat()
        except OSError:
            continue
        if stat.st_size < _MIN_VIDEO_BYTES:
            continue
        if fp.suffix.lower() == ".ts" and not _is_mpeg_ts(fp):
            continue
        vid = _make_id(str(fp))
        if vid not in target:
            target[vid] = _make_entry(fp, base_str, stat)
            added += 1
    return added


# ── public API ────────────────────────────────────────────────────────────────

def load_db(db: dict) -> None:
    """Replace in-memory db with pre-loaded data (e.g. from metadata cache)."""
    global _db
    with _lock:
        _db = dict(db)


def scan(paths: list[str]) -> dict[str, dict]:
    """Full rescan — builds new db without holding the lock, then swaps atomically.
    Readers (all_videos, by_id, etc.) are never blocked during the filesystem walk."""
    global _db
    new_db: dict[str, dict] = {}
    for p in paths:
        _scan_one_base(p, new_db)
    print(f"[scanner] Full scan complete: {len(new_db)} videos")
    with _lock:
        _db = new_db
    return _db


def scan_add(paths: list[str]) -> int:
    """Add only new paths — builds entries without holding the lock, then merges atomically."""
    new_entries: dict[str, dict] = {}
    for p in paths:
        _scan_one_base(p, new_entries)
    with _lock:
        added = sum(1 for vid in new_entries if vid not in _db)
        _db.update(new_entries)
    print(f"[scanner] scan_add: +{added} videos. Total: {len(_db)}")
    return added


def scan_remove(paths: list[str]) -> int:
    """Remove all entries whose base_path is in paths. Returns count removed."""
    with _lock:
        path_set = set(paths)
        ids = [vid for vid, v in _db.items() if v.get("base_path") in path_set]
        for vid in ids:
            del _db[vid]
    print(f"[scanner] scan_remove: -{len(ids)} videos. Total: {len(_db)}")
    return len(ids)


def add_video_file(file_path: str, base_path: str) -> bool:
    """Add a single video file (called by watcher on creation). Returns True if added."""
    fp = Path(file_path)
    if fp.suffix.lower() not in VIDEO_EXTENSIONS:
        return False
    try:
        stat = fp.stat()
    except OSError:
        return False
    if stat.st_size < _MIN_VIDEO_BYTES:
        return False
    if fp.suffix.lower() == ".ts" and not _is_mpeg_ts(fp):
        return False
    vid = _make_id(file_path)
    with _lock:
        if vid in _db:
            return False
        _db[vid] = _make_entry(fp, base_path, stat)
    return True


def remove_video_by_path(file_path: str) -> bool:
    """Remove a single video by its absolute path (called by watcher on deletion). Returns True if removed."""
    vid = _make_id(file_path)
    with _lock:
        if vid in _db:
            del _db[vid]
            return True
    return False


def remove_videos_under(folder_path: str) -> int:
    """Remove all videos located within a folder (recursively). Returns count removed."""
    import os
    prefix = str(folder_path).rstrip(os.sep) + os.sep
    with _lock:
        ids = [vid for vid, v in _db.items() if v.get("path", "").startswith(prefix)]
        for vid in ids:
            del _db[vid]
    return len(ids)


def get_db() -> dict[str, dict]:
    """Return a reference to the current db (read-only use only from outside)."""
    return _db


def load_duration(video_id: str) -> float | None:
    video = _db.get(video_id)
    if not video:
        return None
    if video["duration"] is not None:
        return video["duration"]
    dur = _get_duration(video["path"])
    with _lock:
        if video_id in _db:
            _db[video_id]["duration"] = dur
    return dur


def file_to_id(path: str) -> str:
    """Compute the video ID for a given absolute file path."""
    return _make_id(path)


def file_to_title(stem: str) -> str:
    """Convert a filename stem to a display title."""
    return _clean_title(stem)


def is_real_video(fp: Path, size: int) -> bool:
    """Return True if fp looks like a real video file (not TypeScript source)."""
    if size < _MIN_VIDEO_BYTES:
        return False
    if fp.suffix.lower() == ".ts" and not _is_mpeg_ts(fp):
        return False
    return True


def all_videos() -> list[dict]:
    with _lock:
        return list(_db.values())


def by_id(video_id: str) -> dict | None:
    return _db.get(video_id)


def by_category(category: str) -> list[dict]:
    with _lock:
        return [v for v in _db.values() if v["category"].lower() == category.lower()]


def search(query: str) -> list[dict]:
    q = query.lower()
    with _lock:
        return [v for v in _db.values() if q in v["title"].lower() or q in v["filename"].lower()]


def categories() -> list[dict]:
    counts: dict[str, int] = {}
    with _lock:
        for v in _db.values():
            counts[v["category"]] = counts.get(v["category"], 0) + 1
    return [{"name": k, "count": c} for k, c in sorted(counts.items())]
