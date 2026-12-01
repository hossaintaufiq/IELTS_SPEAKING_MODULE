"""Deletes saved tests after RETENTION_DAYS."""
from __future__ import annotations

import logging
import math
import os
import re
import time
from pathlib import Path

log = logging.getLogger("speaking.retention")

DEFAULT_DAYS = 30.0
PURGE_EVERY_S = 3600
RUN_FILE = re.compile(r"^run_(\d{8}_\d{6})(?:_\d{1,8})?\.(?:json|wav)$")


def retention_days() -> float:
    """Days to keep tests; 0 or an invalid value keeps them."""
    text = os.getenv("RETENTION_DAYS", "").strip()
    if not text:
        return DEFAULT_DAYS
    try:
        days = float(text)
    except ValueError:
        days = math.nan
    if not days >= 0:
        log.warning("RETENTION_DAYS=%r is not a number of days: nothing is deleted", text)
        return 0.0
    return days


def purge(runs: Path, days: float, now: float | None = None) -> list[str]:
    """Delete old tests and return their names."""
    if days <= 0 or not runs.is_dir():
        return []
    cutoff = (time.time() if now is None else now) - days * 86400
    deleted = []
    for path in sorted(runs.iterdir()):
        match = RUN_FILE.match(path.name)
        if not match or not path.is_file():
            continue
        try:
            saved = time.mktime(time.strptime(match[1], "%Y%m%d_%H%M%S"))
            if saved >= cutoff:
                continue
            path.unlink()
        except (ValueError, OverflowError):
            continue
        except OSError as e:
            log.warning("could not delete %s: %s", path.name, e)
            continue
        deleted.append(path.name)
    return deleted
