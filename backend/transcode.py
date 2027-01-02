"""
On-demand transcoding for universal video playback (Jellyfin-lite).

Two playback tiers, decided per file by probing codecs/container:

  * **direct**   – the browser can decode it as-is; the raw byte-range endpoint
                   in ``main.py`` serves the file untouched (zero CPU).
  * **hls**      – anything the browser can't decode (HEVC, VC-1, MPEG-2,
                   10-bit H.264, AC-3/E-AC-3/DTS audio, MKV/AVI/WMV/FLV/TS…).
                   A VOD HLS playlist is generated up front from the known
                   duration on a fixed grid, and each segment is transcoded to
                   H.264/AAC only when first requested, so startup and seeking
                   each transcode just the one segment they touch.

Audio-track and subtitle selection are encoded in the HLS *variant* (part of
the URL path, because relative segment URIs drop query strings):

  ``a{audio_idx}-snone``       default / selected audio track, no burned subs
  ``a{audio_idx}-sburn{idx}``  same audio, image subtitle ``idx`` burned in

Text subtitles are served as WebVTT sidecars instead (toggle, no reload).
"""

import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import weakref
from pathlib import Path

import paths
import scanner

# Use /run/localott (systemd RuntimeDirectory = tmpfs) when available so all
# segment writes happen in RAM instead of the SD card — eliminates the biggest
# I/O bottleneck on RPi 3B+.  Falls back to ~/.localott/data/transcode on
# plain runs or when the runtime dir hasn't been created by systemd.
_RUNTIME_TRANSCODE = Path("/run/localott/transcode")
TRANSCODE_DIR = (_RUNTIME_TRANSCODE if Path("/run/localott").is_dir()
                 else paths.data_root() / "data" / "transcode")
TRANSCODE_DIR.mkdir(parents=True, exist_ok=True)

SEG_SECONDS = 4
# Keep segment cache small on RPi 3B+ (1 GB RAM, tmpfs-backed transcode dir).
# 500 MB holds ~200 segments at 1080p — more than enough for one active stream.
_CACHE_CAP_BYTES = 500 * 1024 * 1024
_FF_TIMEOUT = 180               # per-segment ffmpeg wall-clock guard (s)
_PREFETCH_AHEAD = 5             # segments to warm up after each served segment

# Direct-play gates. Container is keyed off the real file extension because
# ffprobe reports both .mkv and .webm as "matroska,webm" and can't tell them
# apart — only the extension distinguishes a browser-safe WebM from an MKV.
_DIRECT_EXTS     = {"mp4", "m4v", "mov", "webm"}
_DIRECT_VCODECS  = {"h264", "vp8", "vp9", "av1"}
_DIRECT_8BIT_PIX = {"yuv420p", "yuvj420p"}
_DIRECT_ACODECS  = {"aac", "mp3", "opus", "vorbis"}

_IMAGE_SUBS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvdsub", "pgssub",
               "xsub", "dvb_subtitle", "dvbsub"}

_probe_cache: dict[str, dict] = {}
_probe_lock = threading.Lock()

# ext_subs are re-discovered at most once per minute — avoids a directory glob
# on every segment request (every 4s), which is expensive on an SD card.
_ext_subs_ts: dict[str, float] = {}
_EXT_SUBS_TTL = 60.0

# In-memory M3U8 playlist cache — the content only changes when the video
# duration changes, which never happens during active playback.
_m3u8_cache: dict[str, tuple[float, str]] = {}   # video_id → (monotonic_ts, body)
_m3u8_lock  = threading.Lock()
_M3U8_TTL   = 600.0   # 10 minutes

# ── probe cache disk persistence ─────────────────────────────────────────────
_PROBE_CACHE_FILE = paths.data_root() / "data" / "probe_cache.json"
# Bump this whenever _build_info() gains new fields so stale cache entries are discarded.
_PROBE_CACHE_VERSION = 2


def _load_probe_cache() -> None:
    """Load persisted probe results from disk into the in-memory cache."""
    try:
        if _PROBE_CACHE_FILE.exists():
            data = json.loads(_PROBE_CACHE_FILE.read_text())
            if isinstance(data, dict) and data.get("__version__") == _PROBE_CACHE_VERSION:
                entries = {k: v for k, v in data.items() if k != "__version__"}
                with _probe_lock:
                    _probe_cache.update(entries)
                print(f"[transcode] Loaded {len(entries)} probe entries from cache")
    except Exception as e:
        print(f"[transcode] Could not load probe cache: {e}")


_last_probe_save = 0.0


def _save_probe_cache_bg() -> None:
    """Write the current probe cache to disk in a background thread (debounced)."""
    global _last_probe_save
    now = time.monotonic()
    if now - _last_probe_save < 5.0:
        return
    _last_probe_save = now
    def _run():
        try:
            with _probe_lock:
                snapshot = dict(_probe_cache)
            snapshot["__version__"] = _PROBE_CACHE_VERSION
            tmp = _PROBE_CACHE_FILE.with_suffix(".tmp")
            _PROBE_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(snapshot, ensure_ascii=False))
            tmp.replace(_PROBE_CACHE_FILE)
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


_load_probe_cache()

_seg_locks: weakref.WeakValueDictionary[str, threading.Lock] = weakref.WeakValueDictionary()
_seg_locks_guard = threading.Lock()

