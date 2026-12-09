#!/usr/bin/env python3
"""
Fetch the native helper binaries (ffmpeg, ffprobe, aria2c) for the *host*
platform into ``backend/vendor/<os>_<arch>/`` so PyInstaller can bundle them.

Design notes:
- Only the host platform is fetched — PyInstaller cannot cross-compile, so each
  OS builds its own executable.
- Any binary already present in the target dir is left untouched. This is the
  manual-override escape hatch: if a download URL drifts, drop a working static
  binary into ``backend/vendor/<os>_<arch>/`` and it is used as-is.
- If a download fails, fall back to copying the binary from PATH (e.g. a
  Homebrew / apt install), so the build still succeeds on a dev machine.

Run with the build venv's python:  python packaging/fetch_binaries.py
"""

import io
import os
import platform
import shutil
import ssl
import sys
import tarfile
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "backend" / "vendor"

FF_BASE = "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest"
ARIA_WIN = (
    "https://github.com/aria2/aria2/releases/download/"
    "release-1.37.0/aria2-1.37.0-win-64bit-build1.zip"
)


def host_key() -> tuple[str, str]:
    sysname = platform.system()
    osname = {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}.get(sysname)
    if not osname:
        sys.exit(f"Unsupported OS: {sysname}")
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "amd64"
    return osname, arch


# A real helper binary is at least this big; anything smaller is a truncated
# download, an HTML error page, or a Git-LFS pointer. Bundling such a file makes
# PyInstaller fail at runtime with "decompression resulted in return code -1".
_MIN_BINARY_SIZE = 200 * 1024  # 200 KB
_EXE_MAGICS = (
    b"\x7fELF",            # Linux ELF
    b"MZ",                 # Windows PE
    b"\xcf\xfa\xed\xfe",   # Mach-O 64-bit LE
    b"\xce\xfa\xed\xfe",   # Mach-O 32-bit LE
    b"\xca\xfe\xba\xbe",   # Mach-O universal (fat)
    b"\xfe\xed\xfa\xcf",   # Mach-O 64-bit BE
)


def _is_valid_binary(path: Path) -> bool:
    """True if `path` looks like a genuine native executable (right size + a
    known executable magic), i.e. safe to bundle."""
    try:
        if not path.is_file() or path.stat().st_size < _MIN_BINARY_SIZE:
            return False
        with path.open("rb") as fh:
            head = fh.read(4)
        return any(head.startswith(m) for m in _EXE_MAGICS)
    except OSError:
        return False



def _ssl_context() -> ssl.SSLContext:
    """A verifying context backed by certifi's CA bundle when available.

    macOS framework Python often has no system CA bundle, which makes HTTPS to
    GitHub/evermeet fail with CERTIFICATE_VERIFY_FAILED. Prefer certifi; fall
    back to the default context otherwise.
    """
    try:
        import certifi  # noqa: PLC0415
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


def _get(url: str) -> bytes:
    print(f"    GET {url}")
    req = Request(url, headers={"User-Agent": "localott-build"})
    ctx = _ssl_context()
    try:
        with urlopen(req, timeout=120, context=ctx) as r:  # noqa: S310 (trusted release hosts)
            return r.read()
    except ssl.SSLCertVerificationError:
        # Last resort for machines with no usable CA bundle: skip verification.
        # Hosts are pinned to known HTTPS release servers above.
        print("    (certificate verify failed; retrying without verification)")
        unverified = ssl._create_unverified_context()  # noqa: S323
        with urlopen(req, timeout=120, context=unverified) as r:  # noqa: S310
            return r.read()


def _extract_member(blob: bytes, archive_name: str, wanted: list[str], dest: Path) -> set[str]:
    """Pull files whose basename (sans extension) is in `wanted` out of an archive."""
    found: set[str] = set()
    want = {w.lower() for w in wanted}

    def _maybe_write(name: str, data: bytes) -> None:
        base = Path(name).name
        stem = base.lower()
        for suffix in (".exe", ""):
            key = stem[: -len(suffix)] if suffix and stem.endswith(suffix) else stem
            if key in want:
                out = dest / base
                out.write_bytes(data)
                out.chmod(0o755)
                if not _is_valid_binary(out):
                    size = out.stat().st_size if out.exists() else 0
                    print(f"    !! {out.name} failed validation ({size} bytes) — discarding")
                    out.unlink(missing_ok=True)
                    return
                found.add(key)
                print(f"    -> {out.name}")
                return

    if archive_name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                _maybe_write(info.filename, z.read(info))
    else:  # tar.* (xz / bz2 / gz)
        mode = "r:xz" if archive_name.endswith("xz") else (
            "r:bz2" if archive_name.endswith("bz2") else "r:*")
        with tarfile.open(fileobj=io.BytesIO(blob), mode=mode) as t:
            for m in t.getmembers():
                if not m.isfile():
                    continue
                f = t.extractfile(m)
                if f:
                    _maybe_write(m.name, f.read())
    return found


