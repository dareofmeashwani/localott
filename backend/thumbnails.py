"""
Thumbnail extraction and background pre-generation for the video library.
"""

import json
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from paths import bundled_bin, data_root

THUMB_DIR = data_root() / "data" / "thumbnails"
THUMB_DIR.mkdir(parents=True, exist_ok=True)

_gen_lock = threading.Lock()

_extracting: set[str] = set()
_extracting_lock = threading.Lock()


def extract_bg(video_id: str, video_path: str, out: Path) -> None:
    """Start background thumbnail extraction for one video, deduplicated by video_id."""
    with _extracting_lock:
        if video_id in _extracting:
            return
        _extracting.add(video_id)

    def _run():
        try:
            extract(video_path, out)
        finally:
            with _extracting_lock:
                _extracting.discard(video_id)

    threading.Thread(target=_run, daemon=True).start()


def _video_duration(path: str) -> float | None:
    ffprobe = bundled_bin("ffprobe")
    if not ffprobe:
        return None
    try:
        r = subprocess.run(
            [
                ffprobe, "-v", "quiet",
                "-print_format", "json",
                "-show_streams", "-select_streams", "v:0",
                path,
            ],
            capture_output=True, text=True, timeout=10,
        )
        streams = json.loads(r.stdout).get("streams", [])
        if streams:
            dur = streams[0].get("duration")
            if dur:
                return float(dur)
    except Exception:
        pass
    return None


def extract(video_path: str, out: Path) -> bool:
    """
    Extract a representative frame from video_path into out (JPEG).

    Two-tier strategy per seek point:
      1. Quality pass — thumbnail=50 picks the most visually complex frame out of
         50 candidates, scaled/padded to 640×360 with mild sharpening and saturation.
         Timeout: 20 s.  Adequate on Raspberry Pi for typical video files.
      2. Fast fallback — single-frame grab at the seek point, no thumbnail filter.
         Timeout: 10 s.  Used when the quality pass times out (large/slow file).

    thumbnail=300 (the original value) decoded hundreds of frames and easily
    exceeded the 30 s timeout on Raspberry Pi, leaving every video without a
    thumbnail.  Reducing to 50 frames keeps quality acceptable while staying
    well within budget on ARM hardware.
    """
    duration = _video_duration(video_path)
    candidates: list[float] = []
    if duration and duration > 10:
        candidates.append(max(5.0, min(duration * 0.15, 120.0)))
        candidates.append(max(5.0, min(duration * 0.35, 180.0)))
    candidates += [5.0, 0.0]

    ffmpeg = bundled_bin("ffmpeg")
    if not ffmpeg:
        print("[thumbnails] ffmpeg not found")
        return False

    vf_quality = (
        "thumbnail=50,"
        "scale=640:360:force_original_aspect_ratio=decrease:flags=lanczos,"
        "pad=640:360:(ow-iw)/2:(oh-ih)/2:color=black,"
        "unsharp=3:3:1.0:3:3:0.0,"
        "eq=saturation=1.15:contrast=1.05"
    )
    vf_fast = (
        "scale=640:360:force_original_aspect_ratio=decrease:flags=bilinear,"
        "pad=640:360:(ow-iw)/2:(oh-ih)/2:color=black"
    )

    for seek in candidates:
        for label, vf, timeout in [("quality", vf_quality, 20), ("fast", vf_fast, 10)]:
            out.unlink(missing_ok=True)
            try:
                r = subprocess.run(
                    [
                        ffmpeg, "-y",
                        "-ss", f"{seek:.2f}",
                        "-i", video_path,
                        "-vf", vf,
                        "-frames:v", "1",
                        "-q:v", "2",
                        str(out),
                    ],
                    capture_output=True,
                    timeout=timeout,
                )
                if out.exists() and out.stat().st_size > 0:
                    return True
                if r.returncode != 0:
                    err = (r.stderr or b"").decode("utf-8", "replace").strip()
                    print(f"[thumbnails] ffmpeg failed seek={seek:.0f}s {label} exit={r.returncode}: {err[-200:]}")
            except subprocess.TimeoutExpired:
                print(f"[thumbnails] timeout seek={seek:.0f}s {label} — {Path(video_path).name}")
                out.unlink(missing_ok=True)
            except Exception as e:
                print(f"[thumbnails] error seek={seek:.0f}s {label}: {e}")
    return False


def pregenerate_bg() -> None:
    """
    Pre-generate missing thumbnails for all known videos in a background thread.
    Safe to call concurrently — only one run proceeds at a time.
    """
    if not _gen_lock.acquire(blocking=False):
        return

    import scanner  # deferred to avoid circular-import risk at startup

    def _run():
        try:
            videos = scanner.all_videos()
            missing = [v for v in videos if not (THUMB_DIR / f"{v['id']}.jpg").exists()]
            if not missing:
                return
            print(f"[thumbnails] Generating {len(missing)} missing thumbnails…")
            with ThreadPoolExecutor(max_workers=2) as pool:
                pool.map(lambda v: extract(v["path"], THUMB_DIR / f"{v['id']}.jpg"), missing)
            print("[thumbnails] Generation complete.")
        except Exception as e:
            print(f"[thumbnails] Error: {e}")
        finally:
            _gen_lock.release()

    threading.Thread(target=_run, daemon=True).start()
