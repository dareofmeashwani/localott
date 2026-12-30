"""
Scheduled background transcoder.

Runs a single background thread that wakes every minute. Between 13:00 and 18:00
(local time) it picks the smallest un-converted video and transcodes it to a
browser-compatible MP4 in-place, then deletes the original. While a file is not
yet converted the existing on-demand HLS path continues to serve it normally.

Conversion priority:
  1. Any file whose probe reports mode="hls" (needs transcoding to stream)
  2. Sorted by file size ascending so short clips finish first

Output format:
  - Video  : H.264 (hardware if available, libx264 fast otherwise)
  - Audio  : AAC 128 kbps stereo (all tracks)
  - Subs   : mov_text soft subs for text-based tracks; image subs (PGS/DVB) skipped
  - Flags  : +faststart so the MP4 is streamable over HTTP range requests

After a successful conversion:
  - Original file is deleted
  - Scanner in-memory DB is updated (remove old path, register new .mp4 path)
  - User progress, watchlist, hidden-CW, and playlists are migrated to the new ID
  - Probe cache entry for the old ID is evicted
"""

import datetime
import os
import subprocess
import threading
from pathlib import Path

import paths
import profiles
import scanner
import transcode
import user_playlists

# ── schedule window (24-hour clock, local time) ───────────────────────────────
WINDOW_START = 13   # 1 PM
WINDOW_END   = 18   # 6 PM

# ── state ─────────────────────────────────────────────────────────────────────
_STATE_FILE = paths.data_root() / "data" / "pretranscode_state.json"

_lock         = threading.Lock()
_stop_event   = threading.Event()
_force_event  = threading.Event()   # set by manual /start to bypass window check
_thread: threading.Thread | None = None

# Set while a transcode is running; read by status().
_current: dict | None = None


# ── helpers ───────────────────────────────────────────────────────────────────

def _in_window() -> bool:
    h = datetime.datetime.now().hour
    return WINDOW_START <= h < WINDOW_END


def _load_state() -> dict:
    import json
    try:
        if _STATE_FILE.exists():
            d = json.loads(_STATE_FILE.read_text())
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {"completed": [], "errors": {}}


def _save_state(state: dict) -> None:
    import json
    try:
        _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2))
        tmp.replace(_STATE_FILE)
    except Exception as e:
        print(f"[pretranscode] state save failed: {e}")


def _get_pending() -> list[dict]:
    """Return HLS-mode videos not yet processed, smallest first.
    Files that errored are retried after 24 hours."""
    state    = _load_state()
    done     = set(state.get("completed", []))
    errors   = state.get("errors", {})
    now      = datetime.datetime.now()

    pending = []
    for video in scanner.all_videos():
        src = video.get("path", "")
        if not src or src in done:
            continue
        # Skip recently failed files; retry after 24 h (schedule only — manual override retries all)
        if src in errors and not _force_event.is_set():
            entry = errors[src]
            failed_at_str = entry.get("failed_at") if isinstance(entry, dict) else None
            if failed_at_str:
                try:
                    failed_at = datetime.datetime.fromisoformat(failed_at_str)
                    if (now - failed_at).total_seconds() < 86400:
                        continue
                except ValueError:
                    pass
            else:
                # Legacy string entry — treat as old enough to retry
                pass
        try:
            info = transcode.probe(video["id"])
        except Exception:
            continue
        if info.get("mode") == "hls":
            pending.append(video)

    pending.sort(key=lambda v: v.get("size", 0))
    return pending


def _output_path(source: str) -> Path:
    """
    Target path for the transcoded file.
    If the source is already .mp4 (but HLS-mode, e.g. H.265 in MP4), we write
    to a sibling temp name and atomically replace the source after success.
    """
    p = Path(source)
    if p.suffix.lower() == ".mp4":
        return p  # will overwrite in-place via .part rename
    return p.with_suffix(".mp4")