def fetch_ffmpeg(osname: str, arch: str, dest: Path) -> None:
    if osname == "macos":
        # evermeet ships standalone static x86_64 binaries (run via Rosetta 2 on
        # Apple Silicon) — one binary per zip, at the archive root.
        for tool in ("ffmpeg", "ffprobe"):
            if _is_valid_binary(dest / tool):
                continue
            blob = _get(f"https://evermeet.cx/ffmpeg/getrelease/{tool}/zip")
            _extract_member(blob, f"{tool}.zip", [tool], dest)
        return

    plat = {
        ("linux", "amd64"): "linux64",
        ("linux", "arm64"): "linuxarm64",
        ("windows", "amd64"): "win64",
        ("windows", "arm64"): "winarm64",
    }[(osname, arch)]
    name = f"ffmpeg-master-latest-{plat}-gpl.{'zip' if osname == 'windows' else 'tar.xz'}"
    blob = _get(f"{FF_BASE}/{name}")
    _extract_member(blob, name, ["ffmpeg", "ffprobe"], dest)


def fetch_aria2(osname: str, arch: str, dest: Path) -> None:
    if _is_valid_binary(dest / ("aria2c.exe" if osname == "windows" else "aria2c")):
        return
    if osname == "windows":
        blob = _get(ARIA_WIN)
        _extract_member(blob, "aria2.zip", ["aria2c"], dest)
        return
    if osname == "linux":
        # Static musl builds from abcfy2/aria2-static-build (maintained).
        # Each zip contains a single `aria2c` binary at the archive root.
        tag = "1.37.0"
        candidates = {
            ("linux", "amd64"): "aria2-x86_64-linux-musl_static.zip",
            ("linux", "arm64"): "aria2-aarch64-linux-musl_static.zip",
        }
        name = candidates[(osname, arch)]
        url = f"https://github.com/abcfy2/aria2-static-build/releases/download/{tag}/{name}"
        blob = _get(url)
        _extract_member(blob, name, ["aria2c"], dest)
        return
    # macOS: no maintained static-binary source; rely on PATH fallback
    # (install with: brew install aria2).
    raise RuntimeError(
        "No static aria2c build available for macOS — "
        "install via Homebrew (`brew install aria2`) and re-run."
    )


def path_fallback(tools: list[str], dest: Path) -> None:
    for tool in tools:
        target = dest / (f"{tool}.exe" if sys.platform.startswith("win") else tool)
        if _is_valid_binary(target):
            continue
        found = shutil.which(tool)
        if found:
            shutil.copy2(found, target)
            target.chmod(0o755)
            if _is_valid_binary(target):
                print(f"    fallback: copied {found} -> {target.name}")
            else:
                print(f"    fallback: {found} is not a valid binary — skipping")
                target.unlink(missing_ok=True)
        else:
            print(f"    WARNING: {tool} not found (download failed and not on PATH)")


def main() -> None:
    osname, arch = host_key()
    dest = VENDOR / f"{osname}_{arch}"
    dest.mkdir(parents=True, exist_ok=True)
    print(f"Fetching native binaries for {osname}_{arch} -> {dest}")

    exe = ".exe" if osname == "windows" else ""
    want = {f"ffmpeg{exe}", f"ffprobe{exe}", f"aria2c{exe}"}

    print("  ffmpeg / ffprobe:")
    try:
        fetch_ffmpeg(osname, arch, dest)
    except Exception as e:  # noqa: BLE001
        print(f"    download failed ({e}); will try PATH fallback")

    print("  aria2c:")
    try:
        fetch_aria2(osname, arch, dest)
    except Exception as e:  # noqa: BLE001
        print(f"    download failed ({e}); will try PATH fallback")

    path_fallback(["ffmpeg", "ffprobe", "aria2c"], dest)

    # Final safety net: never leave a corrupt helper on disk for PyInstaller to
    # bundle — a bad file is the cause of the runtime "decompression ... return
    # code -1" extraction failure.
    for p in list(dest.iterdir()):
        if p.is_file() and not _is_valid_binary(p):
            print(f"  removing invalid {p.name} ({p.stat().st_size} bytes)")
            p.unlink(missing_ok=True)

    have = {p.name for p in dest.iterdir() if p.is_file()}
    missing = want - have
    print(f"\n  present: {sorted(have)}")
    if missing:
        print(f"  MISSING: {sorted(missing)} — torrents/thumbnails may be degraded.")
        print(f"  Drop static builds into {dest} and re-run to include them.")
    else:
        print("  all native binaries present.")


if __name__ == "__main__":
    main()