# ── transcode concurrency ────────────────────────────────────────────────────
# Buffer-ahead only works if segments are produced FASTER than they play back.
# hls.js loads fragments serially, so if one 4s segment takes ≥4s to transcode
# the browser can never build a lead — every fetch arrives "just in time".
# We therefore let prefetch run several encodes in PARALLEL across cores to get
# ahead of the playhead, while the demand path (the segment the player is
# actively waiting for) keeps full-CPU priority.
_CPU = os.cpu_count() or 2
# Prefetch runs up to this many encodes at once. Reserve ~2 cores for the demand
# transcode + the server itself; floor of 1 so single-/dual-core boxes still work.
_PREFETCH_PARALLEL = max(1, _CPU - 2)
# Bound each prefetch encode's thread count so N parallel ones don't oversubscribe
# the CPU. Demand transcodes always use -threads 0 (all cores) for fastest response.
_PREFETCH_THREADS = max(1, _CPU // _PREFETCH_PARALLEL)

# Demand = the segment the player is blocked on; always 1 at full speed.
_ff_semaphore_demand   = threading.Semaphore(1)
# Prefetch = look-ahead; parallel so the read-ahead buffer fills fast.
_ff_semaphore_prefetch = threading.Semaphore(_PREFETCH_PARALLEL)

# RPi V4L2 M2M hardware encoder has a single buffer pool — only one ffmpeg
# process may use h264_v4l2m2m at a time.  Both demand and prefetch paths try
# a non-blocking acquire; if the HW is busy they fall back to libx264 directly
# instead of launching a doomed encode that fails with VIDIOC_REQBUFS.
_hw_enc_sem = threading.Semaphore(1)

_prefetch_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=_PREFETCH_PARALLEL, thread_name_prefix="pf-seg"
)
_prefetch_scheduled: set[str] = set()
_prefetch_guard = threading.Lock()

_VARIANT_RE = re.compile(r"^a(\d+)(?:-q(\d+))?-s(none|burn\d+)$")


# ── hardware acceleration selection (once at import, cross-platform) ─────────────
def _test_encoder(ff: str, enc: str) -> bool:
    """Return True if enc actually works on this machine (device accessible, etc.).

    Many systems list h264_v4l2m2m in ffmpeg's encoder list but the V4L2
    device (/dev/video10) isn't accessible — the encoder appears available but
    every encode fails at runtime.  This quick test encode catches that case
    before we commit to the encoder.
    """
    try:
        r = subprocess.run(
            [ff, "-nostdin", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "color=black:s=160x128:r=1",
             "-vf", "format=yuv420p",
             "-c:v", enc, "-b:v", "200k", "-frames:v", "1",
             "-f", "null", "-"],
            capture_output=True, timeout=15,
        )
        return r.returncode == 0
    except Exception:
        return False


def _select_encoder() -> tuple[str, bool]:
    """
    Pick the best available H.264 encoder for this OS.

    Returns ``(encoder_name, use_videotoolbox_decode)``. We only enable
    ``-hwaccel`` for VideoToolbox (reliable with ``-ss`` seeking); other HW
    encoders (NVENC/QSV/AMF) decode in software and encode in hardware, which
    is robust on every driver. ``libx264`` is the universal software fallback.

    Each hardware encoder candidate is verified with a test encode — being
    listed in ``ffmpeg -encoders`` doesn't mean the device is accessible
    (e.g. h264_v4l2m2m on RPi requires /dev/video10 and correct permissions).
    """
    ff = paths.bundled_bin("ffmpeg")
    if not ff:
        return ("libx264", False)
    try:
        r = subprocess.run([ff, "-hide_banner", "-encoders"],
                           capture_output=True, text=True, timeout=10)
        enc = r.stdout
    except Exception:
        return ("libx264", False)

    if sys.platform == "darwin" and "h264_videotoolbox" in enc:
        return ("h264_videotoolbox", True)
    for cand in ("h264_nvenc", "h264_qsv", "h264_amf", "h264_v4l2m2m"):   # NVIDIA / Intel / AMD / RPi
        if cand in enc:
            if _test_encoder(ff, cand):
                print(f"[transcode] Hardware encoder selected: {cand}")
                return (cand, False)
            print(f"[transcode] {cand} listed but test encode failed — skipping")
    print("[transcode] Using software encoder: libx264")
    return ("libx264", False)


_VENC, _VT_DECODE = _select_encoder()


