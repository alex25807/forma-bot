"""Where SQLite lives.

On Timeweb VDS set DATABASE_PATH=/var/lib/forma/forma.db — the disk is persistent.
Railway's container disk is ephemeral unless a Volume is mounted; fail-fast is
Railway-only so a VDS with an explicit path is not blocked.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
DEFAULT_VOLUME_DIR = Path("/data")


def get_db_path() -> Path:
    """Resolve the SQLite file path from env, a Railway volume, or the repo data/ folder."""
    explicit = (os.environ.get("DATABASE_PATH") or "").strip()
    if explicit:
        path = Path(explicit)
        if path.suffix.lower() != ".db":
            path = path / "forma.db"
        return path

    data_dir = (os.environ.get("DATA_DIR") or "").strip()
    if data_dir:
        return Path(data_dir) / "forma.db"

    volume = (os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or "").strip()
    if volume:
        return Path(volume) / "forma.db"

    if DEFAULT_VOLUME_DIR.is_dir() and os.access(DEFAULT_VOLUME_DIR, os.W_OK):
        return DEFAULT_VOLUME_DIR / "forma.db"

    return REPO_DATA_DIR / "forma.db"


def running_on_railway() -> bool:
    return bool(
        os.environ.get("RAILWAY_ENVIRONMENT")
        or os.environ.get("RAILWAY_PROJECT_ID")
        or os.environ.get("RAILWAY_SERVICE_ID")
    )


def missing_persistent_storage() -> bool:
    """True when this process looks like Railway and no persistent DB location is configured."""
    if not running_on_railway():
        return False
    if (os.environ.get("DATABASE_PATH") or "").strip():
        return False
    if (os.environ.get("DATA_DIR") or "").strip():
        return False
    if (os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or "").strip():
        return False
    return True
