"""
Playlist auto-detection: groups videos in a folder by filename similarity.

Algorithm:
  1. Normalize each filename stem (strip episode markers, numbers).
  2. Prefix grouping: sort normalized names alphabetically, then greedily
     merge any two videos whose normalized names share a common leading
     token sequence of ≥ 2 tokens.  Exact matches are a free special case.
  3. Folder fallback: if folder_name is supplied and no filename-based
     playlists formed, treat all videos as one playlist named after the
     folder.  Intended for YouTube playlist subfolders where every file
     has a unique title but they all belong to the same playlist.

Examples
--------
  "The.Office.S01E01.Pilot"       → "the office pilot"  ─┐  common prefix
  "The.Office.S01E02.Diversity"   → "the office diversity" ┘  "the office" ✓

  "DJI_0001" / "DJI_0002"        → "dji" / "dji"   → exact match ✓

  "Never Gonna Give You Up.mp4"   ─┐  nothing in common →
  "Despacito.mp4"                  ┘  folder_name "My_Playlist" used ✓
"""

import hashlib
import re
from pathlib import Path


# ── normalisation ─────────────────────────────────────────────────────────────

def _normalize(stem: str) -> str:
    """Strip sequential numbers and episode markers → groupable base name."""
    s = stem.lower()
    s = re.sub(r's\d{1,3}e\d{1,4}', '', s)
    s = re.sub(
        r'\b(episode|ep|part|pt|vol|volume|chapter|ch)[\s._-]*\d+\b',
        '', s, flags=re.IGNORECASE,
    )
    s = re.sub(r'(?<![a-z])\d+(?![a-z])', '', s)
    s = re.sub(r'[._\-\s]+', ' ', s).strip()
    return s


def _sort_key(stem: str) -> tuple[int, int]:
    """Natural-sort key for ordering playlist entries."""
    m = re.search(r's(\d+)e(\d+)', stem, re.IGNORECASE)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    nums = re.findall(r'\d+', stem)
    return (0, int(nums[-1])) if nums else (0, 0)


def _title(base: str) -> str:
    if not base:
        return "Playlist"
    return " ".join(w.capitalize() for w in base.split())


def _common_prefix_tokens(a: str, b: str) -> list[str]:
    """Return the common leading tokens of two space-separated strings."""
    out = []
    for x, y in zip(a.split(), b.split()):
        if x == y:
            out.append(x)
        else:
            break
    return out


def _clean_folder_name(name: str) -> str:
    """Turn a raw directory name into a playlist title string."""
    s = re.sub(r'[_\-]+', ' ', name)
    return re.sub(r'\s+', ' ', s).strip()


# ── prefix-aware grouping ─────────────────────────────────────────────────────

_MIN_PREFIX_TOKENS = 2   # minimum shared tokens to count as "same series"


def _prefix_group(videos: list[dict]) -> dict[str, list[dict]]:
    """
    Group videos by common leading token prefix (≥ _MIN_PREFIX_TOKENS).

    Sorts normalized names alphabetically so similar names are adjacent, then
    uses a greedy O(n²) scan — fine for typical folder sizes (< 1000 files).
    Number-only filenames (normalized to "") are grouped together as a special
    case so sequences like 001.mp4, 002.mp4 still form a playlist.
    """
    if not videos:
        return {}

    keyed: list[tuple[str, dict]] = []
    for v in videos:
        stem = Path(v.get("filename") or v.get("name") or "").stem
        keyed.append((_normalize(stem), v))

    keyed.sort(key=lambda x: x[0])

    groups: dict[str, list[dict]] = {}
    used = [False] * len(keyed)

    for i, (norm_i, vi) in enumerate(keyed):
        if used[i]:
            continue
        used[i] = True
        group_key = norm_i
        group = [vi]

        for j in range(i + 1, len(keyed)):
            if used[j]:
                continue
            norm_j = keyed[j][0]

            if not norm_i and not norm_j:
                # Both are number-only filenames → always group
                group.append(keyed[j][1])
                used[j] = True
                continue

            prefix = _common_prefix_tokens(group_key, norm_j)
            if len(prefix) >= _MIN_PREFIX_TOKENS:
                group.append(keyed[j][1])
                used[j] = True
                group_key = " ".join(prefix)   # narrow to the shared prefix

        groups[group_key] = group

    return groups


# ── public API ─────────────────────────────────────────────────────────────────

def detect(videos: list[dict], folder_name: str | None = None) -> list[dict]:
    """
    Group a flat list of video dicts into playlists where possible.

    folder_name: base name of the directory these videos live in.
                 Used as a fallback playlist title when no filename-based
                 groups form (e.g. YouTube playlist subfolders where every
                 video has a unique title).

    Returns a mixed list:
      • {"type": "video",    ...original_fields}
      • {"type": "playlist", id, title, video_count, thumbnail_id, videos: [...]}
    """
    if not videos:
        return []

    groups = _prefix_group(videos)

    result: list[dict] = []
    ungrouped: list[dict] = []

    for key, group in groups.items():
        if len(group) >= 2:
            ordered = sorted(
                group,
                key=lambda v: _sort_key(
                    Path(v.get("filename") or v.get("name") or "").stem
                ),
            )
            pl_id = "pl_" + hashlib.md5(key.encode()).hexdigest()[:12]
            result.append({
                "type":         "playlist",
                "id":           pl_id,
                "title":        _title(key),
                "video_count":  len(ordered),
                "thumbnail_id": ordered[0]["id"],
                "videos":       ordered,
            })
        else:
            ungrouped.extend(group)

    # Folder fallback — used when filename matching produced no playlists at all.
    # Treats every remaining video as part of one playlist named after the folder.
    if folder_name and not result and len(ungrouped) >= 2:
        folder_title = _title(_clean_folder_name(folder_name))
        key = _normalize(folder_title)
        pl_id = "pl_" + hashlib.md5((folder_name + "_folder").encode()).hexdigest()[:12]
        ordered = sorted(
            ungrouped,
            key=lambda v: _sort_key(
                Path(v.get("filename") or v.get("name") or "").stem
            ),
        )
        result.append({
            "type":         "playlist",
            "id":           pl_id,
            "title":        folder_title,
            "video_count":  len(ordered),
            "thumbnail_id": ordered[0]["id"],
            "videos":       ordered,
        })
        ungrouped = []

    result.extend({"type": "video", **v} for v in ungrouped)

    result.sort(key=lambda x: (
        0 if x["type"] == "playlist" else 1,
        x.get("title", x.get("name", "")).lower(),
    ))
    return result