# ── probing & direct/hls decision ───────────────────────────────────────────────
def _ffprobe_json(path: str) -> dict | None:
    ff = paths.bundled_bin("ffprobe")
    if not ff:
        return None
    try:
        r = subprocess.run(
            [ff, "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, text=True, timeout=30,
        )
        if r.returncode == 0:
            return json.loads(r.stdout)
    except Exception:
        pass
    return None


def _classify_sub(codec: str) -> str:
    return "image" if codec in _IMAGE_SUBS else "text"


def _build_info(video_id: str, path: str, ext: str) -> dict:
    raw = _ffprobe_json(path) or {}
    fmt = raw.get("format", {})
    container = fmt.get("format_name", "")
    try:
        duration = float(fmt.get("duration"))
    except (TypeError, ValueError):
        duration = None

    video = None
    audio: list[dict] = []
    subtitles: list[dict] = []
    a_idx = s_idx = 0

    for st in raw.get("streams", []):
        ctype = st.get("codec_type")
        tags = st.get("tags", {}) or {}
        disp = st.get("disposition", {}) or {}

        if ctype == "video":
            if disp.get("attached_pic"):       # cover art, not a real track
                continue
            if video is None:
                fps = None
                for rate_key in ("avg_frame_rate", "r_frame_rate"):
                    raw_rate = st.get(rate_key, "")
                    try:
                        num, den = raw_rate.split("/")
                        fps_val = float(num) / float(den)
                        if fps_val > 0:
                            fps = round(fps_val, 3)
                            break
                    except Exception:
                        pass
                video = {
                    "codec":   st.get("codec_name"),
                    "pix_fmt": st.get("pix_fmt"),
                    "width":   st.get("width"),
                    "height":  st.get("height"),
                    "fps":     fps,
                }
        elif ctype == "audio":
            audio.append({
                "index":    a_idx,
                "codec":    st.get("codec_name"),
                "language": tags.get("language"),
                "title":    tags.get("title"),
                "channels": st.get("channels"),
                "default":  bool(disp.get("default")),
            })
            a_idx += 1
        elif ctype == "subtitle":
            codec = st.get("codec_name", "")
            stype = _classify_sub(codec)
            sub = {
                "index":    s_idx,
                "codec":    codec,
                "type":     stype,
                "language": tags.get("language"),
                "title":    tags.get("title"),
            }
            if stype == "text":
                sub["vtt_url"] = f"/api/stream/{video_id}/subs/{s_idx}.vtt"
            else:
                sub["burn_only"] = True
                sub["burn_variant_tag"] = f"sburn{s_idx}"
            subtitles.append(sub)
            s_idx += 1

    ext = (ext or "").lower().lstrip(".")
    info = {
        "duration":   duration,
        "container":  container,
        "ext":        ext,
        "video":      video,
        "audio":      audio,
        "subtitles":  subtitles,
    }
    mode, reason = _decide(info)
    info["mode"] = mode
    info["reason"] = reason
    if mode == "hls":
        default_a = next((a["index"] for a in audio if a.get("default")),
                         audio[0]["index"] if audio else 0)
        info["default_variant"] = f"a{default_a}-snone"
        # Offer lower quality levels the user can select to reduce buffering.
        # Only list levels that are actually smaller than the source.
        src_h = (video or {}).get("height")
        steps = [h for h in (1080, 720, 480, 360) if src_h and h < src_h]
        info["qualities"] = [{"label": "Original", "height": None}] + [
            {"label": f"{h}p", "height": h} for h in steps
        ]
        # Mark when the video stream can be remuxed (copied) without re-encoding.
        # Applies when the video codec is H.264 8-bit — the only reason we're in HLS
        # mode is an incompatible container or audio track, not the video itself.
        # copy_video=True → ffmpeg will use -c:v copy for the "Original" quality
        # level, reducing per-segment time from seconds to milliseconds.
        vid = video or {}
        pix = vid.get("pix_fmt")
        info["copy_video"] = (
            vid.get("codec") == "h264"
            and (pix is None or pix in _DIRECT_8BIT_PIX)
        )
    return info


def _decide(info: dict) -> tuple[str, str]:
    ext = info.get("ext", "")
    if ext not in _DIRECT_EXTS:
        return "hls", f".{ext} container not browser-safe"
    v = info.get("video") or {}
    if not v:
        return "hls", "no decodable video stream"
    vcodec = v.get("codec")
    pix = v.get("pix_fmt")
    if vcodec not in _DIRECT_VCODECS:
        return "hls", f"{vcodec} video not browser-decodable"
    if vcodec == "h264" and pix and pix not in _DIRECT_8BIT_PIX:
        return "hls", f"h264 {pix} (not 8-bit) not browser-decodable"
    aud = info.get("audio") or []
    default_a = next((a for a in aud if a.get("default")), aud[0] if aud else None)
    if default_a and default_a.get("codec") not in _DIRECT_ACODECS:
        return "hls", f"{default_a.get('codec')} audio not browser-decodable"
    return "direct", "browser-compatible"


# ── External subtitle helpers ────────────────────────────────────────────────────

def _srt_to_vtt(srt_path: Path, vtt_path: Path) -> None:
    """Convert an SRT subtitle file to WebVTT (pure-Python, no ffmpeg)."""
    text = srt_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    out = ["WEBVTT", ""]
    i = 0
    while i < len(lines):
        # skip blank lines between cues
        if not lines[i].strip():
            i += 1
            continue
        # sequence number — discard
        if lines[i].strip().isdigit():
            i += 1
            if i >= len(lines):
                break
        # timecode line: replace SRT comma decimal separator with dot
        timecode = lines[i].strip().replace(",", ".")
        out.append(timecode)
        i += 1
        # cue text until blank line
        while i < len(lines) and lines[i].strip():
            out.append(lines[i])
            i += 1
        out.append("")
    vtt_path.parent.mkdir(parents=True, exist_ok=True)
    vtt_path.write_text("\n".join(out), encoding="utf-8")


def _find_external_subs(video_path: str, video_id: str, start_index: int) -> list:
    """Return subtitle descriptors for any .srt/.vtt files alongside the video."""
    p = Path(video_path)
    stem = p.stem
    parent = p.parent
    subs = []
    for ext in (".srt", ".vtt"):
        # exact match: video.srt
        candidate = parent / (stem + ext)
        if candidate.exists():
            subs.append(candidate)
        # language-tagged: video.en.srt, video.fr.srt, etc.
        for sibling in sorted(parent.glob(f"{stem}.*{ext}")):
            if sibling != candidate and sibling not in subs:
                subs.append(sibling)

    result = []
    for n, src in enumerate(subs):
        idx = start_index + n
        if src.suffix == ".srt":
            vtt_out = TRANSCODE_DIR / video_id / "ext-subs" / f"{n}.vtt"
            # Convert only if the vtt is missing or older than the source srt
            if not vtt_out.exists() or vtt_out.stat().st_mtime < src.stat().st_mtime:
                try:
                    _srt_to_vtt(src, vtt_out)
                except Exception:
                    continue  # skip unreadable srt
            vtt_url = f"/api/stream/{video_id}/ext-subs/{n}.vtt"
        else:
            # already a vtt — serve directly by converting to our cache dir copy
            vtt_out = TRANSCODE_DIR / video_id / "ext-subs" / f"{n}.vtt"
            if not vtt_out.exists() or vtt_out.stat().st_mtime < src.stat().st_mtime:
                try:
                    vtt_out.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(str(src), str(vtt_out))
                except Exception:
                    continue
            vtt_url = f"/api/stream/{video_id}/ext-subs/{n}.vtt"

        # Guess language from filename suffix (video.en.srt → "en")
        name_parts = src.stem.split(".")
        lang = name_parts[-1] if len(name_parts) > 1 and len(name_parts[-1]) <= 5 else None
        label = f"External – {lang.upper()}" if lang else "External"

        result.append({
            "index":    idx,
            "type":     "text",
            "codec":    "subrip",
            "language": lang,
            "title":    label,
            "default":  False,
            "forced":   False,
            "external": True,
            "ext_n":    n,
            "vtt_url":  vtt_url,
        })
    return result


def external_webvtt(video_id: str, n: int) -> Path:
    """Return the cached VTT path for external subtitle n (must already exist)."""
    out = TRANSCODE_DIR / video_id / "ext-subs" / f"{n}.vtt"
    if not out.exists():
        # Trigger re-discovery via probe which writes the cache
        probe(video_id)
    if not out.exists():
        raise FileNotFoundError(f"external subtitle {n} not found for {video_id}")
    return out


def probe(video_id: str) -> dict:
    """Probe + cache the playback decision for a video, keyed by (id, mtime)."""
    now = time.monotonic()
    video = scanner.by_id(video_id)
    if not video:
        raise FileNotFoundError("video not found")
    path = video["path"]
    # Use the mtime already stored in the scanner entry — avoids a stat syscall
    # on every cache-hit call (segment requests every 4s on active streams).
    # The scanner updates mtime on rescan and after pretranscode, so this stays
    # accurate. Fall back to os.path.getmtime only on cache miss.
    mtime = video.get("mtime", 0)

    with _probe_lock:
        cached = _probe_cache.get(video_id)
        cached_info = cached and cached.get("info", {})
        # Invalidate if mtime changed OR if the entry predates the qualities field.
        cache_hit = (cached and cached.get("mtime") == mtime
                     and (cached_info.get("mode") != "hls" or "qualities" in cached_info))
        if cache_hit:
            info = dict(cached_info)
            # Fast path: return immediately when ext_subs cache is still fresh.
            # Skips the directory glob (slow on SD card) on every segment request.
            if (now - _ext_subs_ts.get(video_id, 0)) < _EXT_SUBS_TTL:
                ext_subs = cached.get("ext_subs", [])
                if ext_subs:
                    info["subtitles"] = list(info.get("subtitles", [])) + ext_subs
                return info
        else:
            info = None

    if info is None:
        info = _build_info(video_id, path, video.get("extension", ""))

    # Discover (or re-discover after TTL) external .srt/.vtt files
    ext_subs = _find_external_subs(path, video_id, len(info.get("subtitles", [])))
    with _probe_lock:
        _probe_cache[video_id] = {"mtime": mtime, "info": info, "ext_subs": ext_subs}
        _ext_subs_ts[video_id] = now
    _save_probe_cache_bg()

    info = dict(info)
    if ext_subs:
        info["subtitles"] = list(info.get("subtitles", [])) + ext_subs
    return info


# ── HLS playlist ────────────────────────────────────────────────────────────────
def playlist(video_id: str, variant: str) -> str:
    """VOD media playlist on a fixed SEG_SECONDS grid from the known duration."""
    now = time.monotonic()
    with _m3u8_lock:
        cached = _m3u8_cache.get(video_id)
        if cached and (now - cached[0]) < _M3U8_TTL:
            return cached[1]

    dur = scanner.load_duration(video_id) or 0.0
    full = int(dur // SEG_SECONDS)
    rem = dur - full * SEG_SECONDS
    # Drop a negligible trailing sliver (< 0.5s) — transcoding it yields an empty
    # segment. Keep a meaningful remainder as a shorter final segment.
    durations = [float(SEG_SECONDS)] * full
    if rem >= 0.5:
        durations.append(rem)
    if not durations:                      # clips shorter than one segment
        durations = [dur if dur > 0 else float(SEG_SECONDS)]

    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{SEG_SECONDS}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:VOD",
    ]
    for i, seg_dur in enumerate(durations):
        lines.append(f"#EXTINF:{seg_dur:.6f},")
        lines.append(f"seg{i}.ts")
    lines.append("#EXT-X-ENDLIST")
    result = "\n".join(lines) + "\n"
    if dur > 0:
        with _m3u8_lock:
            _m3u8_cache[video_id] = (now, result)
    return result


# ── segment transcoding ─────────────────────────────────────────────────────────
def parse_variant(variant: str) -> tuple[int, int | None, int | None]:
    """Return (audio_idx, burn_sub_idx, target_height).
    target_height=None means encode at source resolution.
    Old format ``a{n}-s…`` (no -q) is accepted for cached-segment back-compat.
    """
    m = _VARIANT_RE.match(variant)
    if not m:
        raise ValueError(f"bad variant: {variant}")
    audio_idx    = int(m.group(1))
    target_height = int(m.group(2)) if m.group(2) else None
    s = m.group(3)
    burn = None if s == "none" else int(s[len("burn"):])
    return audio_idx, burn, target_height


def segment_path(video_id: str, variant: str, n: int) -> Path:
    return TRANSCODE_DIR / video_id / variant / f"seg{n}.ts"


def _seg_lock(key: str) -> threading.Lock:
    with _seg_locks_guard:
        lk = _seg_locks.get(key)
        if lk is None:
            lk = threading.Lock()
            _seg_locks[key] = lk
        return lk


def _touch(p: Path) -> None:
    try:
        os.utime(p, (time.time(), p.stat().st_mtime))
    except OSError:
        pass


def _bitrate_for(height: int | None) -> str:
    if not height:
        return "2M"
    if height <= 480:
        return "1500k"
    if height <= 720:
        return "3M"
    if height <= 1080:
        return "5M"
    return "8M"


def _bufsize_for(bv: str) -> str:
    """Double the target bitrate for the VBV buffer size."""
    if bv.endswith('M'):
        return f"{int(bv[:-1]) * 2}M"
    return f"{int(bv[:-1]) * 2}k"   # e.g. "1500k" → "3000k"


def _build_segment_cmd(ff: str, path: str, info: dict, n: int,
                       audio_idx: int, burn_sub: int | None, tmp: Path,
                       venc: str | None = None, threads: int = 0,
                       target_height: int | None = None,
                       copy_video: bool = False) -> list[str]:
    segstart = n * SEG_SECONDS
    src_height = (info.get("video") or {}).get("height")
    # Scale only when target is explicitly lower than the source.
    do_scale = target_height and src_height and target_height < src_height
    # Bitrate is based on the TRANSCODED height so a 480p encode uses 480p budget.
    bv = _bitrate_for(target_height if do_scale else src_height)

    bufsize = _bufsize_for(bv)
    enc = venc or _VENC   # caller can override the global encoder (e.g. libx264 fallback)
    # copy_video skips the video encode entirely (-c:v copy). Only valid when no
    # scale is requested — scaling requires a decode+encode cycle regardless.
    use_copy = copy_video and not do_scale and burn_sub is None

    cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", str(threads)]
    if use_copy:
        pass   # no decode flags needed — video bitstream is copied verbatim
    elif _VT_DECODE and not venc:   # don't add hwaccel when overriding to sw encoder
        cmd += ["-hwaccel", "videotoolbox"]
    elif do_scale:
        # The RPi 3B+ has no hardware-accelerated decode on this path, so the full
        # source frame is decoded in software before it can be shrunk — that decode,
        # not the encode, is the real cost of a downscale. Skipping the in-loop
        # deblocking filter roughly halves H.264 decode time on the Cortex-A53, and
        # the dropped deblock detail is resampled away by the downscale, so it is
        # visually free here.
        cmd += ["-skip_loop_filter", "all"]

    # -fflags +fastseek: allow the demuxer to skip deep index rebuilding on
    # seek (safe here because -ss before -i already does container-level seek).
    # -ss before -i = fast 0-based input seek; -t 6 captures exactly one segment.
    # -output_ts_offset shifts muxed timestamps so hls.js sees one continuous
    # timeline instead of each segment restarting at 0 (which causes stalls).
    #
    # h264_v4l2m2m (RPi hardware encoder) requires dimensions that are multiples
    # of 16. Many MKV rips have heights like 1076, 818, 1038, etc. which are not
    # 16-aligned and cause the hardware encoder to fail. We use a scale filter to
    # crop down to the nearest 16-aligned size (visually imperceptible change).
    need_align = (enc == "h264_v4l2m2m") and not use_copy
    # setpts=PTS-STARTPTS resets timestamps to 0 from the first decoded frame.
    # Without it, if ffmpeg's accurate_seek sets start_time to the keyframe PTS
    # (not the first output frame's PTS), the output timestamps are shifted by
    # the keyframe-to-segstart distance, causing the last frames of segment N to
    # overlap with the first frames of segment N+1 — manifesting as "end of
    # every segment repeating".
    _ALIGN = "scale=trunc(iw/16)*16:trunc(ih/16)*16,format=yuv420p,setpts=PTS-STARTPTS"
    # -16 makes width a multiple of 16 (required by h264_v4l2m2m) while
    # preserving aspect ratio. fast_bilinear is the cheapest swscale kernel —
    # on the Pi's NEON units it is markedly faster than the default bicubic, and
    # the slight quality loss is invisible once the frame is being shrunk anyway.
    _SCALE = f"scale=-16:{target_height}:flags=fast_bilinear,format=yuv420p,setpts=PTS-STARTPTS" if do_scale else None

    # -accurate_seek: explicitly force ffmpeg to decode-and-discard frames
    # between the nearest keyframe and segstart.  It is the default when
    # transcoding, but some ffmpeg builds on DietPi/RPi have it unreliable
    # for certain container+codec combinations, causing the keyframe-to-
    # segstart frames to leak into the output and appear as "end of previous
    # segment repeating at start of next segment".
    #
    # seg_t: trim every NON-final segment by half a frame. A full SEG_SECONDS
    # window is closed on both ends, so the frame whose PTS lands exactly on the
    # boundary (n+1)*SEG_SECONDS is emitted twice — as the last (encoder-flushed)
    # frame of segment n AND as the first (seek-point) frame of segment n+1 — so
    # it plays twice: the one-frame repeat seen as an overlapping flicker at
    # every boundary on on-demand-transcoded videos. Cutting half a frame early
    # hands that boundary frame solely to the next segment. It is imperceptible
    # and leaves no gap — the next segment resumes exactly one frame interval
    # later, which is normal cadence. The final segment is left untrimmed (no
    # successor to collide with, and we keep its last frame).
    fps      = (info.get("video") or {}).get("fps") or 24.0
    duration = info.get("duration") or 0.0
    is_final = duration > 0 and (segstart + SEG_SECONDS) >= duration
    seg_t    = SEG_SECONDS if is_final else SEG_SECONDS - 0.5 / fps
    cmd += ["-accurate_seek", "-ss", str(segstart), "-i", path, "-t", f"{seg_t:.6f}"]

    if use_copy:
        # Remux: copy video bitstream directly, no decode/encode — 10-50× faster.
        # burn_sub is excluded from use_copy above so subtitle overlay always
        # goes through the full encode path.
        cmd += ["-map", "0:v:0", "-map", f"0:a:{audio_idx}?",
                "-c:v", "copy"]
    elif burn_sub is not None:
        if do_scale:
            # Scale first, then burn subtitle on top.
            vf = f"[0:v:0]{_SCALE}[sv];[sv][0:s:{burn_sub}]overlay[vo]"
        elif need_align:
            vf = f"[0:v:0][0:s:{burn_sub}]overlay[_ov];[_ov]{_ALIGN}[vo]"
        else:
            vf = f"[0:v:0][0:s:{burn_sub}]overlay[_ov];[_ov]setpts=PTS-STARTPTS[vo]"
        cmd += ["-filter_complex", vf,
                "-map", "[vo]", "-map", f"0:a:{audio_idx}?"]
    else:
        cmd += ["-map", "0:v:0", "-map", f"0:a:{audio_idx}?"]
        if do_scale:
            cmd += ["-vf", _SCALE]
        elif need_align:
            cmd += ["-vf", _ALIGN]
        else:
            cmd += ["-vf", "setpts=PTS-STARTPTS"]

    if use_copy:
        pass   # no video encoder flags
    elif enc == "libx264":
        # GOP aligned to segment boundaries: one keyframe per segment, no extras.
        # Use actual fps from probe; fall back to 24 for unknown sources.
        fps = (info.get("video") or {}).get("fps") or 24.0
        gop = max(1, round(fps * SEG_SECONDS))
        # ipratio=1.0: IDR frames use the same QP as P-frames.
        # The default ipratio=1.4 makes IDR frames noticeably sharper than
        # P-frames; in per-segment independent encoding this causes a visible
        # quality flash at every segment boundary (flicker).
        cmd += ["-c:v", "libx264", "-preset", "superfast", "-crf", "23",
                "-tune", "zerolatency",
                "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
                "-x264opts", "ipratio=1.0:pbratio=1.0"]
    elif enc == "h264_v4l2m2m":
        # RPi V4L2 M2M hardware encoder: much faster than libx264.
        # GOP must match the segment duration exactly — one IDR per segment, none
        # inside it.  The old hardcoded -g 60 caused an extra IDR at frame 60
        # for 24-30fps content (every 2-2.5s), producing a mid-segment quality
        # flash on top of the boundary flash.
        # Tight bufsize (1s worth of bits) limits how many bits the encoder can
        # bank and dump into the IDR frame, reducing the boundary quality spike.
        fps = (info.get("video") or {}).get("fps") or 24.0
        gop = max(1, round(fps * SEG_SECONDS))
        cmd += ["-c:v", "h264_v4l2m2m", "-b:v", bv, "-maxrate", bv, "-bufsize", bv, "-g", str(gop)]
    else:
        cmd += ["-c:v", _VENC, "-profile:v", "high",
                "-b:v", bv, "-maxrate", bv, "-bufsize", bufsize]

    cmd += ([] if use_copy else ["-pix_fmt", "yuv420p"]) + [
            "-c:a", "aac", "-ac", "2", "-b:a", "128k",
            "-af", "aresample=async=1",
            "-output_ts_offset", str(segstart),
            "-muxdelay", "0", "-muxpreload", "0",
            "-f", "mpegts", str(tmp)]
    return cmd


def ensure_segment(video_id: str, variant: str, n: int) -> Path:
    """Return a cached segment, transcoding it on demand if missing."""
    video = scanner.by_id(video_id)
    if not video:
        raise FileNotFoundError("video not found")
    audio_idx, burn_sub, target_height = parse_variant(variant)

    out = segment_path(video_id, variant, n)
    if out.exists() and out.stat().st_size > 0:
        _touch(out)
        _trigger_prefetch(video_id, variant, n)
        return out

    key = f"{video_id}:{variant}:{n}"
    with _seg_lock(key):
        if out.exists() and out.stat().st_size > 0:   # produced while we waited
            _touch(out)
            _trigger_prefetch(video_id, variant, n)
            return out
        out.parent.mkdir(parents=True, exist_ok=True)
        info = probe(video_id)
        ff = paths.bundled_bin("ffmpeg")
        if not ff:
            raise RuntimeError("ffmpeg not available")
        copy_video = info.get("copy_video", False)
        tmp = out.parent / f"{out.name}.part"
        # Non-blocking HW acquire: if another encode already holds the V4L2 slot,
        # use libx264 directly — avoids a doomed attempt + retry cycle.
        hw_acquired = (_VENC == "h264_v4l2m2m") and _hw_enc_sem.acquire(blocking=False)
        effective_venc = None if hw_acquired else ("libx264" if _VENC == "h264_v4l2m2m" else None)
        cmd = _build_segment_cmd(ff, video["path"], info, n, audio_idx, burn_sub, tmp,
                                 target_height=target_height, copy_video=copy_video,
                                 venc=effective_venc)
        try:
            with _ff_semaphore_demand:
                r = subprocess.run(cmd, capture_output=True, timeout=_FF_TIMEOUT)
        finally:
            if hw_acquired:
                _hw_enc_sem.release()
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
            if tmp.exists():
                tmp.unlink()
            err = r.stderr.decode("utf-8", "ignore")[:500] if r.stderr else ""
            print(f"[transcode] ffmpeg failed {video_id} seg{n} rc={r.returncode}: {err}")
            if _VENC != "libx264" and not hw_acquired:
                # Already used libx264 above; nothing more to try.
                raise RuntimeError(f"ffmpeg segment failed: {err}")
            if _VENC != "libx264":
                print(f"[transcode] Retrying seg{n} with libx264 fallback")
                cmd2 = _build_segment_cmd(ff, video["path"], info, n,
                                          audio_idx, burn_sub, tmp, venc="libx264",
                                          target_height=target_height, copy_video=False)
                with _ff_semaphore_demand:
                    r2 = subprocess.run(cmd2, capture_output=True, timeout=_FF_TIMEOUT)
                if r2.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
                    os.replace(tmp, out)
                    _trigger_prefetch(video_id, variant, n)
                    return out
                if tmp.exists():
                    tmp.unlink()
                err2 = r2.stderr.decode("utf-8", "ignore")[:500] if r2.stderr else ""
                print(f"[transcode] libx264 fallback also failed rc={r2.returncode}: {err2}")
                raise RuntimeError(f"ffmpeg segment failed: {err2 or err}")
            raise RuntimeError(f"ffmpeg segment failed: {err}")
        os.replace(tmp, out)

    _trigger_prefetch(video_id, variant, n)
    return out


# ── look-ahead prefetch ──────────────────────────────────────────────────────────

def _trigger_prefetch(video_id: str, variant: str, n: int) -> None:
    """Schedule the next _PREFETCH_AHEAD segments for background transcoding.

    Called after every cache-hit or fresh transcode.  Prefetch workers do NOT
    recursively trigger further prefetch (only direct player requests do), so
    the look-ahead window stays bounded at _PREFETCH_AHEAD segments.
    """
    for ahead in range(1, _PREFETCH_AHEAD + 1):
        _schedule_prefetch(video_id, variant, n + ahead)


def _schedule_prefetch(video_id: str, variant: str, seg_n: int) -> None:
    """Enqueue a segment for background transcoding if not already cached/scheduled."""
    # Don't schedule beyond the last segment of this video.
    with _probe_lock:
        cached = _probe_cache.get(video_id)
    if cached:
        dur = cached["info"].get("duration") or 0
        if dur > 0 and seg_n > int(dur // SEG_SECONDS):
            return

    out = segment_path(video_id, variant, seg_n)
    if out.exists() and out.stat().st_size > 0:
        return  # already cached

    key = f"{video_id}:{variant}:{seg_n}"
    with _prefetch_guard:
        if key in _prefetch_scheduled:
            return  # already in the queue or in progress
        _prefetch_scheduled.add(key)

    _prefetch_executor.submit(_do_prefetch, video_id, variant, seg_n)


def _do_prefetch(video_id: str, variant: str, n: int) -> None:
    """Worker: transcode a segment silently; no recursive prefetch on completion."""
    key = f"{video_id}:{variant}:{n}"
    try:
        out = segment_path(video_id, variant, n)
        if out.exists() and out.stat().st_size > 0:
            return  # already cached by the time the worker ran

        # Acquire the per-segment lock and the prefetch semaphore so background
        # encodes stay within _PREFETCH_PARALLEL and never starve the demand path.
        with _seg_lock(key):
            if out.exists() and out.stat().st_size > 0:
                return
            video = scanner.by_id(video_id)
            if not video:
                return
            audio_idx, burn_sub, target_height = parse_variant(variant)
            out.parent.mkdir(parents=True, exist_ok=True)
            info = probe(video_id)
            ff = paths.bundled_bin("ffmpeg")
            if not ff:
                return
            copy_video = info.get("copy_video", False)
            tmp = out.parent / f"{out.name}.part"
            hw_acquired = (_VENC == "h264_v4l2m2m") and _hw_enc_sem.acquire(blocking=False)
            effective_venc = None if hw_acquired else ("libx264" if _VENC == "h264_v4l2m2m" else None)
            cmd = _build_segment_cmd(ff, video["path"], info, n, audio_idx,
                                     burn_sub, tmp, threads=_PREFETCH_THREADS,
                                     target_height=target_height, copy_video=copy_video,
                                     venc=effective_venc)
            try:
                with _ff_semaphore_prefetch:
                    r = subprocess.run(cmd, capture_output=True, timeout=_FF_TIMEOUT)
            finally:
                if hw_acquired:
                    _hw_enc_sem.release()
            if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
                os.replace(tmp, out)
            elif tmp.exists():
                tmp.unlink()
    except Exception:
        pass  # prefetch failures are silent — the player will request on demand
    finally:
        with _prefetch_guard:
            _prefetch_scheduled.discard(key)


# ── WebVTT subtitle sidecars ─────────────────────────────────────────────────────

def warm_up(video_id: str, variant: str, count: int = _PREFETCH_AHEAD) -> None:
    """Pre-transcode the first `count` segments via the parallel prefetch pool.

    Called from stream_info so seg0..seg{count-1} are transcoded in the
    background (several in parallel) while the frontend loads the M3U8 and sets
    up hls.js (~1-2s window). By the time hls.js starts fetching, a full
    read-ahead buffer's worth of segments is already cached, so hls.js can load
    them back-to-back (instant cache hits) and fill its forward buffer at once
    instead of waiting on a realtime transcode per fragment.
    """
    for n in range(count):
        _schedule_prefetch(video_id, variant, n)


def webvtt(video_id: str, sub_idx: int) -> Path:
    video = scanner.by_id(video_id)
    if not video:
        raise FileNotFoundError("video not found")
    out = TRANSCODE_DIR / video_id / "subs" / f"{sub_idx}.vtt"
    if out.exists() and out.stat().st_size > 0:
        _touch(out)
        return out
    with _seg_lock(f"{video_id}:vtt:{sub_idx}"):
        if out.exists() and out.stat().st_size > 0:
            return out
        out.parent.mkdir(parents=True, exist_ok=True)
        ff = paths.bundled_bin("ffmpeg")
        if not ff:
            raise RuntimeError("ffmpeg not available")
        tmp = out.parent / f"{sub_idx}.vtt.part"
        cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error",
               "-i", video["path"], "-map", f"0:s:{sub_idx}", "-f", "webvtt", str(tmp)]
        with _ff_semaphore_demand:
            r = subprocess.run(cmd, capture_output=True, timeout=_FF_TIMEOUT)
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
            if tmp.exists():
                tmp.unlink()
            raise RuntimeError("subtitle extraction failed")
        os.replace(tmp, out)
    return out


# ── cache management ──────────────────────────────────────────────────────────────
def clear_probe_cache_entry(video_id: str) -> None:
    """Remove a single video's probe cache entry (called after in-place file replacement)."""
    with _probe_lock:
        _probe_cache.pop(video_id, None)


def clear_all() -> int:
    """Delete every cached transcode artifact; returns top-level entries removed."""
    count = 0
    if TRANSCODE_DIR.exists():
        for child in TRANSCODE_DIR.iterdir():
            try:
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
                count += 1
            except OSError:
                pass
    with _probe_lock:
        _probe_cache.clear()
        _ext_subs_ts.clear()
    with _m3u8_lock:
        _m3u8_cache.clear()
    try:
        _PROBE_CACHE_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    return count


def enforce_cap() -> None:
    """Evict the least-recently-used files until under the size cap."""
    files = []
    total = 0
    for p in TRANSCODE_DIR.rglob("*"):
        if not p.is_file():
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        files.append((st.st_atime, st.st_size, p))
        total += st.st_size
    if total <= _CACHE_CAP_BYTES:
        return
    files.sort(key=lambda t: t[0])   # oldest access first
    for _atime, size, p in files:
        if total <= _CACHE_CAP_BYTES:
            break
        try:
            p.unlink()
            total -= size
        except OSError:
            pass


def _sweeper() -> None:
    while True:
        time.sleep(600)
        try:
            enforce_cap()
        except Exception:
            pass


def start_cleanup_daemon() -> None:
    threading.Thread(target=_sweeper, daemon=True).start()


start_cleanup_daemon()
