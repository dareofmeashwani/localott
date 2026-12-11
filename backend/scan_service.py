"""
Scan coordination: scanning-state flag + background scan helpers.

All scan-triggering code (lifespan, /refresh, /settings) calls into here
instead of duplicating inline _bg lambdas.  Three entry points:

  run_full(paths)           — clear DB and rescan everything
  run_update(paths, ...)    — add/remove specific paths incrementally
  preload_bg()              — skip scan; only run thumbnails + duration loading
"""

import threading
from concurrent.futures import ThreadPoolExecutor

import metadata
import scanner
import watcher

# ── scanning state ────────────────────────────────────────────────────────────

_scanning = False
_scanning_lock = threading.Lock()

_dur_lock = threading.Lock()


def is_scanning() -> bool:
    return _scanning


def set_scanning(val: bool) -> None:
    global _scanning
    with _scanning_lock:
        _scanning = val


# ── post-scan work ────────────────────────────────────────────────────────────

def _preload_durations() -> None:
    """Load missing video durations (runs synchronously in the calling thread)."""
    if not _dur_lock.acquire(blocking=False):
        return
    try:
        missing = [v for v in scanner.all_videos() if v.get("duration") is None]
        if not missing:
            return
        print(f"[durations] Loading {len(missing)} missing durations…")
        with ThreadPoolExecutor(max_workers=4) as pool:
            pool.map(lambda v: scanner.load_duration(v["id"]), missing)
        print("[durations] Done.")
    except Exception as e:
        print(f"[durations] Error: {e}")
    finally:
        _dur_lock.release()


def preload_bg() -> None:
    """Kick off thumbnail pre-generation and duration loading in background threads."""
    import thumbnails  # deferred import to avoid circular dependency at module init
    import main as _main  # deferred to avoid circular import at module init

    thumbnails.pregenerate_bg()
    threading.Thread(target=_preload_durations, daemon=True).start()
    try:
        _main.invalidate_list_caches()
    except Exception:
        pass


# ── scan entry points ─────────────────────────────────────────────────────────

def run_full(paths: list[str], *, restart_watcher: bool = True) -> None:
    """Full rescan — clear DB and rescan all paths. Fires a daemon thread."""
    def _bg():
        set_scanning(True)
        try:
            scanner.scan(paths)
            metadata.save(scanner.get_db(), paths)
            if restart_watcher:
                watcher.restart(paths)
        except Exception as e:
            print(f"[scan_service] Full scan error: {e}")
        finally:
            set_scanning(False)
        preload_bg()

    threading.Thread(target=_bg, daemon=True).start()


def run_update(
    paths: list[str],
    *,
    added: list[str] | None = None,
    removed: list[str] | None = None,
    restart_watcher: bool = True,
) -> None:
    """Incremental update — add/remove specific paths. Fires a daemon thread."""
    added   = added   or []
    removed = removed or []

    def _bg():
        set_scanning(True)
        try:
            if removed:
                scanner.scan_remove(removed)
            if added:
                scanner.scan_add(added)
            if added or removed:
                metadata.save(scanner.get_db(), paths)
            if restart_watcher:
                watcher.restart(paths)
        except Exception as e:
            print(f"[scan_service] Update scan error: {e}")
        finally:
            set_scanning(False)
        if added:
            preload_bg()

    threading.Thread(target=_bg, daemon=True).start()


def run_add_one(all_paths: list[str], new_paths: list[str]) -> None:
    """Convenience: add a set of new paths to an already-running library."""
    run_update(all_paths, added=new_paths)
