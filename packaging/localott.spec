# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for the LocalOtt single-file executable.

Build with:  pyinstaller packaging/localott.spec
(Run packaging/fetch_binaries.py and `npm run build` in frontend/ first.)
"""

import os
import platform
import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules

# SPECPATH is the directory containing this spec (build/); repo root is its parent.
ROOT = os.path.dirname(SPECPATH)
BACKEND = os.path.join(ROOT, "backend")
FRONTEND_DIST = os.path.join(ROOT, "frontend", "dist")


def _host_key():
    osname = {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}[platform.system()]
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "amd64"
    return f"{osname}_{arch}"


VENDOR = os.path.join(BACKEND, "vendor", _host_key())
ICONS  = os.path.join(ROOT, "packaging", "icons")


def _icon_path() -> str | None:
    """Return the platform-appropriate icon file, or None if not found."""
    candidates = {
        "Darwin":  os.path.join(ICONS, "localott.icns"),
        "Linux":   os.path.join(ICONS, "localott.png"),
        "Windows": os.path.join(ICONS, "localott.ico"),
    }
    path = candidates.get(platform.system())
    if path and os.path.isfile(path):
        return path
    print(f"[localott.spec] WARNING: icon not found at {path} — run packaging/make_icons.py")
    return None


# ── bundled assets ──────────────────────────────────────────────────────────
datas = []
if os.path.isdir(FRONTEND_DIST):
    datas.append((FRONTEND_DIST, "frontend_dist"))
else:
    print(f"[localott.spec] WARNING: {FRONTEND_DIST} missing — run `npm run build`.")

binaries = []
# Native helpers (ffmpeg/ffprobe/aria2c) go into datas, NOT binaries.
#
# Using `binaries` causes PyInstaller/LIEF to run ELF analysis and shared-lib
# dependency collection on these statically-fetched ARM64 binaries.  On Linux
# arm64 this repacking can corrupt large entries (ffmpeg ~80 MB) and produce a
# CArchive entry that the bootloader cannot decompress at runtime, giving:
#   "Failed to extract bin/ffmpeg: decompression resulted in return code -1"
#
# Using `datas` stores the files as raw bytes — no ELF processing, no size
# inflation, no RPATH rewriting.  bundled_bin() in paths.py already restores
# the executable bit after extraction (see paths.py lines 56-63), so there is
# no permissions regression.
if os.path.isdir(VENDOR):
    for fname in os.listdir(VENDOR):
        fpath = os.path.join(VENDOR, fname)
        if os.path.isfile(fpath):
            datas.append((fpath, "bin"))
else:
    print(f"[localott.spec] WARNING: {VENDOR} missing — run build/fetch_binaries.py.")

# ── dependency collection ───────────────────────────────────────────────────
hiddenimports = []
for pkg in ("uvicorn", "yt_dlp", "anyio"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

hiddenimports += collect_submodules("yt_dlp.extractor")
hiddenimports += [
    "h11",
    "watchdog.observers",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.protocols.websockets.wsproto_impl",
]

block_cipher = None

a = Analysis(
    [os.path.join(BACKEND, "main.py")],
    pathex=[BACKEND],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter"],
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="localott",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # /var/tmp is a real filesystem (not tmpfs) and has GB of space; /tmp is a
    # tmpfs capped at 50% of RAM on Raspberry Pi, so the ~300 MB extraction of
    # this bundle fills it up.  If a previous run exited via os._exit() (which
    # uvicorn sometimes does), it leaves its _MEI dir behind; the next run then
    # fails with "decompression resulted in return code -1" (Z_ERRNO = no space).
    # /var/tmp is FHS-standard on all Linux distros; keep None for other platforms.
    runtime_tmpdir="/var/tmp" if platform.system() == "Linux" else None,
    console=False,  # windowed: no terminal window when launched
    icon=_icon_path(),
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# On macOS a bare executable still spawns Terminal when double-clicked; wrap it
# in a .app bundle so it launches silently in the background (server + browser).
if platform.system() == "Darwin":
    app = BUNDLE(
        exe,
        name="LocalOtt.app",
        icon=_icon_path(),
        bundle_identifier="com.localott.app",
        info_plist={
            "CFBundleName": "LocalOtt",
            "CFBundleDisplayName": "LocalOtt",
            "LSBackgroundOnly": False,
            "NSHighResolutionCapable": True,
        },
    )

