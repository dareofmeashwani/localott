import os
import random
import re
import shutil
import socket
import time
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Cookie, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import config
import downloader
import metadata
import paths
import playlist as playlist_mod
import pretranscode_service
import profiles as profile_store
import user_playlists as user_pl_store
import scan_service
import scanner
import storage
import thumbnails
import transcode
import watcher
import yt_downloader
import torrent_downloader
import uploader


def _active_paths() -> list[str]:
    """Stored paths take priority over .env defaults."""
    return storage.get_paths() or config.VIDEO_PATHS


# ── short-TTL in-memory caches ────────────────────────────────────────────────
_BROWSE_TTL      = 10.0  # seconds
_PLAYLIST_TTL    = 10.0
_VIDEOS_TTL      = 10.0
_FEATURED_TTL    = 30.0
_CATEGORIES_TTL  = 10.0
_SEARCH_TTL      =  5.0

_browse_cache:     dict[str, tuple[float, dict]] = {}   # path -> (ts, result)
_playlist_cache:   tuple[float, dict] | None = None
_playlist_lock   = threading.Lock()
_videos_cache:    dict[str | None, tuple[float, list]] = {}  # category -> (ts, list)
_videos_lock     = threading.Lock()
_featured_cache:   tuple[float, list] | None = None
_featured_lock   = threading.Lock()
_categories_cache: tuple[float, dict] | None = None
_categories_lock = threading.Lock()
_search_cache:     dict[str, tuple[float, list]] = {}   # query -> (ts, results)
_search_lock     = threading.Lock()


def invalidate_list_caches() -> None:
    """Clear browse + playlist + videos + featured + categories + search caches (call after library changes)."""
    global _playlist_cache, _featured_cache, _categories_cache
    _browse_cache.clear()
    with _playlist_lock:
        _playlist_cache = None
    with _videos_lock:
        _videos_cache.clear()
    with _featured_lock:
        _featured_cache = None
    with _categories_lock:
        _categories_cache = None
    with _search_lock:
        _search_cache.clear()


# ── lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure downloads folder is always part of the library paths
    dl_dir = str(downloader.downloads_dir())
    _stored = storage.get_paths() or list(config.VIDEO_PATHS)
    if dl_dir not in _stored:
        storage.set_paths(_stored + [dl_dir])

    paths = _active_paths()

    if metadata.exists():
        cached       = metadata.load()
        cached_paths = set(cached.get("scanned_paths", []))
        active_set   = set(paths)

        # Load cache synchronously — just JSON, done in milliseconds
        filtered = {
            k: v for k, v in cached.get("videos", {}).items()
            if v.get("base_path") in active_set
            and scanner.is_real_video(Path(v["path"]), v.get("size", 0))
        }
        scanner.load_db(filtered)
        print(f"[startup] Loaded {len(filtered)} videos from metadata cache")

        new_paths = [p for p in paths if p not in cached_paths]
        # Always rescan the downloads dir — new files may arrive between restarts
        if dl_dir in paths and dl_dir not in new_paths:
            new_paths = list(new_paths) + [dl_dir]
        if new_paths:
            print(f"[startup] Scanning {len(new_paths)} new path(s) in background…")
            scan_service.run_update(paths, added=new_paths, restart_watcher=False)
        else:
            scan_service.preload_bg()
    else:
        print(f"[startup] No cache — scanning {len(paths)} path(s) in background…")
        scan_service.run_full(paths, restart_watcher=False)

    watcher.start(paths)

    if not profile_store.get_all():
        profile_store.create("Default", "#7c3aed", "🎬")
        print("[startup] Created default profile")

    pretranscode_service.startup()

    yield
    watcher.stop()
    pretranscode_service.shutdown()
    torrent_downloader.shutdown()


app = FastAPI(title="LocalOtt OTT API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── helpers ───────────────────────────────────────────────────────────────────

def _parse_range(header: str, file_size: int) -> tuple[int, int]:
    """Parse 'bytes=start-end' header."""
    parts = header.replace("bytes=", "").split("-")
    start = int(parts[0]) if parts[0] else 0
    end   = int(parts[1]) if len(parts) > 1 and parts[1] else file_size - 1
    return start, min(end, file_size - 1)


def _svg_placeholder(title: str, video_id: str) -> Response:
    hue = int(video_id[:4], 16) % 360
    safe_title = title[:30].replace("<", "&lt;").replace(">", "&gt;")
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="hsl({hue},60%,25%)"/>
      <stop offset="100%" stop-color="hsl({(hue+40)%360},60%,15%)"/>
    </linearGradient>
  </defs>
  <rect width="320" height="180" fill="url(#g)"/>
  <text x="160" y="80" fill="rgba(255,255,255,0.15)" font-size="64"
        text-anchor="middle" font-family="sans-serif">▶</text>
  <text x="160" y="145" fill="rgba(255,255,255,0.85)" font-size="14"
        text-anchor="middle" font-family="sans-serif">{safe_title}</text>
</svg>"""
    return Response(content=svg, media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=86400"})


# ── scan / settings ───────────────────────────────────────────────────────────

FRONTEND_DIR = paths.resource_dir() / "frontend_dist"
_INDEX_HTML  = FRONTEND_DIR / "index.html"
_SERVE_SPA   = _INDEX_HTML.is_file()


_LAN_IP_UNSET = object()
_lan_ip_cache: object = _LAN_IP_UNSET


def _lan_ip() -> str | None:
    """Return the machine's outbound LAN IP (non-loopback). Cached for the process lifetime."""
    global _lan_ip_cache
    if _lan_ip_cache is _LAN_IP_UNSET:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.1)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            _lan_ip_cache = ip
        except Exception:
            _lan_ip_cache = None
    return _lan_ip_cache


