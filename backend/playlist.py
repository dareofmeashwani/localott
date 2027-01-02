"""
Playlist auto-detection: groups videos in a folder by filename similarity.

Algorithm (in priority order):
  1. Sequence-based grouping: files carrying a recognisable episode/sequence
     marker (SxxExx, NxNN, EP/Part+N, leading/trailing plain numbers, etc.)
     are extracted for their "base" name (the tokens before the marker, with
     quality/release tags stripped).  Files sharing the same normalised base
     form a playlist — a single-token base qualifies when the marker is
     unambiguous.

  2. Number-only grouping: filename stems that normalise to a pure number
     ("001.mp4", "002.mp4") are always grouped together under one entry.

  3. Prefix grouping: files WITHOUT any sequence marker are grouped when their
     normalised names share ≥ _MIN_PREFIX_TOKENS leading tokens.

  4. Folder fallback: when folder_name is supplied and ≥ 2 ungrouped videos
     remain with no filename-based playlists formed at all, they form one
     playlist named after the folder (e.g. a YouTube playlist subfolder where
     every file has a unique title).  Additionally, if remaining ungrouped
     files all carry leading sequence numbers ("001 Title", "002 Title") but
     differ in name, they are grouped under the folder name even when other
     playlists already exist.

Examples
--------
  "The.Office.S01E01.Pilot.1080p"       → base "the office"   ─┐  seq group
  "The.Office.S01E02.Diversity.Day.720p" → base "the office"   ┘  "The Office"

  "Doctor.Who.1x01.Rose.BluRay"          → base "doctor who"  ─┐
  "Doctor.Who.1x02.The.End.of.the.World" → base "doctor who"  ┘  prefix

  "EP01_Introduction.mp4"                → base ""  ─┐  seq group, folder name
  "EP02_Advanced_Topics.mp4"             → base ""  ┘  used as title if available

  "001_Never Gonna Give You Up.mp4"      → base "never gonna give you up"  ─┐  all leading-
  "002_Despacito.mp4"                    → base "despacito"                 ┘  num → folder

  "DJI_0001.mp4" / "DJI_0002.mp4"       → base "dji"  →  seq group "Dji"
"""

import hashlib
import re
from collections import defaultdict
from pathlib import Path


# ── constants ─────────────────────────────────────────────────────────────────

_MIN_PREFIX_TOKENS = 2   # min shared tokens for prefix-only groups


# ── quality / release-tag patterns ───────────────────────────────────────────

_QUALITY_RE = re.compile(
    r'\b(?:'
    r'2160p|1080[pi]|720p|480p|360p|4k|uhd'
    r'|blu[e]?[_\-]?ray|bdrip|brrip|dvdrip|dvdscr|web[_\-]?dl|webrip|hdtv|hdrip'
    r'|x265|x264|hevc|h265|h264|avc|xvid|divx|av1'
    r'|aac|ac3|dts|flac|truehd|opus|mp3'
    r'|10bit|8bit|hdr10?|dovi|dolby|atmos'
    r'|remux|extended|theatrical|unrated|remastered|proper|repack'
    r')\b',
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r'\b(?:19|20)\d{2}\b')


# ── sequence-marker patterns (most-specific first) ────────────────────────────

_SEQ_PATS: list[re.Pattern] = [
    re.compile(r's\d{1,3}[._\- ]*[ex]\d{1,4}', re.IGNORECASE),                        # S01E01, S1 E1
    re.compile(r'\b\d{1,2}[x\xd7]\d{2,4}\b'),                                          # 1x01, 2×10
    re.compile(r'\b(?:ep(?:isode)?|part|pt|vol(?:ume)?|chapter|ch)\s*\d+\b', re.IGNORECASE),
    re.compile(r'\bseason\s*\d+\b', re.IGNORECASE),
]

# Plain leading/trailing/pure number (weakest signal — last resort)
_LEADING_NUM_RE  = re.compile(r'^(\d{1,5})\s+(.*\S)')
_TRAILING_NUM_RE = re.compile(r'^(\S.*\S)\s+(\d{1,5})$')
_PURE_NUM_RE     = re.compile(r'^\d+$')


# ── normalisation helpers ─────────────────────────────────────────────────────

def _tokenize(stem: str) -> str:
    """Lowercase and collapse separators to single spaces."""
    s = stem.lower()
    s = re.sub(r'[._\-\s]+', ' ', s)
    return s.strip()


