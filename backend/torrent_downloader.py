"""
Universal aria2c downloader — BitTorrent, HTTP, HTTPS, FTP and Metalink.

Supported inputs:
  • magnet:?xt=...     → BitTorrent via DHT/trackers
  • /path/to/file.torrent  → BitTorrent
  • http(s)://...      → HTTP/HTTPS  (up to 16 parallel connections)
  • ftp://...          → FTP
  • /path/to/file.metalink / .meta4 → Metalink

aria2c is launched as a local daemon on first use.
Progress is polled from the RPC endpoint every 2 seconds.
Requires: aria2c — install with `brew install aria2` or `apt install aria2`.
"""
import base64
import hashlib
import json
import scanner
import threading
import time
import uuid
import urllib.parse
import urllib.request
import urllib.error
import subprocess
from datetime import datetime
from pathlib import Path

from paths import bundled_bin, data_root
import storage

_STORE = data_root() / "data" / "downloads_torrent.json"


def _downloads_dir() -> Path:
    d = storage.download_dir() / "torrents"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _http_downloads_dir() -> Path:
    """Download dir for HTTP/FTP/Metalink — same root as other downloaders."""
    d = storage.download_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _classify_url(url: str) -> str:
    """Return 'torrent', 'metalink', 'ftp', or 'http'."""
    low = url.lower()
    if url.startswith("magnet:") or low.endswith(".torrent"):
        return "torrent"
    if low.endswith(".metalink") or low.endswith(".meta4"):
        return "metalink"
    if low.startswith("ftp://"):
        return "ftp"
    return "http"  # http:// and https://

_RPC_PORT = 6880
_RPC_URL = f"http://127.0.0.1:{_RPC_PORT}/jsonrpc"

# aria2c ships with NO built-in DHT bootstrap node, so a fresh start has an
# empty DHT routing table and magnets that rely on DHT never find peers.
# Seed DHT from well-known entry points and fall back to public trackers so
# magnets without (working) trackers can still locate peers.
_DHT_ENTRY_POINTS = [
    "router.bittorrent.com:6881",
    "dht.transmissionbt.com:6881",
    "router.utorrent.com:6881",
    "dht.libtorrent.org:25401",
]
_DEFAULT_TRACKERS = ",".join([
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.tracker.cl:1337/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://explodie.org:6969/announce",
    "udp://tracker.moeking.me:6969/announce",
])

_queue: list[dict] = []
_lock = threading.Lock()
_aria2_lock = threading.Lock()
_aria2_proc: subprocess.Popen | None = None
_poll_thread: threading.Thread | None = None
_poll_lock = threading.Lock()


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
        print(f"[torrent] save failed: {e}")