def _build_cmd(ff: str, source: str, part: Path, info: dict) -> list[str]:
    """Build the ffmpeg command for a full-file MP4 transcode."""
    venc      = transcode._VENC
    src_h     = (info.get("video") or {}).get("height")
    n_aud     = len(info.get("audio", []))
    copy_video = info.get("copy_video", False)

    # Only text subtitles can go into an MP4 as mov_text.
    # Image subs (PGS, DVB) are silently dropped — they remain accessible via
    # the HLS burn-in path until the file is replaced.
    text_sub_indices = [
        s["index"] for s in info.get("subtitles", [])
        if s.get("type") == "text"
    ]

    cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error"]

    # For non-copy paths decode faster by skipping loop filter (RPi / SW decode).
    if not copy_video:
        cmd += ["-skip_loop_filter", "all"]

    cmd += ["-i", source]

    # Map: one video, all audio tracks, text subs only
    cmd += ["-map", "0:v:0"]
    for i in range(n_aud):
        cmd += ["-map", f"0:a:{i}"]
    for s_idx in text_sub_indices:
        cmd += ["-map", f"0:s:{s_idx}"]

    # ── video encoding ──────────────────────────────────────────────────────
    if copy_video:
        # Source is already H.264 8-bit — stream copy, no re-encode needed.
        # Remux from MKV/AVI/etc. to MP4 takes seconds regardless of file size.
        cmd += ["-c:v", "copy"]
    elif venc == "h264_videotoolbox":
        # Apple VideoToolbox hardware encoder: very fast, good quality.
        cmd += ["-c:v", "h264_videotoolbox", "-q:v", "60", "-pix_fmt", "yuv420p"]
    elif venc == "h264_v4l2m2m":
        # RPi V4L2 hardware encoder. Requires 16-aligned dimensions.
        bv = transcode._bitrate_for(src_h)
        cmd += ["-vf", "scale=trunc(iw/16)*16:trunc(ih/16)*16,format=yuv420p"]
        cmd += ["-c:v", "h264_v4l2m2m", "-b:v", bv]
    else:
        # libx264 software fallback. veryfast preset is ~3× faster than fast
        # with only marginal quality difference for a one-time background job.
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                "-profile:v", "high", "-pix_fmt", "yuv420p", "-threads", "0"]

    # ── audio ───────────────────────────────────────────────────────────────
    # Convert all tracks to stereo AAC — plays on every device and browser.
    cmd += ["-c:a", "aac", "-ac", "2", "-b:a", "128k"]

    # ── subtitles ───────────────────────────────────────────────────────────
    if text_sub_indices:
        cmd += ["-c:s", "mov_text"]

    # ── output ──────────────────────────────────────────────────────────────
    # +faststart moves the MP4 index to the front so HTTP servers can seek
    # without downloading the entire file first.
    # -f mp4 is explicit because the .part extension is not recognized by ffmpeg.
    cmd += ["-movflags", "+faststart", "-f", "mp4", str(part)]
    return cmd


def _migrate_ids(old_id: str, new_id: str) -> None:
    """Propagate a video-ID rename into all user data stores."""
    if old_id == new_id:
        return
    profiles.rename_video_id(old_id, new_id)
    user_playlists.rename_video_id(old_id, new_id)


# ── core transcode job ────────────────────────────────────────────────────────