def _strip_tags(tokens: str) -> str:
    """Remove quality/codec/release tags, years, and brackets."""
    s = _QUALITY_RE.sub(' ', tokens)
    s = _YEAR_RE.sub(' ', s)
    s = re.sub(r'[\[\](){}]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def _extract_base(stem: str) -> tuple[str, bool]:
    """
    Split a filename stem into ``(base_key, has_sequence)``.

    base_key     — normalised tokens *before* the first sequence marker, with
                   quality and release tags stripped.
    has_sequence — True when any recognisable marker was found.
    """
    tokens = _tokenize(stem)
    clean  = _strip_tags(tokens)

    # Look for explicit episode/sequence markers
    earliest = len(clean)
    for pat in _SEQ_PATS:
        m = pat.search(clean)
        if m and m.start() < earliest:
            earliest = m.start()

    if earliest < len(clean):
        return clean[:earliest].strip(), True

    # Leading number: "001 Some Title" or "01. Some Title"
    m = _LEADING_NUM_RE.match(clean)
    if m:
        return m.group(2).strip(), True

    # Trailing number: "Some Title 03"
    m = _TRAILING_NUM_RE.match(clean)
    if m:
        return m.group(1).strip(), True

    # Pure number filename ("0001", "042")
    if _PURE_NUM_RE.match(clean):
        return '', True

    return clean, False


def _has_leading_num(stem: str) -> bool:
    """True when the stem starts with a plain sequence number."""
    tokens = _tokenize(stem)
    clean  = _strip_tags(tokens)
    return bool(_LEADING_NUM_RE.match(clean))


# ── normalisation for prefix-grouping (phase 3) ───────────────────────────────

def _group_key(s: str) -> str:
    """Strip non-alphanumeric characters (except spaces) for symbol- and
    case-insensitive key comparison.  Input is assumed already lowercase."""
    s = re.sub(r'[^a-z0-9 ]', '', s)
    return re.sub(r'\s+', ' ', s).strip()


def _normalize(stem: str) -> str:
    """
    Strip sequence markers, quality tags, and standalone digits to produce
    a base token string suitable for prefix-based comparison.
    """
    tokens = _tokenize(stem)
    clean  = _strip_tags(tokens)
    for pat in _SEQ_PATS:
        clean = pat.sub(' ', clean)
    # Remove standalone numbers (not embedded in a word like "h264")
    clean = re.sub(r'(?<![a-z])\d+(?![a-z])', ' ', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return _group_key(clean)


# ── sort key ─────────────────────────────────────────────────────────────────

def _sort_key(stem: str) -> tuple[int, int]:
    """Natural-sort key for ordering playlist entries."""
    s = stem.lower()

    # SxxExx  /  Sx Ex
    m = re.search(r's(\d+)[._\- ]*[ex](\d+)', s, re.IGNORECASE)
    if m:
        return (int(m.group(1)), int(m.group(2)))

    # NxNN  (1x01)
    m = re.search(r'\b(\d{1,2})[x\xd7](\d{2,4})\b', s)
    if m:
        return (int(m.group(1)), int(m.group(2)))

    # EP/Part/Vol + number
    m = re.search(
        r'\b(?:ep(?:isode)?|part|pt|vol(?:ume)?|chapter|ch)\s*(\d+)\b',
        s, re.IGNORECASE,
    )
    if m:
        return (0, int(m.group(1)))

    # Leading number  ("001 Title")
    m = re.match(r'^(\d+)\s', s)
    if m:
        return (0, int(m.group(1)))

    # Any trailing number in the stem
    nums = re.findall(r'\d+', s)
    return (0, int(nums[-1])) if nums else (0, 0)


# ── title helpers ─────────────────────────────────────────────────────────────

def _title(base: str) -> str:
    if not base:
        return "Playlist"
    return " ".join(w.capitalize() for w in base.split())


def _clean_folder_name(name: str) -> str:
    s = re.sub(r'[_\-]+', ' ', name)
    return re.sub(r'\s+', ' ', s).strip()


def _common_prefix_tokens(a: str, b: str) -> list[str]:
    out = []
    for x, y in zip(a.split(), b.split()):
        if x == y:
            out.append(x)
        else:
            break
    return out


# ── grouping helpers ──────────────────────────────────────────────────────────

def _sequence_group(
    videos: list[dict],
) -> tuple[dict[str, list[dict]], list[dict]]:
    """
    Phase 1: partition videos into those with a sequence marker (grouped by
    their base name) and those without (returned as *ungrouped*).
    """
    groups: dict[str, list[dict]] = {}
    ungrouped: list[dict] = []

    for v in videos:
        stem = Path(v.get("filename") or v.get("name") or "").stem
        base, has_seq = _extract_base(stem)
        if has_seq:
            groups.setdefault(_group_key(base), []).append(v)
        else:
            ungrouped.append(v)

    return groups, ungrouped


def _prefix_group(videos: list[dict]) -> dict[str, list[dict]]:
    """
    Phase 3: group videos WITHOUT sequence markers by common leading token
    prefix.  Requires ≥ _MIN_PREFIX_TOKENS shared tokens and ≥ 2 members.
    Uses a greedy alphabetical scan — O(n²), fine for typical folder sizes.
    """
    if not videos:
        return {}

    keyed: list[tuple[str, dict]] = [
        (_normalize(Path(v.get("filename") or v.get("name") or "").stem), v)
        for v in videos
    ]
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
                group_key = " ".join(prefix)

        if len(group) >= 2:
            groups[group_key] = group

    return groups


def _make_playlist(title_key: str, videos: list[dict], id_seed: str) -> dict:
    ordered = sorted(
        videos,
        key=lambda v: _sort_key(Path(v.get("filename") or v.get("name") or "").stem),
    )
    pl_id = "pl_" + hashlib.md5(id_seed.encode()).hexdigest()[:12]
    return {
        "type":         "playlist",
        "id":           pl_id,
        "title":        _title(title_key),
        "video_count":  len(ordered),
        "thumbnail_id": ordered[0]["id"],
        "videos":       ordered,
    }


# ── public API ─────────────────────────────────────────────────────────────────

def detect(videos: list[dict], folder_name: str | None = None) -> list[dict]:
    """
    Group a flat list of video dicts into playlists where possible.

    ``folder_name`` is the raw directory name (not full path).  Used as a
    playlist title fallback when files have no common name base (e.g. a
    YouTube playlist subfolder where every file has a unique title).

    Returns a mixed list:
      {"type": "playlist", id, title, video_count, thumbnail_id, videos: [...]}
      {"type": "video",    ...original_fields}
    """
    if not videos:
        return []

    result:    list[dict] = []
    ungrouped: list[dict] = []

    # ── Phase 1: sequence-based grouping ─────────────────────────────────────
    seq_groups, non_seq = _sequence_group(videos)

    for base, group in seq_groups.items():
        if len(group) >= 2:
            # Empty base means filename was number-only or started with the
            # episode marker — use folder name as the display title if available.
            if not base and folder_name:
                display = _clean_folder_name(folder_name)
            else:
                display = base
            result.append(_make_playlist(display, group, (base or folder_name or "num") + "_seq"))
        else:
            # Singleton — push back for prefix-grouping or folder fallback
            non_seq.extend(group)

    # ── Phase 2: prefix grouping (files without sequence markers) ─────────────
    prefix_groups = _prefix_group(non_seq)
    grouped_in_prefix = {v["id"] for g in prefix_groups.values() for v in g}

    for key, group in prefix_groups.items():
        result.append(_make_playlist(key, group, key + "_prefix"))

    ungrouped = [v for v in non_seq if v["id"] not in grouped_in_prefix]

    # ── Phase 3: folder fallback ───────────────────────────────────────────────
    if folder_name and len(ungrouped) >= 2:
        folder_display = _clean_folder_name(folder_name)
        folder_seed    = folder_name + "_folder"

        if not result:
            # No playlists at all → the whole folder is one playlist
            result.append(_make_playlist(folder_display, ungrouped, folder_seed))
            ungrouped = []

        else:
            # Playlists exist but leftovers are all "001_UniqueTitle" style →
            # they're a numbered playlist too (e.g. yt-dlp downloaded tracks)
            all_leading = all(
                _has_leading_num(Path(v.get("filename") or v.get("name") or "").stem)
                for v in ungrouped
            )
            if all_leading:
                result.append(_make_playlist(folder_display, ungrouped, folder_seed + "_num"))
                ungrouped = []

    # Remaining stand-alone videos
    result.extend({"type": "video", **v} for v in ungrouped)

    result.sort(key=lambda x: (
        0 if x["type"] == "playlist" else 1,
        x.get("title", x.get("name", "")).lower(),
    ))
    return result


def group_key(s: str) -> str:
    """Public normalisation key: case- and symbol-insensitive comparison for playlist titles."""
    return _group_key(s.lower())


# ── cross-folder NER detection ────────────────────────────────────────────────

# Common short words that appear in almost any title — ignore as sole base token.
_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "in", "of", "to", "is", "it",
    "at", "by", "as", "on", "for", "from", "with", "my", "me",
})