def _load() -> None:
    global _queue
    if not _STORE.exists():
        return
    try:
        data = json.loads(_STORE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return
        for item in data:
            if item.get("status") in ("downloading", "queued", "metadata"):
                item["status"] = "error"
                item["error"] = "Interrupted (server restarted)"
                item["gid"] = None
        _queue = data
    except Exception as e:
        print(f"[torrent] load failed: {e}")


_load()


# ── public API ────────────────────────────────────────────────────────────────

def add(url: str, save_path: str = "") -> dict:
    """Queue any aria2c-supported URL: magnet, .torrent, http(s), ftp, metalink."""
    kind = _classify_url(url)
    is_torrent = (kind == "torrent")
    item: dict = {
        "id":               "tr_" + str(uuid.uuid4())[:8],
        "source":           "torrent" if is_torrent else "aria2",
        "url":              url,
        "title":            _extract_title(url),
        "type":             kind,
        "save_path":        save_path,
        "status":           "queued",
        "progress":         0,
        "size_total":       0,
        "size_done":        0,
        "speed_bps":        0,
        "upload_speed_bps": 0,
        "seeds":            0,
        "peers":            0,
        "connections":      0,
        "eta_seconds":      None,
        "filename":         None,
        "files":            [],
        "error":            None,
        "added_at":         datetime.now().isoformat(),
        "completed_at":     None,
        "cancelled":        False,
        "gid":              None,
    }
    with _lock:
        _queue.append(item)
    _save()
    _ensure_poller()
    return item


def get_all() -> list[dict]:
    with _lock:
        return list(_queue)


def remove(item_id: str) -> bool:
    with _lock:
        for i, item in enumerate(_queue):
            if item["id"] == item_id:
                gid = item.get("gid")
                _queue.pop(i)
                break
        else:
            return False
    if gid:
        try:
            _rpc("aria2.forceRemove", [gid])
        except Exception:
            pass
    _save()
    return True


def retry(item_id: str) -> bool:
    with _lock:
        for item in _queue:
            if item["id"] == item_id and item.get("status") == "error":
                item.update(
                    status="queued",
                    error=None,
                    cancelled=False,
                    progress=0,
                    speed_bps=0,
                    upload_speed_bps=0,
                    seeds=0,
                    peers=0,
                    eta_seconds=None,
                    gid=None,
                    completed_at=None,
                )
                break
        else:
            return False
    _save()
    _ensure_poller()
    return True


def shutdown() -> None:
    """Terminate the aria2c daemon. Called on server shutdown."""
    global _aria2_proc
    with _aria2_lock:
        proc = _aria2_proc
        _aria2_proc = None
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


# ── aria2c RPC ────────────────────────────────────────────────────────────────

def _rpc(method: str, params: list | None = None):
    payload = json.dumps({
        "jsonrpc": "2.0",
        "id":      "vk",
        "method":  method,
        "params":  params or [],
    }).encode()
    req = urllib.request.Request(
        _RPC_URL, data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read())
    if "error" in data:
        raise RuntimeError(f"aria2c: {data['error'].get('message', data['error'])}")
    return data["result"]


def _find_aria2c() -> str | None:
    return bundled_bin("aria2c")


def _ensure_aria2c() -> bool:
    """Start aria2c daemon if not running. Returns True when RPC is ready."""
    global _aria2_proc

    with _aria2_lock:
        if _aria2_proc and _aria2_proc.poll() is None:
            # Already running — verify RPC is up
            try:
                _rpc("aria2.getVersion")
                return True
            except Exception:
                pass  # fell through: restart below

        aria2c = _find_aria2c()
        if not aria2c:
            return False

        downloads_dir = _downloads_dir()
        dht_file = data_root() / "data" / "dht.dat"
        dht_file.parent.mkdir(parents=True, exist_ok=True)

        _aria2_proc = subprocess.Popen(
            [
                aria2c,
                "--no-conf",
                "--enable-rpc=true",
                f"--rpc-listen-port={_RPC_PORT}",
                "--rpc-listen-all=false",
                f"--dir={downloads_dir}",
                "--seed-time=0",
                "--bt-save-metadata=true",
                "--daemon=false",
                "--quiet=true",
                "--allow-overwrite=true",
                "--auto-file-renaming=false",
                "--max-concurrent-downloads=5",
                # ── HTTP/FTP performance ───────────────────────────────────
                "--max-connection-per-server=16",  # parallel connections per HTTP server
                "--split=16",                      # split each file into up to 16 pieces
                "--min-split-size=1M",             # don't split files under 1 MB
                # ── BitTorrent peer discovery ──────────────────────────────
                "--file-allocation=none",
                "--enable-dht=true",
                "--enable-dht6=false",
                "--bt-enable-lpd=true",
                "--enable-peer-exchange=true",
                "--dht-entry-point=" + _DHT_ENTRY_POINTS[0],
                f"--dht-file-path={dht_file}",
                f"--bt-tracker={_DEFAULT_TRACKERS}",
                "--bt-max-peers=0",          # unlimited peers per torrent
                "--follow-torrent=true",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    # Wait up to 4 s for RPC to become available (outside _aria2_lock)
    for _ in range(40):
        time.sleep(0.1)
        try:
            _rpc("aria2.getVersion")
            print(f"[torrent] aria2c started (port {_RPC_PORT})")
            return True
        except Exception:
            pass

    print("[torrent] aria2c did not start in time")
    return False


def _submit_item(item: dict) -> None:
    """Add a queued item to aria2c and record its GID."""
    url      = item["url"]
    kind     = item.get("type", "torrent")
    save_path = (item.get("save_path") or "").strip()

    if save_path:
        base = storage.download_dir()
        candidate = (base / save_path).resolve()
        if str(candidate).startswith(str(base.resolve())):
            candidate.mkdir(parents=True, exist_ok=True)
            dest = str(candidate)
        else:
            dest = str(_downloads_dir() if kind == "torrent" else _http_downloads_dir())
    else:
        dest = str(_downloads_dir() if kind == "torrent" else _http_downloads_dir())

    opts: dict = {"dir": dest}
    if kind == "torrent":
        opts["seed-time"] = "0"

    try:
        if url.startswith("magnet:"):
            gid = _rpc("aria2.addUri", [[url], opts])
            initial_status = "metadata"
        elif kind == "torrent":
            path = Path(url)
            if not path.exists():
                raise FileNotFoundError(f"Torrent file not found: {path}")
            content = path.read_bytes()
            gid = _rpc("aria2.addTorrent", [base64.b64encode(content).decode(), [], opts])
            initial_status = "downloading"
        elif kind == "metalink":
            path = Path(url)
            if not path.exists():
                raise FileNotFoundError(f"Metalink file not found: {path}")
            content = path.read_bytes()
            gid = _rpc("aria2.addMetalink", [base64.b64encode(content).decode(), opts])
            initial_status = "downloading"
        else:  # http / ftp
            gid = _rpc("aria2.addUri", [[url], opts])
            initial_status = "downloading"

        with _lock:
            for i in _queue:
                if i["id"] == item["id"]:
                    i["gid"]    = gid
                    i["status"] = initial_status
                    break

    except Exception as e:
        with _lock:
            for i in _queue:
                if i["id"] == item["id"]:
                    i.update(status="error", error=str(e))
                    break
        _save()


def _apply_status(item_id: str, st: dict) -> bool:
    """Update queue item from an aria2c status dict. Returns True if terminal."""
    aria_st = st.get("status", "")
    total   = int(st.get("totalLength",       0))
    done    = int(st.get("completedLength",    0))
    speed   = int(st.get("downloadSpeed",      0))
    upload  = int(st.get("uploadSpeed",        0))
    seeds   = int(st.get("numSeeders",         0))
    conns   = int(st.get("connections",        0))
    eta     = int((total - done) / speed) if speed > 0 and total > done else None
    pct     = round(done / total * 100) if total > 0 else 0
    name    = ((st.get("bittorrent") or {}).get("info") or {}).get("name")
    # When a magnet's metadata download finishes, aria2c starts a *separate*
    # download (a new GID) for the actual file content.
    followed = st.get("followedBy") or []
    files   = [
        {"name": Path(f.get("path", "")).name,
         "path": f.get("path", ""),
         "size": int(f.get("length", 0)),
         "done": int(f.get("completedLength", 0))}
        for f in st.get("files", [])
    ]

    terminal = False
    completed_item = None

    with _lock:
        for item in _queue:
            if item["id"] != item_id:
                continue
            kind = item.get("type", "torrent")

            # For HTTP/FTP/Metalink, extract filename from files list once known
            if kind != "torrent" and files:
                first = files[0]["name"]
                if first and not item.get("filename"):
                    item["filename"] = first
                if first and (not item["title"] or item["title"] == item["url"]):
                    item["title"] = first

            if name and (item["title"] == item["url"] or item["status"] == "metadata"):
                item["title"] = name

            # Magnet metadata resolved → follow the spawned content GID
            if followed:
                item["gid"]      = followed[0]
                item["status"]   = "metadata"
                item["progress"] = 0
                break

            if aria_st == "active":
                item.update(
                    status="downloading",
                    size_total=total, size_done=done,
                    speed_bps=speed, upload_speed_bps=upload,
                    seeds=seeds, peers=conns, connections=conns,
                    eta_seconds=eta, progress=pct,
                    files=files,
                )
            elif aria_st in ("waiting", "paused"):
                if item["status"] not in ("metadata",):
                    item["status"] = "queued"
            elif aria_st == "complete":
                item.update(
                    status="done", progress=100,
                    size_done=total, speed_bps=0, upload_speed_bps=0,
                    eta_seconds=None, files=files,
                    completed_at=datetime.now().isoformat(),
                )
                if kind != "torrent":
                    completed_item = (item, files, kind)
                terminal = True
            elif aria_st == "error":
                item.update(
                    status="error", speed_bps=0,
                    error=st.get("errorMessage") or f"aria2c error {st.get('errorCode', '?')}",
                )
                terminal = True
            break

    # Register completed HTTP/FTP/Metalink files in the library (outside lock)
    if completed_item:
        _register_aria2_files(*completed_item)

    return terminal


def _register_aria2_files(item: dict, files: list[dict], kind: str) -> None:
    """Add completed HTTP/FTP/Metalink download files to the video library."""
    dest_dir = str(_http_downloads_dir())
    for f in files:
        path = f.get("path", "")
        if not path:
            continue
        try:
            if Path(path).exists():
                vid_id = hashlib.md5(path.encode()).hexdigest()
                item["video_id"] = vid_id
                scanner.add_video_file(path, dest_dir)
        except Exception as e:
            print(f"[aria2] register {path}: {e}")


# ── poll thread ───────────────────────────────────────────────────────────────

def _ensure_poller():
    global _poll_thread
    with _poll_lock:
        if _poll_thread and _poll_thread.is_alive():
            return
        _poll_thread = threading.Thread(target=_run_poll, daemon=True)
        _poll_thread.start()


def _run_poll():
    if not _ensure_aria2c():
        with _lock:
            for item in _queue:
                if item["status"] in ("queued", "metadata"):
                    item.update(
                        status="error",
                        error="aria2c not found. Install with: brew install aria2 (macOS) or apt install aria2 (Linux)",
                    )
        _save()
        return

    while True:
        # Submit any unsubmitted queued items
        with _lock:
            pending = [i for i in _queue if i["status"] == "queued" and not i.get("gid")]
        for item in pending:
            _submit_item(item)

        # Poll all non-terminal items that have a GID
        with _lock:
            active = [(i["id"], i["gid"]) for i in _queue
                      if i.get("gid") and i["status"] not in ("done", "error", "cancelled")]

        if not active and not pending:
            break  # nothing to watch — stop; will restart on next add/retry

        save_needed = False
        for item_id, gid in active:
            try:
                st = _rpc("aria2.tellStatus", [gid])
                terminal = _apply_status(item_id, st)
                if terminal:
                    save_needed = True
            except Exception as e:
                print(f"[torrent] poll {gid}: {e}")

        if save_needed:
            _save()

        time.sleep(2)

    _save()


# ── helpers ───────────────────────────────────────────────────────────────────

def _extract_title(url: str) -> str:
    """Best-effort human-readable title from any supported URL."""
    if url.startswith("magnet:"):
        qs = url.split("?", 1)[-1]
        params = dict(urllib.parse.parse_qsl(qs))
        if "dn" in params:
            return urllib.parse.unquote_plus(params["dn"])
        xt = params.get("xt", "")
        if "btih:" in xt:
            hash_ = xt.split("btih:")[-1][:12].upper()
            return f"Torrent {hash_}…"
    # For all other types (HTTP, FTP, .torrent file, .metalink) extract the
    # filename from the path component of the URL.
    path_part = url.split("?")[0].rstrip("/")
    name = path_part.split("/")[-1]
    if name:
        try:
            return urllib.parse.unquote_plus(name)
        except Exception:
            return name
    return url[:80]
