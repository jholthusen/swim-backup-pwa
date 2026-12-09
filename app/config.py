"""Application configuration for Swim Backup Timer PWA."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"
VENDOR_DIR = STATIC_DIR / "vendor"

DEFAULT_DB_PATH = BASE_DIR / "data" / "swim_backup.db"
DATABASE_PATH = Path(os.environ.get("SWIM_DB_PATH", str(DEFAULT_DB_PATH)))

DEFAULT_LANES = int(os.environ.get("SWIM_DEFAULT_LANES", "8"))
APP_TITLE = os.environ.get("SWIM_APP_TITLE", "Swim Backup Timer")
CA_CERT_PATH = Path(
    os.environ.get(
        "SWIM_CA_CERT_PATH",
        "/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt",
    )
)


def has_local_vendor_assets() -> bool:
    """Return True if HTMX and Alpine.js have been vendored locally for offline use."""
    return (VENDOR_DIR / "htmx.min.js").is_file() and (
        VENDOR_DIR / "alpine.min.js"
    ).is_file()


def get_asset_version() -> str:
    """Return a cache-busting token derived from static JS/CSS mtimes."""
    mtimes: list[int] = []
    for rel in ("js/app.js", "css/app.css"):
        path = STATIC_DIR / rel
        if path.is_file():
            mtimes.append(int(path.stat().st_mtime))
    return str(max(mtimes) if mtimes else 1)