def detect_cross_folder(all_videos: list[dict]) -> list[dict]:
    """
    NER-style cross-library playlist detection.

    Extracts the clean title (named entity) from every video filename using the
    same regex machinery as detect(), then groups videos that share the same
    title across DIFFERENT directories.  Same-directory groups are already
    covered by detect() so they are excluded here to avoid duplicates.

    Pure regex — zero ML, zero external dependencies.  On a Raspberry Pi 3B+
    this runs in O(n) with microsecond-per-file cost.
    """
    groups: dict[str, list[dict]] = defaultdict(list)
    dirs:   dict[str, set[str]]   = defaultdict(set)

    for v in all_videos:
        stem = Path(v.get("filename") or v.get("name") or "").stem
        base, _ = _extract_base(stem)
        if not base:
            continue
        # Need at least one meaningful token (non-stopword, ≥3 chars) to avoid
        # grouping unrelated files on generic words like "the" or "my".
        meaningful = [t for t in base.split() if t not in _STOPWORDS and len(t) >= 3]
        if not meaningful:
            continue
        dir_path = str(Path(v["path"]).parent)
        key = _group_key(base)
        groups[key].append(v)
        dirs[key].add(dir_path)

    result = []
    for base, videos in groups.items():
        # Cross-folder only: skip groups where everything is in one directory
        # (the per-folder detect() already handles those).
        if len(dirs[base]) < 2:
            continue
        if len(videos) < 2:
            continue
        pl = _make_playlist(base, videos, base + "_ner")
        pl["source"] = "ner"
        result.append(pl)

    # Most-populated series first, then alphabetical
    result.sort(key=lambda p: (-p["video_count"], p["title"].lower()))
    return result