@app.get("/api/server-info")
def server_info():
    """Return LAN-accessible base URL — needed by Cast receivers (can't reach localhost)."""
    ip = _lan_ip()
    return JSONResponse({
        "port":    config.PORT,
        "lan_ip":  ip,
        "lan_url": f"http://{ip}:{config.PORT}" if ip else None,
    }, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/")
def root():
    if _SERVE_SPA:
        return FileResponse(str(_INDEX_HTML))
    return {"message": "LocalOtt OTT API", "total_videos": len(scanner.all_videos())}


@app.get("/api/scan-status")
def scan_status():
    return {"scanning": scan_service.is_scanning(), "videos_found": len(scanner.all_videos())}


@app.get("/api/pretranscode/status")
def pretranscode_status():
    return pretranscode_service.status()


@app.post("/api/pretranscode/start")
def pretranscode_start():
    pretranscode_service.start()
    return {"ok": True, "message": "Pretranscode started (manual override — ignoring schedule window)"}


@app.post("/api/pretranscode/stop")
def pretranscode_stop():
    pretranscode_service.stop()
    return {"ok": True, "message": "Pretranscode stopped (current job will finish)"}


@app.post("/api/refresh")
def refresh():
    if scan_service.is_scanning():
        return {"message": "Scan already in progress", "scanning": True}
    scan_service.run_full(_active_paths())
    return {"message": "Rescan started", "scanning": True}


class SettingsBody(BaseModel):
    video_paths: list[str]


@app.get("/api/settings")
def get_settings():
    return {"video_paths": _active_paths()}


@app.post("/api/settings")
def save_settings(body: SettingsBody):
    new_paths = [p.strip() for p in body.video_paths if p.strip()]
    old_paths = storage.get_paths() or config.VIDEO_PATHS

    old_set = set(old_paths)
    new_set = set(new_paths)
    added   = [p for p in new_paths if p not in old_set]
    removed = [p for p in old_paths if p not in new_set]

    storage.set_paths(new_paths)
    scan_service.run_update(new_paths, added=added, removed=removed)

    return {
        "video_paths":   new_paths,
        "paths_added":   len(added),
        "paths_removed": len(removed),
        "scanning":      bool(added or removed),
    }


class YtCookiesBody(BaseModel):
    browser: str = ""
    file: str = ""


@app.get("/api/settings/yt-cookies")
def get_yt_cookies_settings():
    return storage.get_yt_cookies()


@app.post("/api/settings/yt-cookies")
def save_yt_cookies_settings(body: YtCookiesBody):
    storage.set_yt_cookies(body.browser.strip(), body.file.strip())
    return {"ok": True}


class DownloadDirBody(BaseModel):
    path: str = ""


@app.get("/api/settings/download-dir")
def get_download_dir_settings():
    """Return the effective download directory plus whether it's the default."""
    configured = storage.get_download_dir()
    return {
        "path":       str(storage.download_dir()),
        "configured": configured,
        "default":    str(storage.default_download_dir()),
        "is_default": not configured,
    }


@app.post("/api/settings/download-dir")
def save_download_dir_settings(body: DownloadDirBody):
    """Set (or reset) the base folder for all downloads & uploads.

    An empty path resets to the system default. The chosen folder is created if
    needed and registered as a library path so downloaded content is scanned.
    """
    raw = body.path.strip()

    if raw:
        target = Path(raw).expanduser()
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(400, f"Cannot create or access folder: {exc}")
        if not target.is_dir():
            raise HTTPException(400, "Path is not a directory")
        storage.set_download_dir(str(target))
    else:
        storage.set_download_dir("")

    new_dir = str(storage.download_dir())
    Path(new_dir).mkdir(parents=True, exist_ok=True)

    # Register the download dir as a library path so new downloads are scanned.
    current_paths = storage.get_paths() or list(config.VIDEO_PATHS)
    if new_dir not in current_paths:
        updated = current_paths + [new_dir]
        storage.set_paths(updated)
        scan_service.run_add_one(updated, [new_dir])

    return {"ok": True, "path": new_dir, "is_default": not raw}


# ── filesystem / library browse ───────────────────────────────────────────────

@app.get("/api/fs/browse")
def browse_fs(path: str = ""):
    """Return subdirectories of the given path for the filesystem picker."""
    root = Path(path) if path else Path.home()
    if not root.exists() or not root.is_dir():
        raise HTTPException(404, "Path not found or not a directory")

    entries = []
    try:
        for item in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if item.is_dir():
                entries.append({"name": item.name, "path": str(item)})
    except PermissionError:
        pass

    parent = str(root.parent) if root.parent != root else None
    return {"path": str(root), "parent": parent, "entries": entries}


@app.get("/api/browse")
def browse_library(path: str = ""):
    """File-explorer browse of the video library (folders + video files only)."""
    now = time.monotonic()
    cached = _browse_cache.get(path)
    if cached and (now - cached[0]) < _BROWSE_TTL:
        return cached[1]

    configured     = _active_paths()
    configured_set = set(configured)

    # Build O(1) lookup sets from a single all_videos() snapshot.
    # vid_dirs_direct: immediate parent of each video (for _has_direct_videos).
    # vid_dirs_all:    every ancestor of each video (for _has_videos depth check).
    all_vids = scanner.all_videos()
    vid_dirs_direct: set[str] = set()
    vid_dirs_all:    set[str] = set()
    for v in all_vids:
        p = Path(v["path"]).parent
        vid_dirs_direct.add(str(p))
        # Walk ancestors; stop early once we hit a path already recorded.
        while str(p) not in vid_dirs_all:
            vid_dirs_all.add(str(p))
            parent = p.parent
            if parent == p:
                break
            p = parent

    def _has_videos(folder: Path) -> bool:
        return str(folder) in vid_dirs_all

    def _has_direct_videos(folder: Path) -> bool:
        return str(folder) in vid_dirs_direct

    if not path:
        entries = [
            {"type": "folder", "name": Path(p).name or p, "path": p, "is_root": True,
             "has_videos": _has_direct_videos(Path(p))}
            for p in configured
            if Path(p).is_dir() and _has_videos(Path(p))
        ]
        result = {"path": "", "parent": None, "entries": entries}
        _browse_cache[path] = (now, result)
        return result

    root = Path(path)
    if not root.exists() or not root.is_dir():
        raise HTTPException(404, "Path not found or not a directory")

    def _under_root(p: Path) -> bool:
        if str(p) in configured_set:
            return True
        for r in configured_set:
            try:
                p.relative_to(r)
                return True
            except ValueError:
                pass
        return False

    if not _under_root(root):
        raise HTTPException(403, "Path is outside registered library paths")

    library_root = next(
        (r for r in configured_set if str(root) == r or str(root).startswith(r + os.sep)),
        str(root),
    )
    parent = "" if str(root) in configured_set else str(root.parent)

    entries = []
    try:
        for item in root.iterdir():
            if item.is_dir():
                if _has_videos(item):
                    try:
                        folder_mtime = item.stat().st_mtime
                    except OSError:
                        folder_mtime = 0
                    entries.append({"type": "folder", "name": item.name,
                                    "path": str(item), "mtime": folder_mtime,
                                    "has_videos": _has_direct_videos(item)})
            elif item.is_file() and item.suffix.lower() in scanner.VIDEO_EXTENSIONS:
                vid_id = scanner.file_to_id(str(item))
                video  = scanner.by_id(vid_id)
                if video:
                    entries.append({"type": "video", **video})
                else:
                    try:
                        stat = item.stat()
                    except OSError:
                        continue
                    if not scanner.is_real_video(item, stat.st_size):
                        continue
                    entries.append({
                        "type":      "video",
                        "id":        vid_id,
                        "name":      item.name,
                        "filename":  item.name,
                        "path":      str(item),
                        "title":     scanner.file_to_title(item.stem),
                        "extension": item.suffix.lstrip(".").lower(),
                        "size_mb":   round(stat.st_size / (1024 * 1024), 1),
                        "mtime":     stat.st_mtime,
                        "duration":  None,
                        "category":  "",
                    })
    except PermissionError:
        pass

    folder_entries = sorted(
        [e for e in entries if e["type"] == "folder"],
        key=lambda e: e.get("name", "").lower(),
    )
    video_entries = sorted(
        [e for e in entries if e["type"] == "video"],
        key=lambda e: (e.get("title") or e.get("filename") or e.get("name") or "").lower(),
    )
    result = {"path": str(root), "parent": parent, "library_root": library_root,
              "entries": folder_entries + video_entries}
    _browse_cache[path] = (now, result)
    return result


@app.delete("/api/browse")
def delete_fs_entry(path: str = Query(..., min_length=1)):
    """Delete a file or folder from within the registered library paths.

    Scoped to the library: the target must live *inside* a configured path
    (a configured root path itself cannot be deleted here — that's a settings op).
    """
    configured     = _active_paths()
    configured_set = set(configured)

    target = Path(path)
    if not target.exists():
        raise HTTPException(404, "Path not found")

    # Resolve to defeat '..' / symlink escapes, then confirm it sits inside
    # (strictly below) a configured library root.
    try:
        resolved = target.resolve()
    except OSError:
        raise HTTPException(400, "Invalid path")

    if str(resolved) in configured_set:
        raise HTTPException(403, "Cannot delete a configured library root")

    inside = False
    for r in configured_set:
        try:
            resolved.relative_to(Path(r).resolve())
            inside = True
            break
        except (ValueError, OSError):
            continue
    if not inside:
        raise HTTPException(403, "Path is outside registered library paths")

    is_dir = resolved.is_dir()
    try:
        if is_dir:
            removed = scanner.remove_videos_under(str(resolved))
            shutil.rmtree(resolved)
        else:
            removed = 1 if scanner.remove_video_by_path(str(resolved)) else 0
            resolved.unlink()
    except OSError as exc:
        raise HTTPException(500, f"Delete failed: {exc}")

    metadata.save(scanner.get_db(), _active_paths())

    return {"ok": True, "deleted": str(resolved),
            "type": "folder" if is_dir else "file", "videos_removed": removed}


# ── videos ────────────────────────────────────────────────────────────────────

@app.get("/api/categories")
def list_categories():
    global _categories_cache
    now = time.monotonic()
    with _categories_lock:
        if _categories_cache and (now - _categories_cache[0]) < _CATEGORIES_TTL:
            return _categories_cache[1]
        result = {"categories": scanner.categories()}
        _categories_cache = (now, result)
        return result


@app.get("/api/playlists")
def list_playlists():
    global _playlist_cache
    now = time.monotonic()
    with _playlist_lock:
        if _playlist_cache and (now - _playlist_cache[0]) < _PLAYLIST_TTL:
            return _playlist_cache[1]
        # Hold the lock during compute — prevents concurrent cache misses from
        # all running the expensive detect() fan-out simultaneously (stampede).
        from collections import defaultdict
        active_set = set(_active_paths())
        by_dir: dict[str, list] = defaultdict(list)
        all_vids = scanner.all_videos()
        for v in all_vids:
            by_dir[str(Path(v["path"]).parent)].append(v)
        raw: list[dict] = []
        for dir_path, dir_vids in by_dir.items():
            # Only use folder-name fallback for subdirectories, not root library paths
            folder_name = None if dir_path in active_set else Path(dir_path).name
            for entry in playlist_mod.detect(dir_vids, folder_name=folder_name):
                if entry["type"] == "playlist":
                    raw.append(entry)

        # Merge per-folder playlists that share the same normalised title.
        # This occurs when a series is split across sub-folders (e.g. season
        # folders): each folder's detect() produces its own entry — we want
        # one unified playlist containing all episodes.
        merge_groups: dict[str, list[dict]] = defaultdict(list)
        for pl in raw:
            merge_groups[playlist_mod.group_key(pl["title"])].append(pl)

        result: list[dict] = []
        multi_folder_keys: set[str] = set()
        for key, pls in merge_groups.items():
            if len(pls) == 1:
                result.append(pls[0])
            else:
                multi_folder_keys.add(key)
                merged_vids: list[dict] = []
                for pl in pls:
                    merged_vids.extend(pl["videos"])
                merged_vids.sort(
                    key=lambda v: playlist_mod._sort_key(
                        Path(v.get("filename") or v.get("name") or "").stem
                    )
                )
                best = max(pls, key=lambda p: p["video_count"])
                result.append({**best, "videos": merged_vids, "video_count": len(merged_vids)})

        result.sort(key=lambda p: p.get("title", p.get("name", "")).lower())

        ner = playlist_mod.detect_cross_folder(all_vids)
        # NER surfaces cross-folder series not already caught by per-folder detection.
        # When per-folder merging already produced a unified playlist for a title,
        # suppress the NER duplicate so the user sees only one tile.
        if multi_folder_keys:
            ner = [p for p in ner if playlist_mod.group_key(p["title"]) not in multi_folder_keys]

        response = {"playlists": result, "ner_playlists": ner}
        _playlist_cache = (time.monotonic(), response)
        return response


# ── user playlists ─────────────────────────────────────────────────────────────

def _hydrate_user_playlist(pl: dict) -> dict:
    """Resolve video_ids to full video dicts; drop missing ones."""
    videos = [v for vid in pl["video_ids"] if (v := scanner.by_id(vid)) is not None]
    thumb  = videos[0]["id"] if videos else None
    return {
        "id":           pl["id"],
        "title":        pl["title"],
        "type":         "user",
        "video_count":  len(videos),
        "thumbnail_id": thumb,
        "videos":       videos,
        "created_at":   pl.get("created_at"),
        "updated_at":   pl.get("updated_at"),
    }


class UserPlaylistCreate(BaseModel):
    title: str

class UserPlaylistUpdate(BaseModel):
    title: str

class UserPlaylistVideos(BaseModel):
    video_ids: list[str]


@app.get("/api/user-playlists")
def list_user_playlists():
    return {"playlists": [_hydrate_user_playlist(p) for p in user_pl_store.get_all()]}


@app.get("/api/user-playlists/{playlist_id}")
def get_user_playlist(playlist_id: str):
    pl = user_pl_store.get_by_id(playlist_id)
    if pl is None:
        raise HTTPException(404, "Playlist not found")
    return _hydrate_user_playlist(pl)


@app.post("/api/user-playlists", status_code=201)
def create_user_playlist(body: UserPlaylistCreate):
    pl = user_pl_store.create(body.title.strip() or "Untitled Playlist")
    return _hydrate_user_playlist(pl)


@app.put("/api/user-playlists/{playlist_id}")
def update_user_playlist(playlist_id: str, body: UserPlaylistUpdate):
    pl = user_pl_store.update_title(playlist_id, body.title.strip() or "Untitled Playlist")
    if pl is None:
        raise HTTPException(404, "Playlist not found")
    return _hydrate_user_playlist(pl)


@app.delete("/api/user-playlists/{playlist_id}")
def delete_user_playlist(playlist_id: str):
    if not user_pl_store.delete(playlist_id):
        raise HTTPException(404, "Playlist not found")
    return {"ok": True}


@app.post("/api/user-playlists/{playlist_id}/videos")
def add_videos_to_playlist(playlist_id: str, body: UserPlaylistVideos):
    pl = user_pl_store.add_videos(playlist_id, body.video_ids)
    if pl is None:
        raise HTTPException(404, "Playlist not found")
    return _hydrate_user_playlist(pl)


@app.delete("/api/user-playlists/{playlist_id}/videos/{video_id}")
def remove_video_from_playlist(playlist_id: str, video_id: str):
    pl = user_pl_store.remove_video(playlist_id, video_id)
    if pl is None:
        raise HTTPException(404, "Playlist not found")
    return _hydrate_user_playlist(pl)


@app.put("/api/user-playlists/{playlist_id}/videos")
def reorder_playlist_videos(playlist_id: str, body: UserPlaylistVideos):
    pl = user_pl_store.reorder(playlist_id, body.video_ids)
    if pl is None:
        raise HTTPException(404, "Playlist not found")
    return _hydrate_user_playlist(pl)


@app.get("/api/videos")
def list_videos(
    category: str | None = None,
    limit: int = Query(default=24, le=10000),
    offset: int = Query(default=0, ge=0),
):
    now = time.time()
    with _videos_lock:
        cached = _videos_cache.get(category)
        if cached and (now - cached[0]) < _VIDEOS_TTL:
            videos = cached[1]
        else:
            videos = scanner.by_category(category) if category else scanner.all_videos()
            videos = sorted(videos, key=lambda v: v.get("mtime", 0), reverse=True)
            _videos_cache[category] = (now, videos)
    return {"total": len(videos), "offset": offset, "limit": limit,
            "videos": videos[offset: offset + limit]}


@app.get("/api/videos/featured")
def featured():
    global _featured_cache
    now = time.time()
    with _featured_lock:
        if _featured_cache and (now - _featured_cache[0]) < _FEATURED_TTL:
            videos = _featured_cache[1]
        else:
            videos = sorted(scanner.all_videos(), key=lambda v: v.get("mtime", 0), reverse=True)[:8]
            _featured_cache = (now, videos)
    return JSONResponse({"videos": videos},
                        headers={"Cache-Control": f"public, max-age={int(_FEATURED_TTL)}"})


@app.get("/api/videos/search")
def search_videos(q: str = Query(..., min_length=1)):
    now = time.monotonic()
    q_key = q.lower().strip()
    with _search_lock:
        cached = _search_cache.get(q_key)
        if cached and (now - cached[0]) < _SEARCH_TTL:
            results = cached[1]
        else:
            results = scanner.search(q_key)
            if len(_search_cache) >= 50:
                _search_cache.clear()
            _search_cache[q_key] = (now, results)
    return {"query": q, "total": len(results), "videos": results}


@app.get("/api/videos/{video_id}")
def get_video(video_id: str):
    video = scanner.by_id(video_id)
    if not video:
        raise HTTPException(404, "Video not found")
    dur   = scanner.load_duration(video_id)
    video = {**video, "duration": dur}
    related_pool = [v for v in scanner.by_category(video["category"]) if v["id"] != video_id]
    # Fill up to 6 from other categories if the same category is thin.
    if len(related_pool) < 6:
        seen = {video_id} | {v["id"] for v in related_pool}
        others = [v for v in scanner.all_videos() if v["id"] not in seen]
        related_pool += random.sample(others, min(6 - len(related_pool), len(others)))
    related = random.sample(related_pool, min(6, len(related_pool)))
    return JSONResponse({"video": video, "related": related},
                        headers={"Cache-Control": "public, max-age=30"})


@app.get("/api/videos/{video_id}/download")
def download_video(video_id: str):
    """Serve the original video file as a browser download (Content-Disposition: attachment)."""
    from urllib.parse import quote as _quote
    video = scanner.by_id(video_id)
    if not video:
        raise HTTPException(404, "Video not found")
    path = Path(video["path"])
    if not path.is_file():
        raise HTTPException(404, "File not found on disk")
    filename = path.name
    mime = scanner.MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")
    # RFC 5987: ASCII fallback + UTF-8 percent-encoded name for non-ASCII filenames.
    ascii_name = filename.encode("ascii", "replace").decode("ascii").replace("?", "_")
    encoded_name = _quote(filename, encoding="utf-8")
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded_name}"
    return FileResponse(
        str(path),
        media_type=mime,
        headers={
            "Content-Disposition": disposition,
            "Cache-Control": "no-store",
        },
    )


