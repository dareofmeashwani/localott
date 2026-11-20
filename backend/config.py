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

PORT = int(os.getenv("PORT", "9001"))
HOST = os.getenv("HOST", "0.0.0.0")
