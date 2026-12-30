import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Comma-separated list of absolute paths to scan for videos
# Example: VIDEO_PATHS=/Users/you/Movies,/Users/you/Downloads/Videos
_raw = os.getenv("VIDEO_PATHS", "")

VIDEO_PATHS: list[str] = [p.strip() for p in _raw.split(",") if p.strip()]

if not VIDEO_PATHS:
    # Default to ~/Movies and ~/Videos if nothing configured
    default_candidates = [
        Path.home() / "Movies",
        Path.home() / "Videos",
        Path.home() / "Desktop" / "videos",
    ]
    VIDEO_PATHS = [str(p) for p in default_candidates if p.exists()]

try:
    from _build_defaults import PORT as _DEFAULT_PORT  # baked in by `make binary PORT=...`
except ImportError:
    _DEFAULT_PORT = 9001

PORT = int(os.getenv("PORT", str(_DEFAULT_PORT)))
HOST = os.getenv("HOST", "0.0.0.0")

SSL_CERTFILE = os.getenv("SSL_CERTFILE", "")  # path to .pem cert
SSL_KEYFILE  = os.getenv("SSL_KEYFILE",  "")  # path to .pem key