def _transcode_one(video: dict) -> bool:
    """
    Transcode one video to a permanent MP4, delete the original, and update
    all in-memory indexes.  Returns True on success.
    """
    global _current

    source    = video["path"]
    video_id  = video["id"]
    base_path = video.get("base_path", "")
    output    = _output_path(source)
    # Always write to a .part file so a failure leaves the original intact.
    part = output.parent / (output.stem + ".mp4.part")

    ff = paths.bundled_bin("ffmpeg")
    if not ff:
        print("[pretranscode] ffmpeg not available")
        return False

    try:
        info = transcode.probe(video_id)
    except Exception as e:
        print(f"[pretranscode] probe failed for {Path(source).name}: {e}")
        return False

    if part.exists():
        part.unlink()

    with _lock:
        _current = {"video_id": video_id, "source": source,
                    "output": str(output), "started": datetime.datetime.now().isoformat()}

    print(f"[pretranscode] ▶ {Path(source).name}  →  {output.name}")

    cmd = _build_cmd(ff, source, part, info)

    # No timeout: a 2-hour movie can take minutes (HW) or hours (SW libx264).
    try:
        r = subprocess.run(cmd, capture_output=True)
    except Exception as e:
        print(f"[pretranscode] subprocess error: {e}")
        if part.exists():
            part.unlink()
        with _lock:
            _current = None
        return False

    with _lock:
        _current = None

    if r.returncode != 0 or not part.exists() or part.stat().st_size == 0:
        err = r.stderr.decode("utf-8", "ignore") if r.stderr else ""
        print(f"[pretranscode] ✗ ffmpeg failed for {Path(source).name} (exit {r.returncode})")
        print(f"[pretranscode]   cmd: {' '.join(cmd)}")
        if err:
            print("[pretranscode]   stderr:")
            for line in err.splitlines():
                print(f"[pretranscode]     {line}")
        if part.exists():
            part.unlink()
        return False

    # ── success: install the new file ──────────────────────────────────────
    # Atomic replace: if output == source (H.265-in-MP4 case) this overwrites
    # the original; otherwise it creates a new .mp4 alongside it.
    os.replace(part, output)

    new_id = scanner.file_to_id(str(output))

    # Update the in-memory scanner DB.
    scanner.remove_video_by_path(source)
    if str(output) != source:
        # New filename — register it; if it's the same path, the file already
        # replaced the entry the watcher will pick up momentarily anyway.
        scanner.add_video_file(str(output), base_path)

    # Migrate user data so progress / watchlist / playlists survive the rename.
    _migrate_ids(video_id, new_id)

    # Evict probe cache for the old ID; the new file will be probed fresh.
    transcode.clear_probe_cache_entry(video_id)

    # Delete the original only if it's a different path than the output.
    if str(output) != source and os.path.exists(source):
        try:
            os.remove(source)
        except OSError as e:
            print(f"[pretranscode] warning: could not delete {Path(source).name}: {e}")

    print(f"[pretranscode] ✓ Done: {Path(source).name}  →  {output.name}")
    return True


# ── scheduler loop ────────────────────────────────────────────────────────────

def _loop() -> None:
    # Tracks paths that failed in this run so force mode doesn't spin on the same file.
    session_failed: set[str] = set()

    while not _stop_event.is_set():
        if not _in_window() and not _force_event.is_set():
            _stop_event.wait(60)   # check again in one minute
            continue

        pending = [v for v in _get_pending() if v["path"] not in session_failed]
        if not pending:
            _stop_event.wait(300)  # nothing to do; sleep 5 min then recheck
            continue

        video  = pending[0]
        source = video["path"]
        ok     = _transcode_one(video)

        state = _load_state()
        if ok:
            completed = state.setdefault("completed", [])
            if source not in completed:
                completed.append(source)
            state.get("errors", {}).pop(source, None)
        else:
            session_failed.add(source)
            state.setdefault("errors", {})[source] = {
                "reason":    "ffmpeg failed",
                "failed_at": datetime.datetime.now().isoformat(),
            }
        _save_state(state)

        if not ok:
            # Back off briefly before attempting the next candidate.
            _stop_event.wait(10)


# ── public API ────────────────────────────────────────────────────────────────

def start(force: bool = False) -> None:
    """Start the background scheduler thread (call once from lifespan).
    Pass force=True to run immediately regardless of the schedule window."""
    global _thread
    if force:
        _force_event.set()
    if _thread and _thread.is_alive():
        return
    _stop_event.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="pretranscode")
    _thread.start()
    mode = "manual override" if force else f"window {WINDOW_START:02d}:00–{WINDOW_END:02d}:00"
    print(f"[pretranscode] Scheduler started — {mode}")


def stop() -> None:
    """Signal the scheduler thread to exit cleanly."""
    _force_event.clear()
    _stop_event.set()


def status() -> dict:
    """Return a status snapshot for the API."""
    state = _load_state()
    pending = _get_pending()
    with _lock:
        cur = dict(_current) if _current else None
    return {
        "in_window":        _in_window(),
        "forced":           _force_event.is_set(),
        "window":           f"{WINDOW_START:02d}:00–{WINDOW_END:02d}:00",
        "current":          cur,
        "pending_count":    len(pending),
        "pending":          [{"id": v["id"], "title": v.get("title"), "size_mb": v.get("size_mb")}
                             for v in pending[:20]],
        "completed_count":  len(state.get("completed", [])),
        "error_count":      len(state.get("errors", {})),
        "errors":           {
            path: (entry if isinstance(entry, dict) else {"reason": entry})
            for path, entry in state.get("errors", {}).items()
        },
    }