# ── thumbnails ────────────────────────────────────────────────────────────────

@app.get("/api/thumbnail/{video_id}")
def get_thumbnail(video_id: str, regen: bool = False):
    video = scanner.by_id(video_id)
    if not video:
        raise HTTPException(404, "Video not found")

    cache_path = thumbnails.THUMB_DIR / f"{video_id}.jpg"

    if regen and cache_path.exists():
        cache_path.unlink()

    if cache_path.exists():
        return FileResponse(
            str(cache_path),
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=604800"},
        )

    # Not cached yet — generate in background and return placeholder immediately.
    # Use no-store so the browser retries next time and picks up the real thumbnail.
    thumbnails.extract_bg(video_id, video["path"], cache_path)
    resp = _svg_placeholder(video["title"], video_id)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.delete("/api/thumbnail-cache")
def clear_thumbnail_cache():
    """Delete all cached thumbnails so they are regenerated on next request."""
    deleted = sum(1 for f in thumbnails.THUMB_DIR.glob("*.jpg") if (f.unlink() or True))
    return {"deleted": deleted}


# ── video streaming ───────────────────────────────────────────────────────────

@app.get("/api/stream/{video_id}")
async def stream_video(video_id: str, request: Request):
    video = scanner.by_id(video_id)
    if not video:
        raise HTTPException(404, "Video not found")

    file_path = video["path"]
    if not os.path.isfile(file_path):
        raise HTTPException(404, "File missing from disk")

    file_size   = os.path.getsize(file_path)
    mime        = video["mime_type"]
    range_header = request.headers.get("range")

    if not range_header:
        return FileResponse(
            file_path,
            media_type=mime,
            headers={"Accept-Ranges": "bytes", "Content-Length": str(file_size)},
        )

    start, end = _parse_range(range_header, file_size)
    chunk_len  = end - start + 1

    async def _stream():
        with open(file_path, "rb") as f:
            f.seek(start)
            remaining = chunk_len
            while remaining > 0:
                data = f.read(min(65536, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(
        _stream(),
        status_code=206,
        media_type=mime,
        headers={
            "Content-Range":  f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges":  "bytes",
            "Content-Length": str(chunk_len),
        },
    )


# ── universal playback: probe + on-demand HLS transcode ─────────────────────────

@app.get("/api/stream/{video_id}/info")
async def stream_info(video_id: str):
    """Probe the file and decide direct-play vs HLS transcode (+track/sub lists)."""
    try:
        info = await run_in_threadpool(transcode.probe, video_id)
        # Pre-transcode a full read-ahead buffer's worth of segments in the
        # background so they're cached before hls.js starts fetching — lets the
        # browser fill its forward buffer from cache hits instead of waiting on
        # a realtime transcode per fragment.
        if info.get("mode") == "hls":
            transcode.warm_up(video_id, info.get("default_variant", "a0-snone"))
        return info
    except FileNotFoundError:
        raise HTTPException(404, "Video not found")
    except Exception as exc:
        raise HTTPException(500, f"probe failed: {exc}")


@app.get("/api/stream/{video_id}/hls/{variant}/index.m3u8")
async def hls_playlist(video_id: str, variant: str):
    if not scanner.by_id(video_id):
        raise HTTPException(404, "Video not found")
    try:
        transcode.parse_variant(variant)
    except ValueError:
        raise HTTPException(400, "Bad variant")
    body = await run_in_threadpool(transcode.playlist, video_id, variant)
    return Response(
        body,
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": "public, max-age=600"},
    )


@app.get("/api/stream/{video_id}/hls/{variant}/seg{n}.ts")
async def hls_segment(video_id: str, variant: str, n: int):
    try:
        path = await run_in_threadpool(transcode.ensure_segment, video_id, variant, n)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Not found")
    except Exception as exc:
        raise HTTPException(500, f"transcode failed: {exc}")
    return FileResponse(str(path), media_type="video/mp2t",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/api/stream/{video_id}/subs/{sub_idx}.vtt")
async def hls_subtitle(video_id: str, sub_idx: int):
    try:
        path = await run_in_threadpool(transcode.webvtt, video_id, sub_idx)
    except FileNotFoundError:
        raise HTTPException(404, "Not found")
    except Exception as exc:
        raise HTTPException(500, f"subtitle failed: {exc}")
    return FileResponse(str(path), media_type="text/vtt",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/api/stream/{video_id}/ext-subs/{n}.vtt")
async def external_subtitle(video_id: str, n: int):
    try:
        path = await run_in_threadpool(transcode.external_webvtt, video_id, n)
    except FileNotFoundError:
        raise HTTPException(404, "Not found")
    except Exception as exc:
        raise HTTPException(500, f"external subtitle failed: {exc}")
    return FileResponse(str(path), media_type="text/vtt",
                        headers={"Cache-Control": "public, max-age=3600"})


@app.delete("/api/transcode-cache")
def clear_transcode_cache():
    """Delete all cached transcode segments/sidecars so they regenerate."""
    return {"deleted": transcode.clear_all()}


# ── profiles ──────────────────────────────────────────────────────────────────

_PROFILE_COOKIE = "vk_profile"


class CreateProfileBody(BaseModel):
    name: str
    color: str = "#7c3aed"
    avatar: str = "🎬"


@app.get("/api/profiles/active")
def get_active_profile(vk_profile: str | None = Cookie(default=None)):
    if not vk_profile:
        return {"profile": None}
    return {"profile": profile_store.get_by_id(vk_profile)}


@app.get("/api/profiles")
def list_profiles():
    return {"profiles": profile_store.get_all()}


@app.post("/api/profiles")
def create_profile(body: CreateProfileBody, response: Response):
    p = profile_store.create(body.name, body.color, body.avatar)
    response.set_cookie(_PROFILE_COOKIE, p["id"], max_age=365 * 24 * 3600,
                        samesite="lax", httponly=False, path="/")
    return p


@app.post("/api/profiles/{profile_id}/select")
def select_profile(profile_id: str, response: Response):
    if not profile_store.get_by_id(profile_id):
        raise HTTPException(404, "Profile not found")
    response.set_cookie(_PROFILE_COOKIE, profile_id, max_age=365 * 24 * 3600,
                        samesite="lax", httponly=False, path="/")
    return {"selected": profile_id}


@app.delete("/api/profiles/{profile_id}")
def delete_profile(profile_id: str, response: Response,
                   vk_profile: str | None = Cookie(default=None)):
    if not profile_store.delete(profile_id):
        raise HTTPException(404, "Profile not found")
    if vk_profile == profile_id:
        response.delete_cookie(_PROFILE_COOKIE, path="/")
    return {"ok": True}


# ── progress ──────────────────────────────────────────────────────────────────

class ProgressBody(BaseModel):
    position: float
    duration: float


@app.get("/api/progress/all")
def get_all_progress(vk_profile: str | None = Cookie(default=None)):
    if not vk_profile:
        return {"progress": {}}
    return {"progress": profile_store.get_all_progress(vk_profile)}


@app.get("/api/progress/{video_id}")
def get_progress(video_id: str, vk_profile: str | None = Cookie(default=None)):
    if not vk_profile:
        return {"progress": None, "in_watchlist": False}
    wl = profile_store.get_watchlist(vk_profile)
    return {
        "progress":     profile_store.get_progress(vk_profile, video_id),
        "in_watchlist": video_id in wl,
    }


@app.post("/api/progress/{video_id}")
def save_progress(video_id: str, body: ProgressBody,
                  vk_profile: str | None = Cookie(default=None)):
    if not vk_profile:
        raise HTTPException(401, "No active profile")
    try:
        entry = profile_store.save_progress(vk_profile, video_id, body.position, body.duration)
    except ValueError:
        raise HTTPException(404, "Profile not found")
    return {"progress": entry}


@app.delete("/api/progress/{video_id}")
def delete_progress(video_id: str, vk_profile: str | None = Cookie(default=None)):
    if not vk_profile:
        raise HTTPException(401, "No active profile")
    profile_store.delete_progress(vk_profile, video_id)
    return {"ok": True}


@app.delete("/api/continue-watching/{video_id}")
def dismiss_from_cw(video_id: str, vk_profile: str | None = Cookie(default=None)):
    """Hide a video from Continue Watching without erasing its progress."""
    if not vk_profile:
        raise HTTPException(401, "No active profile")
    profile_store.hide_from_cw(vk_profile, video_id)
    return {"ok": True}


@app.get("/api/continue-watching")
def continue_watching(vk_profile: str | None = Cookie(default=None)):
    if not vk_profile:
        return {"items": []}
    items  = profile_store.get_continue_watching(vk_profile)
    result = []
    for item in items[:20]:
        video = scanner.by_id(item["video_id"])
        if video:
            progress = {k: v for k, v in item.items() if k != "video_id"}
            result.append({**video, "progress": progress})
    return JSONResponse({"items": result},
                        headers={"Cache-Control": "private, max-age=10",
                                 "Vary": "Cookie"})


# ── watchlist ─────────────────────────────────────────────────────────────────

@app.get("/api/watchlist")
def get_watchlist(vk_profile: str | None = Cookie(default=None)):
    if not vk_profile:
        return {"videos": []}
    video_ids = profile_store.get_watchlist(vk_profile)
    videos = [v for vid in reversed(video_ids) if (v := scanner.by_id(vid))]
    return {"videos": videos}


@app.post("/api/watchlist/{video_id}")
def add_to_watchlist(video_id: str, vk_profile: str | None = Cookie(default=None)):
    if not vk_profile:
        raise HTTPException(401, "No active profile")
    profile_store.add_to_watchlist(vk_profile, video_id)
    return {"ok": True}


@app.delete("/api/watchlist/{video_id}")
def remove_from_watchlist(video_id: str, vk_profile: str | None = Cookie(default=None)):
    if not vk_profile:
        raise HTTPException(401, "No active profile")
    profile_store.remove_from_watchlist(vk_profile, video_id)
    return {"ok": True}


# ── downloads ─────────────────────────────────────────────────────────────────

class DownloadBody(BaseModel):
    url: str
    save_path: str = ""


def _split_links(raw: str) -> list[str]:
    """Split a blob of links on newline / comma / semicolon, trimmed & de-duped."""
    out, seen = [], set()
    for part in re.split(r"[\n,;]+", raw or ""):
        u = part.strip()
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


@app.post("/api/downloads")
def add_download(body: DownloadBody):
    links = _split_links(body.url)
    if not links:
        raise HTTPException(400, "URL is required")

    items = []
    for u in links:
        low = u.lower()
        # Route HTTP/HTTPS/FTP/Metalink through aria2 for multi-connection speed.
        # Torrents and magnets also go through aria2 (via /api/downloads/torrent).
        # Plain non-URL paths fall back to the direct downloader.
        if (low.startswith(("http://", "https://", "ftp://"))
                or low.endswith((".metalink", ".meta4"))):
            items.append(torrent_downloader.add(u, body.save_path))
        else:
            items.append(downloader.add(u, body.save_path))

    dl_dir = str(downloader.downloads_dir())
    current_paths = storage.get_paths() or config.VIDEO_PATHS
    if dl_dir not in current_paths:
        new_paths = list(current_paths) + [dl_dir]
        storage.set_paths(new_paths)
        scan_service.run_add_one(new_paths, [dl_dir])

    return {"items": items, "added": len(items)}


@app.post("/api/downloads/youtube")
def add_youtube_download(body: DownloadBody):
    links = _split_links(body.url)
    if not links:
        raise HTTPException(400, "URL is required")

    valid, invalid = [], []
    for u in links:
        if "youtube.com" in u or "youtu.be" in u:
            valid.append(u)
        else:
            invalid.append(u)
    if not valid:
        raise HTTPException(400, "No valid YouTube links found")

    # Each link may be a single video or a playlist — the worker auto-detects.
    items = [yt_downloader.add(u, body.save_path) for u in valid]

    # Ensure downloads folder is in library paths (once)
    dl_dir = str(downloader.downloads_dir())
    current_paths = storage.get_paths() or config.VIDEO_PATHS
    if dl_dir not in current_paths:
        new_paths = list(current_paths) + [dl_dir]
        storage.set_paths(new_paths)
        scan_service.run_add_one(new_paths, [dl_dir])

    return {"items": items, "added": len(items), "skipped": invalid}


class TorrentBody(BaseModel):
    url: str
    save_path: str = ""


@app.post("/api/downloads/torrent")
def add_torrent_download(body: TorrentBody):
    url = body.url.strip()
    if not url:
        raise HTTPException(400, "URL is required")
    low = url.lower()
    if not (url.startswith("magnet:")
            or low.endswith(".torrent")
            or low.startswith(("http://", "https://", "ftp://"))
            or low.endswith((".metalink", ".meta4"))):
        raise HTTPException(400, "Must be a magnet URI, .torrent path, HTTP/FTP URL, or .metalink path")
    item = torrent_downloader.add(url, body.save_path)
    return item


@app.get("/api/downloads")
def list_downloads():
    combined = downloader.get_all() + yt_downloader.get_all() + torrent_downloader.get_all() + uploader.get_all()
    combined.sort(key=lambda d: d.get("added_at", ""), reverse=True)
    return {"downloads": combined}


@app.delete("/api/downloads/{item_id}")
def delete_download(item_id: str):
    if downloader.remove(item_id):
        return {"ok": True}
    if yt_downloader.remove(item_id):
        return {"ok": True}
    if torrent_downloader.remove(item_id):
        return {"ok": True}
    if uploader.remove(item_id):
        return {"ok": True}
    raise HTTPException(404, "Download not found")


@app.post("/api/downloads/{item_id}/retry")
def retry_download(item_id: str):
    if downloader.retry(item_id):
        return {"ok": True}
    if yt_downloader.retry(item_id):
        return {"ok": True}
    if torrent_downloader.retry(item_id):
        return {"ok": True}
    raise HTTPException(404, "Download not found or not in error state")


@app.post("/api/downloads/{item_id}/items/{sub_id}/retry")
def retry_sub_download(item_id: str, sub_id: str):
    if yt_downloader.retry_sub(item_id, sub_id):
        return {"ok": True}
    raise HTTPException(404, "Sub-item not found or not in error state")


@app.post("/api/downloads/{item_id}/renumber")
def renumber_playlist_download(item_id: str):
    result = yt_downloader.renumber_playlist(item_id)
    if "error" in result:
        raise HTTPException(404, result["error"])
    return result


# ── file uploads ──────────────────────────────────────────────────────────────

@app.get("/api/uploads/folders")
def list_upload_folders():
    """Return the downloads root and all subdirectories (up to 3 levels deep)."""
    base = uploader.downloads_dir()
    folders = []
    try:
        for p in sorted(base.rglob("*")):
            if p.is_dir():
                rel = p.relative_to(base)
                if len(rel.parts) <= 3:
                    folders.append(str(rel))
    except Exception:
        pass
    return {"root": str(base), "folders": folders}


class PrepareUploadFile(BaseModel):
    name: str
    size: int

class PrepareUploadBody(BaseModel):
    files: list[PrepareUploadFile]
    subfolder: str = ""

@app.post("/api/uploads/prepare")
def prepare_uploads(body: PrepareUploadBody):
    items = [uploader.prepare(f.name, f.size, body.subfolder) for f in body.files]
    return {"items": items}


@app.post("/api/uploads/{upload_id}")
async def handle_upload(upload_id: str, request: Request):
    item = uploader.start(upload_id)
    if not item:
        raise HTTPException(404, "Upload entry not found")

    dest_dir = uploader.downloads_dir()
    subfolder = (item.get("subfolder") or "").strip()
    if subfolder:
        candidate = (dest_dir / subfolder).resolve()
        # Path-traversal guard: must stay inside the downloads root
        if str(candidate).startswith(str(dest_dir.resolve())):
            dest_dir = candidate
            dest_dir.mkdir(parents=True, exist_ok=True)

    dest      = uploader.safe_dest(dest_dir, item["filename"])
    total     = item["size_total"]
    received  = 0
    start_t   = time.monotonic()

    try:
        with open(dest, "wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
                received += len(chunk)
                elapsed  = max(time.monotonic() - start_t, 0.001)
                speed    = int(received / elapsed)
                uploader.update_progress(upload_id, received, total, speed)

        uploader.finish(upload_id, str(dest))
        return {"ok": True, "filename": dest.name}
    except Exception as e:
        uploader.fail(upload_id, str(e))
        dest.unlink(missing_ok=True)
        raise HTTPException(500, str(e))


# ── static frontend (bundled SPA) ───────────────────────────────────────────────
#
# Mounted last so every /api route above is matched first. The catch-all returns
# index.html for any non-API, non-asset path so React Router deep links resolve.

if _SERVE_SPA:
    _assets_dir = FRONTEND_DIR / "assets"
    if _assets_dir.is_dir():
        class _ImmutableStaticFiles(StaticFiles):
            async def get_response(self, path: str, scope):  # type: ignore[override]
                resp = await super().get_response(path, scope)
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                return resp
        app.mount("/assets", _ImmutableStaticFiles(directory=str(_assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str):
        # Never let the SPA shadow the API surface.
        if full_path.startswith("api/"):
            raise HTTPException(404, "Not found")
        # Serve a real bundled file if it exists (favicon, manifest, etc.).
        candidate = FRONTEND_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_INDEX_HTML))


if __name__ == "__main__":
    import uvicorn

    if paths.is_frozen():
        # Frozen single-file build: no reload (needs an import string + source
        # tree), bind to loopback, and pop the browser once the server is up.
        import multiprocessing
        import sys
        import threading
        import webbrowser

        multiprocessing.freeze_support()

        # Remove _MEI* extraction dirs left behind by previous runs that did
        # not clean up (uvicorn sometimes calls os._exit(), which bypasses
        # PyInstaller's atexit cleanup).  Each orphaned dir is ~300 MB; they
        # accumulate in the tmpdir and cause the next run's extraction to fail.
        def _cleanup_stale_mei_dirs() -> None:
            import glob
            meipass = getattr(sys, "_MEIPASS", None)
            if not meipass:
                return
            base   = os.path.dirname(meipass)
            cutoff = time.time() - 3600  # older than 1 h → definitely stale
            for d in glob.glob(os.path.join(base, "_MEI*")):
                if not os.path.isdir(d):
                    continue
                if os.path.realpath(d) == os.path.realpath(meipass):
                    continue  # don't remove our own extraction dir
                try:
                    if os.path.getmtime(d) < cutoff:
                        shutil.rmtree(d, ignore_errors=True)
                        print(f"[localott] removed stale extraction dir {os.path.basename(d)}")
                except OSError:
                    pass

        _cleanup_stale_mei_dirs()

        # Windowed (no-console) builds have no stdout/stderr; sending print() or
        # uvicorn log records to a None stream raises. Redirect to a log file.
        if sys.stdout is None or sys.stderr is None:
            log_fh = open(paths.data_root() / "localott.log", "a", buffering=1, encoding="utf-8")
            sys.stdout = sys.stderr = log_fh

        url = f"{'https' if config.SSL_CERTFILE else 'http'}://127.0.0.1:{config.PORT}"
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
        print(f"[localott] Serving at {url}  (data in {paths.data_root()})")
        uvicorn.run(app, host=config.HOST, port=config.PORT,
                    ssl_certfile=config.SSL_CERTFILE or None,
                    ssl_keyfile=config.SSL_KEYFILE or None,
                    limit_concurrency=30, backlog=32, timeout_keep_alive=10)
    else:
        uvicorn.run("main:app", host=config.HOST, port=config.PORT, reload=True,
                    ssl_certfile=config.SSL_CERTFILE or None,
                    ssl_keyfile=config.SSL_KEYFILE or None)
