"""
Scheduled background transcoder.

Worker thread runs continuously when active. A separate scheduler thread
starts the worker at WINDOW_START_H:WINDOW_START_M (12:30 AM) if not already running, and stops
it at WINDOW_END_H:WINDOW_END_M (7:20 AM) regardless.

Manual control:
  start() — start immediately at any time; ignored if already running
  stop()  — stop after the current file finishes (also used by scheduler)

Conversion priority:
  1. Any file whose probe reports mode="hls" (needs transcoding to stream)
  2. Sorted by file size ascending so short clips finish first

Output format:
  - Video  : stream copy if already H.264 8-bit (seconds); H.264 HW/SW otherwise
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

# ── schedule (24-hour clock, local time) ──────────────────────────────────────
WINDOW_START_H, WINDOW_START_M = 0, 30   # 12:30 AM — scheduler auto-starts worker
WINDOW_END_H,   WINDOW_END_M   = 7, 20   #  7:20 AM — scheduler always stops worker

# ── state ─────────────────────────────────────────────────────────────────────
_STATE_FILE = paths.data_root() / "data" / "pretranscode_state.json"

_lock        = threading.Lock()

# Worker thread signals
_stop_event  = threading.Event()   # set → worker exits after current job
_force_event = threading.Event()   # set → manual start, retries errors ignoring 24 h window

# Scheduler thread signals
_sched_stop  = threading.Event()   # set → scheduler thread exits

_thread: threading.Thread | None       = None  # worker
_sched_thread: threading.Thread | None = None  # scheduler

# Set while a transcode is running; read by status().
_current: dict | None = None

# Pending list cached by the worker loop — updated each iteration so that
# status() never has to call _get_pending() (which runs ffprobe per file).
_pending_snapshot: list[dict] = []

# State snapshot kept in sync by _save_state() — status() reads this instead
# of hitting disk every call.
_state_snapshot: dict = {"completed": [], "direct_play": [], "errors": {}}


# ── helpers ───────────────────────────────────────────────────────────────────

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
    global _state_snapshot
    import json
    try:
        _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2))
        tmp.replace(_STATE_FILE)
    except Exception as e:
        print(f"[pretranscode] state save failed: {e}")
    with _lock:
        _state_snapshot = {
            "completed":   list(state.get("completed", [])),
            "direct_play": list(state.get("direct_play", [])),
            "errors":      dict(state.get("errors", {})),
        }


def _get_pending() -> list[dict]:
    """Return HLS-mode videos not yet processed, smallest first.

    Completed and direct-play files are skipped permanently; errored files
    are retried every run.

    When a file probes as mode='direct' (already browser-compatible) it is
    written to the 'direct_play' list in state so future calls skip the
    ffprobe entirely — no repeated probing for files that will never need
    transcoding.
    """
    state  = _load_state()
    done   = set(state.get("completed", []))
    direct = set(state.get("direct_play", []))

    pending    = []
    new_direct: list[str] = []

    for video in scanner.all_videos():
        src = video.get("path", "")
        if not src or src in done or src in direct:
            continue
        try:
            info = transcode.probe(video["id"])
        except Exception:
            continue
        if info.get("mode") == "hls":
            pending.append(video)
        else:
            new_direct.append(src)

    if new_direct:
        direct_list = state.setdefault("direct_play", [])
        for path in new_direct:
            if path not in direct_list:
                direct_list.append(path)
        _save_state(state)

    pending.sort(key=lambda v: v.get("size", 0))
    return pending


def _output_path(source: str) -> Path:
    p = Path(source)
    if p.suffix.lower() == ".mp4":
        return p  # will overwrite in-place via .part rename
    return p.with_suffix(".mp4")


def _build_cmd(ff: str, source: str, part: Path, info: dict) -> list[str]:
    """Build the ffmpeg command for a full-file MP4 transcode."""
    venc       = transcode._VENC
    src_h      = (info.get("video") or {}).get("height")
    n_aud      = len(info.get("audio", []))
    copy_video = info.get("copy_video", False)

    text_sub_indices = [
        s["index"] for s in info.get("subtitles", [])
        if s.get("type") == "text" and not s.get("external")
    ]

    cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error",
           "-progress", "pipe:1", "-nostats"]

    # For non-copy paths decode faster by skipping loop filter (RPi / SW decode).
    if not copy_video:
        cmd += ["-skip_loop_filter", "all"]

    cmd += ["-i", source]

    cmd += ["-map", "0:v:0"]
    for i in range(n_aud):
        cmd += ["-map", f"0:a:{i}"]
    for s_idx in text_sub_indices:
        cmd += ["-map", f"0:s:{s_idx}"]

    # ── video encoding ──────────────────────────────────────────────────────
    if copy_video:
        cmd += ["-c:v", "copy"]
    elif venc == "h264_videotoolbox":
        cmd += ["-c:v", "h264_videotoolbox", "-q:v", "60", "-pix_fmt", "yuv420p"]
    elif venc == "h264_v4l2m2m":
        bv = transcode._bitrate_for(src_h)
        cmd += ["-vf", "scale=trunc(iw/16)*16:trunc(ih/16)*16,format=yuv420p"]
        cmd += ["-c:v", "h264_v4l2m2m", "-b:v", bv]
    else:
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                "-profile:v", "high", "-pix_fmt", "yuv420p", "-threads", "0"]

    cmd += ["-c:a", "aac", "-ac", "2", "-b:a", "128k"]

    if text_sub_indices:
        cmd += ["-c:s", "mov_text"]

    # -f mp4 is explicit because the .part extension is not recognized by ffmpeg.
    cmd += ["-movflags", "+faststart", "-f", "mp4", str(part)]
    return cmd


def _migrate_ids(old_id: str, new_id: str) -> None:
    if old_id == new_id:
        return
    profiles.rename_video_id(old_id, new_id)
    user_playlists.rename_video_id(old_id, new_id)


# ── core transcode job ────────────────────────────────────────────────────────

def _transcode_one(video: dict) -> bool:
    global _current

    source    = video["path"]
    video_id  = video["id"]
    base_path = video.get("base_path", "")
    output    = _output_path(source)
    part      = output.parent / (output.stem + ".mp4.part")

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
                    "output": str(output), "started": datetime.datetime.now().isoformat(),
                    "percent": 0}

    print(f"[pretranscode] ▶ {Path(source).name}  →  {output.name}")

    cmd = _build_cmd(ff, source, part, info)
    duration = info.get("duration") or 0.0

    # Acquire the shared HW encoder slot (blocking — pretranscode is background,
    # it waits rather than races with an active streaming encode).
    hw_acquired = (transcode._VENC == "h264_v4l2m2m")
    if hw_acquired:
        transcode._hw_enc_sem.acquire()

    stderr_chunks: list[bytes] = []
    returncode = -1
    proc: subprocess.Popen | None = None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        # Drain stderr in a background thread — if we block on stdout while
        # stderr fills its OS pipe buffer (typically 64 KB), the process deadlocks.
        def _drain_stderr() -> None:
            for chunk in iter(lambda: proc.stderr.read(4096), b""):
                stderr_chunks.append(chunk)

        stderr_t = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_t.start()

        # Read progress key=value lines from stdout.
        # ffmpeg writes "out_time_us=N" every ~0.5 s; compare to total duration
        # for a clean 0-99 % while running, 100 % on completion.
        for raw in proc.stdout:
            key, _, val = raw.decode("utf-8", "ignore").strip().partition("=")
            if key == "out_time_us" and duration > 0:
                try:
                    pct = min(99, int(int(val) / (duration * 1_000_000) * 100))
                    with _lock:
                        if _current is not None:
                            _current["percent"] = pct
                except (ValueError, TypeError):
                    pass

        proc.stdout.close()
        returncode = proc.wait()
        stderr_t.join(timeout=5)

    except Exception as e:
        print(f"[pretranscode] subprocess error: {e}")
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:
                pass
        if part.exists():
            part.unlink()
        with _lock:
            _current = None
        return False
    finally:
        if hw_acquired:
            transcode._hw_enc_sem.release()

    with _lock:
        _current = None

    err = b"".join(stderr_chunks).decode("utf-8", "ignore") if stderr_chunks else ""

    if returncode != 0 or not part.exists() or part.stat().st_size == 0:
        print(f"[pretranscode] ✗ ffmpeg failed for {Path(source).name} (exit {returncode})")
        print(f"[pretranscode]   cmd: {' '.join(cmd)}")
        if err:
            print("[pretranscode]   stderr:")
            for line in err.splitlines():
                print(f"[pretranscode]     {line}")
        if part.exists():
            part.unlink()
        return False

    os.replace(part, output)
    new_id = scanner.file_to_id(str(output))

    scanner.remove_video_by_path(source)
    scanner.add_video_file(str(output), base_path)

    _migrate_ids(video_id, new_id)
    transcode.clear_probe_cache_entry(video_id)

    if str(output) != source and os.path.exists(source):
        try:
            os.remove(source)
        except OSError as e:
            print(f"[pretranscode] warning: could not delete {Path(source).name}: {e}")

    print(f"[pretranscode] ✓ Done: {Path(source).name}  →  {output.name}")
    return True


# ── worker loop ───────────────────────────────────────────────────────────────

def _loop() -> None:
    """Worker: processes files until _stop_event is set."""
    global _pending_snapshot
    # session_processed: successfully converted this session — never re-queued
    #   (guards against scanner/state race after os.remove).
    # session_failed: failed at least once this session — deferred to the end
    #   so other pending files are not blocked by one broken file.
    #   Reset once all non-failed candidates are exhausted, so failed files
    #   get a fresh retry round rather than being skipped forever.
    session_processed: set[str] = set()
    session_failed:    set[str] = set()

    while not _stop_event.is_set():
        all_pending = _get_pending()
        pending = [v for v in all_pending if v["path"] not in session_processed]

        # Keep snapshot fresh so status() always has a current picture.
        with _lock:
            _pending_snapshot = list(pending)

        if not pending:
            _stop_event.wait(300)  # nothing to do; recheck in 5 min
            continue

        # Prefer files that haven't failed yet this session.
        candidates = [v for v in pending if v["path"] not in session_failed]
        if not candidates:
            # All remaining files have failed this session — reset and retry all.
            session_failed.clear()
            candidates = pending

        video  = candidates[0]
        source = video["path"]
        ok     = _transcode_one(video)

        state = _load_state()
        if ok:
            # Mark done — prevents re-queue even if state/scanner hasn't caught up.
            session_processed.add(source)
            session_failed.discard(source)
            completed = state.setdefault("completed", [])
            if source not in completed:
                completed.append(source)
            state.get("errors", {}).pop(source, None)
        else:
            # Defer this file — move on to other pending files first.
            # .part is already deleted by _transcode_one.
            session_failed.add(source)
            state.setdefault("errors", {})[source] = {
                "reason":    "ffmpeg failed",
                "failed_at": datetime.datetime.now().isoformat(),
            }
        _save_state(state)

        if not ok:
            _stop_event.wait(10)  # brief back-off before next file


# ── scheduler loop ────────────────────────────────────────────────────────────

def _scheduler_loop() -> None:
    """Fires scheduled start (7:30 AM) and stop (12:30 PM) once per day."""
    last_start_date: datetime.date | None = None
    last_stop_date:  datetime.date | None = None

    while not _sched_stop.is_set():
        now   = datetime.datetime.now()
        today = now.date()

        # 7:30 AM — start worker if not already running
        if (now.hour == WINDOW_START_H and now.minute == WINDOW_START_M
                and last_start_date != today):
            last_start_date = today
            _do_start(manual=False)

        # 12:30 PM — stop worker regardless of how it was started
        if (now.hour == WINDOW_END_H and now.minute == WINDOW_END_M
                and last_stop_date != today):
            last_stop_date = today
            _do_stop(source="schedule")

        _sched_stop.wait(60)


# ── internal start / stop ─────────────────────────────────────────────────────

def _do_start(manual: bool) -> None:
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            if manual:
                print("[pretranscode] Already running — ignoring /start")
            return
        if manual:
            _force_event.set()
        _stop_event.clear()
        _thread = threading.Thread(target=_loop, daemon=True, name="pretranscode")
        _thread.start()
    label = "manual" if manual else "scheduled"
    print(f"[pretranscode] Started ({label})")


def _do_stop(source: str = "api") -> None:
    _force_event.clear()
    _stop_event.set()
    print(f"[pretranscode] Stop requested ({source}) — will finish current file")


# ── public API ────────────────────────────────────────────────────────────────

def start() -> None:
    """Start immediately. Ignored if already running."""
    _do_start(manual=True)


def stop() -> None:
    """Stop after the current file finishes."""
    _do_stop(source="api")


def startup() -> None:
    """Call once from app lifespan — starts the scheduler thread."""
    global _sched_thread, _state_snapshot
    _sched_stop.clear()
    # Warm the state snapshot from disk so status() is always O(1) from the start.
    initial = _load_state()
    with _lock:
        _state_snapshot = {
            "completed":   list(initial.get("completed", [])),
            "direct_play": list(initial.get("direct_play", [])),
            "errors":      dict(initial.get("errors", {})),
        }
    _sched_thread = threading.Thread(target=_scheduler_loop, daemon=True,
                                     name="pretranscode-sched")
    _sched_thread.start()
    print(f"[pretranscode] Scheduler active — starts {WINDOW_START_H:02d}:{WINDOW_START_M:02d}, "
          f"stops {WINDOW_END_H:02d}:{WINDOW_END_M:02d} (local time)")


def shutdown() -> None:
    """Call from app lifespan teardown — stops scheduler and worker."""
    _sched_stop.set()
    _do_stop(source="shutdown")


def status() -> dict:
    with _lock:
        cur     = dict(_current) if _current else None
        running = bool(_thread and _thread.is_alive())
        pending = list(_pending_snapshot)
        state   = dict(_state_snapshot)
    return {
        "running":          running,
        "manual":           _force_event.is_set(),
        "schedule":         f"{WINDOW_START_H:02d}:{WINDOW_START_M:02d} start / {WINDOW_END_H:02d}:{WINDOW_END_M:02d} stop",
        "current":          cur,
        "pending_count":    len(pending),
        "pending":          [{"id": v["id"], "title": v.get("title"), "size_mb": v.get("size_mb")}
                             for v in pending[:20]],
        "completed_count":   len(state.get("completed", [])),
        "direct_play_count": len(state.get("direct_play", [])),
        "error_count":       len(state.get("errors", {})),
        "errors":           {
            path: (entry if isinstance(entry, dict) else {"reason": entry})
            for path, entry in state.get("errors", {}).items()
        },
    }

