import json
import uuid
from datetime import datetime
from pathlib import Path
from threading import Lock

from paths import data_root

_STORE = data_root() / "data" / "user_playlists.json"
_lock  = Lock()
_db: list[dict] = []


def _save() -> None:
    with _lock:
        snapshot = list(_db)
    try:
        _STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STORE.with_suffix(".tmp")
        tmp.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        tmp.replace(_STORE)
    except Exception as e:
        print(f"[user_playlists] save failed: {e}")


def _load() -> None:
    global _db
    if not _STORE.exists():
        return
    try:
        data = json.loads(_STORE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            _db = data
    except Exception as e:
        print(f"[user_playlists] load failed: {e}")


_load()


def get_all() -> list[dict]:
    with _lock:
        return list(_db)


def get_by_id(playlist_id: str) -> dict | None:
    with _lock:
        return next((p for p in _db if p["id"] == playlist_id), None)


def create(title: str) -> dict:
    now = datetime.now().isoformat()
    pl = {
        "id":         "up_" + str(uuid.uuid4())[:8],
        "title":      title,
        "video_ids":  [],
        "created_at": now,
        "updated_at": now,
    }
    with _lock:
        _db.append(pl)
    _save()
    return pl


def update_title(playlist_id: str, title: str) -> dict | None:
    with _lock:
        pl = next((p for p in _db if p["id"] == playlist_id), None)
        if pl is None:
            return None
        pl["title"]      = title
        pl["updated_at"] = datetime.now().isoformat()
    _save()
    return pl


def delete(playlist_id: str) -> bool:
    with _lock:
        for i, p in enumerate(_db):
            if p["id"] == playlist_id:
                _db.pop(i)
                break
        else:
            return False
    _save()
    return True


def add_videos(playlist_id: str, video_ids: list[str]) -> dict | None:
    with _lock:
        pl = next((p for p in _db if p["id"] == playlist_id), None)
        if pl is None:
            return None
        existing = set(pl["video_ids"])
        for vid in video_ids:
            if vid not in existing:
                pl["video_ids"].append(vid)
                existing.add(vid)
        pl["updated_at"] = datetime.now().isoformat()
    _save()
    return pl


def remove_video(playlist_id: str, video_id: str) -> dict | None:
    with _lock:
        pl = next((p for p in _db if p["id"] == playlist_id), None)
        if pl is None:
            return None
        pl["video_ids"]  = [v for v in pl["video_ids"] if v != video_id]
        pl["updated_at"] = datetime.now().isoformat()
    _save()
    return pl


def reorder(playlist_id: str, video_ids: list[str]) -> dict | None:
    with _lock:
        pl = next((p for p in _db if p["id"] == playlist_id), None)
        if pl is None:
            return None
        current          = set(pl["video_ids"])
        pl["video_ids"]  = [v for v in video_ids if v in current]
        pl["updated_at"] = datetime.now().isoformat()
    _save()
    return pl


def rename_video_id(old_id: str, new_id: str) -> int:
    """Replace old_id with new_id in every playlist. Returns playlists changed."""
    changed = 0
    with _lock:
        for pl in _db:
            if old_id in pl["video_ids"]:
                pl["video_ids"] = [new_id if v == old_id else v for v in pl["video_ids"]]
                pl["updated_at"] = datetime.now().isoformat()
                changed += 1
    if changed:
        _save()
    return changed
