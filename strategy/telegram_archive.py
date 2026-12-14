"""Local archive helpers for Telegram alert images; persistence is provided by workflow artifacts."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any


def archive_alert_image(image: Any, directory: str | Path = "telegram-archive",
                        timestamp: datetime | None = None, label: str = "btc-alert") -> Path:
    """Save a PIL-compatible image as a timestamped PNG and return its path."""
    stamp = timestamp or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    safe_label = re.sub(r"[^a-zA-Z0-9_-]+", "-", label).strip("-") or "alert"
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stamp.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}-{safe_label}.png"
    image.save(path, format="PNG", optimize=True)
    return path
