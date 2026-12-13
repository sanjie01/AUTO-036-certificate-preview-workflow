"""One place to get the current time, so every timestamp has the same format."""
from __future__ import annotations

from datetime import datetime, timezone


def utc_now_iso() -> str:
    """Current UTC time as ISO 8601, e.g. 2026-12-13T08:30:00Z."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
