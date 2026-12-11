"""
Filesystem watcher — monitors video directories for changes and keeps
the in-memory scanner db + metadata.json in sync automatically.
"""

from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

import metadata
import scanner

_VIDEO_EXTS = scanner.VIDEO_EXTENSIONS

_observer: Observer | None = None
_current_paths: list[str] = []


def _queue_thumbnail(file_path: str) -> None:
    import thumbnails  # deferred — avoids circular import at module init
    vid_id = scanner.file_to_id(file_path)
    out = thumbnails.THUMB_DIR / f"{vid_id}.jpg"
    if not out.exists():
        thumbnails.extract_bg(vid_id, file_path, out)


def _invalidate_caches() -> None:
    try:
        import main as _main  # deferred — avoids circular import at module init
        _main.invalidate_list_caches()
    except Exception:
        pass


class _VideoHandler(FileSystemEventHandler):
    def __init__(self, base_path: str):
        self.base_path = base_path

    def _is_video(self, path: str) -> bool:
        return Path(path).suffix.lower() in _VIDEO_EXTS

    def on_created(self, event):
        try:
            if event.is_directory or not self._is_video(event.src_path):
                return
            if scanner.add_video_file(event.src_path, self.base_path):
                print(f"[watcher] + {event.src_path}")
                metadata.save(scanner.get_db(), _current_paths)
                _invalidate_caches()
                _queue_thumbnail(event.src_path)
        except Exception as e:
            print(f"[watcher] on_created error: {e}")

    def on_deleted(self, event):
        try:
            if event.is_directory or not self._is_video(event.src_path):
                return
            if scanner.remove_video_by_path(event.src_path):
                print(f"[watcher] - {event.src_path}")
                metadata.save(scanner.get_db(), _current_paths)
                _invalidate_caches()
        except Exception as e:
            print(f"[watcher] on_deleted error: {e}")

    def on_moved(self, event):
        try:
            changed = False
            if not event.is_directory:
                if self._is_video(event.src_path):
                    scanner.remove_video_by_path(event.src_path)
                    changed = True
                if self._is_video(event.dest_path):
                    scanner.add_video_file(event.dest_path, self.base_path)
                    changed = True
                    _queue_thumbnail(event.dest_path)
            if changed:
                print(f"[watcher] mv {event.src_path} → {event.dest_path}")
                metadata.save(scanner.get_db(), _current_paths)
                _invalidate_caches()
        except Exception as e:
            print(f"[watcher] on_moved error: {e}")


def start(paths: list[str]) -> None:
    global _observer, _current_paths
    stop()
    _current_paths = list(paths)
    _observer = Observer()
    active = [p for p in paths if Path(p).exists()]
    for p in active:
        _observer.schedule(_VideoHandler(p), p, recursive=True)
    if active:
        _observer.start()
        print(f"[watcher] Watching {len(active)} path(s)")
    else:
        print("[watcher] No valid paths to watch")


def stop() -> None:
    global _observer
    if _observer is not None and _observer.is_alive():
        _observer.stop()
        _observer.join()
        _observer = None


def restart(paths: list[str]) -> None:
    stop()
    start(paths)
