"""
Profiles storage — per-profile watch progress and watchlist.
All data lives in data/profiles.json, protected by a threading.Lock.
Writes are atomic (tmp → rename).
"""

import json
import threading
import uuid
from datetime import datetime

from paths import data_root

_FILE = data_root() / "data" / "profiles.json"
_lock = threading.Lock()

_mem_cache: dict | None = None
_mem_mtime: float = -1.0


def _ensure_dir() -> None:
    _FILE.parent.mkdir(parents=True, exist_ok=True)


def _read() -> dict:
    """Return profiles data, using the in-memory cache when the file is unchanged.
    Caller must hold _lock."""
    global _mem_cache, _mem_mtime
    try:
        mtime = _FILE.stat().st_mtime if _FILE.exists() else -1.0
    except OSError:
        mtime = -1.0
    if _mem_cache is not None and mtime == _mem_mtime:
        return _mem_cache
    if _FILE.exists():
        try:
            data = json.loads(_FILE.read_text())
            _mem_cache = data
            _mem_mtime = mtime
            return data
        except Exception as e:
            print(f"[profiles] Corrupt profiles file, resetting: {e}")
    empty: dict = {"profiles": {}}
    _mem_cache = empty
    _mem_mtime = -1.0
    return empty


def _write(data: dict) -> None:
    """Atomically write to disk and update the in-memory cache. Caller must hold _lock."""
    global _mem_cache, _mem_mtime
    _ensure_dir()
    tmp = _FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        tmp.replace(_FILE)
        _mem_cache = data
        try:
            _mem_mtime = _FILE.stat().st_mtime
        except OSError:
            _mem_mtime = -1.0
    except Exception as e:
        tmp.unlink(missing_ok=True)
        print(f"[profiles] Failed to save: {e}")
        raise


# ── profile CRUD ─────────────────────────────────────────────────────────────

def get_all() -> list[dict]:
    with _lock:
        return list(_read().get("profiles", {}).values())


def get_by_id(profile_id: str) -> dict | None:
    with _lock:
        return _read().get("profiles", {}).get(profile_id)


def create(name: str, color: str = "#7c3aed", avatar: str = "🎬") -> dict:
    with _lock:
        data = _read()
        pid  = str(uuid.uuid4())[:8]
        profile = {
            "id": pid, "name": name, "color": color, "avatar": avatar,
            "created_at": datetime.now().isoformat(), "progress": {}, "watchlist": [],
        }
        data["profiles"][pid] = profile
        _write(data)
        return dict(profile)


def delete(profile_id: str) -> bool:
    with _lock:
        data = _read()
        if profile_id not in data.get("profiles", {}):
            return False
        del data["profiles"][profile_id]
        _write(data)
        return True


# ── progress ──────────────────────────────────────────────────────────────────

def save_progress(profile_id: str, video_id: str, position: float, duration: float) -> dict:
    with _lock:
        data = _read()
        if profile_id not in data.get("profiles", {}):
            raise ValueError("Profile not found")

        profile = data["profiles"][profile_id]
        progress = profile.setdefault("progress", {})

        # 1. Never track short videos (< 5 minutes).
        if duration > 0 and duration < 300:
            return {}

        pct = position / duration if duration > 0 else 0

        # 2 & 3. Video is essentially done (≥97% watched) or already marked
        #         completed — delete any stored progress and return.
        if pct >= 0.97:
            progress.pop(video_id, None)
            _write(data)
            return {}

        completed = pct >= 0.9
        entry = {
            "position":   round(position, 2),
            "duration":   round(duration, 2),
            "percent":    round(pct * 100),
            "completed":  completed,
            "updated_at": datetime.now().isoformat(),
        }

        # If already completed, remove rather than re-save.
        if completed:
            progress.pop(video_id, None)
            _write(data)
            return {}

        progress[video_id] = entry
        # Un-hide from CW when the user watches again
        hidden = profile.setdefault("hidden_cw", [])
        if video_id in hidden:
            hidden.remove(video_id)
        _write(data)
        return dict(entry)


def get_progress(profile_id: str, video_id: str) -> dict | None:
    with _lock:
        p = _read().get("profiles", {}).get(profile_id)
        return p.get("progress", {}).get(video_id) if p else None


def get_all_progress(profile_id: str) -> dict:
    with _lock:
        p = _read().get("profiles", {}).get(profile_id)
        return dict(p.get("progress", {})) if p else {}


def get_continue_watching(profile_id: str) -> list[dict]:
    with _lock:
        p = _read().get("profiles", {}).get(profile_id)
        if not p:
            return []
        hidden = set(p.get("hidden_cw", []))
        items = [
            {"video_id": vid, **info}
            for vid, info in p.get("progress", {}).items()
            if not info.get("completed", False)
            and info.get("position", 0) > 5
            and vid not in hidden
        ]
    return sorted(items, key=lambda x: x.get("updated_at", ""), reverse=True)


def hide_from_cw(profile_id: str, video_id: str) -> bool:
    """Hide a video from Continue Watching without deleting its progress."""
    with _lock:
        data    = _read()
        profile = data.get("profiles", {}).get(profile_id)
        if not profile:
            return False
        hidden = profile.setdefault("hidden_cw", [])
        if video_id not in hidden:
            hidden.append(video_id)
            _write(data)
        return True


def delete_progress(profile_id: str, video_id: str) -> bool:
    with _lock:
        data = _read()
        prog = data.get("profiles", {}).get(profile_id, {}).get("progress", {})
        if video_id not in prog:
            return False
        del prog[video_id]
        _write(data)
        return True


def rename_video_id(old_id: str, new_id: str) -> int:
    """Update every occurrence of old_id → new_id across all profiles.
    Touches progress, watchlist, and hidden_cw. Returns number of profiles changed."""
    changed = 0
    with _lock:
        data = _read()
        for profile in data.get("profiles", {}).values():
            dirty = False
            # progress dict
            prog = profile.get("progress", {})
            if old_id in prog:
                prog[new_id] = prog.pop(old_id)
                dirty = True
            # watchlist list
            wl = profile.get("watchlist", [])
            if old_id in wl:
                profile["watchlist"] = [new_id if v == old_id else v for v in wl]
                dirty = True
            # hidden_cw list
            hid = profile.get("hidden_cw", [])
            if old_id in hid:
                profile["hidden_cw"] = [new_id if v == old_id else v for v in hid]
                dirty = True
            if dirty:
                changed += 1
        if changed:
            _write(data)
    return changed


# ── watchlist ─────────────────────────────────────────────────────────────────

def get_watchlist(profile_id: str) -> list[str]:
    with _lock:
        p = _read().get("profiles", {}).get(profile_id)
        return list(p.get("watchlist", [])) if p else []


def add_to_watchlist(profile_id: str, video_id: str) -> bool:
    with _lock:
        data = _read()
        if profile_id not in data.get("profiles", {}):
            return False
        wl = data["profiles"][profile_id].setdefault("watchlist", [])
        if video_id not in wl:
            wl.append(video_id)
            _write(data)
        return True


def remove_from_watchlist(profile_id: str, video_id: str) -> bool:
    with _lock:
        data = _read()
        if profile_id not in data.get("profiles", {}):
            return False
        wl = data["profiles"][profile_id].get("watchlist", [])
        if video_id not in wl:
            return False
        wl.remove(video_id)
        data["profiles"][profile_id]["watchlist"] = wl
        _write(data)
        return True
