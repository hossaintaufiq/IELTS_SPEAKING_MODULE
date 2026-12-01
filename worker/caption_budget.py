"""Limits live captions so they do not slow real answers."""
from __future__ import annotations

import logging
import os

log = logging.getLogger("speaking.captions")


def enabled() -> bool:
    return os.getenv("CAPTIONS", "on").strip().lower() not in ("off", "0", "false", "no")


def window_s() -> float:
    return max(1.0, float(os.getenv("CAPTION_WINDOW_S", "8")))


def interval_s() -> float:
    return max(0.3, float(os.getenv("CAPTION_INTERVAL_S", "1.2")))


class CaptionBudget:
    def __init__(self, max_concurrent: int | None = None, warn_every: int = 50):
        self.max_concurrent = max(1, int(os.getenv("CAPTION_MAX_CONCURRENT", "2")) if max_concurrent is None else max_concurrent)
        self.warn_every = warn_every
        self.in_flight = self.decoded = self.skipped = 0

    def try_acquire(self) -> bool:
        """Take a caption slot if one is free."""
        if self.in_flight >= self.max_concurrent:
            self.skipped += 1
            if self.skipped % self.warn_every == 0:
                log.warning("live captions are being skipped because the GPU is busy (%d skipped so far, %d decoded)", self.skipped, self.decoded)
            return False
        self.in_flight += 1
        return True

    def release(self) -> None:
        self.in_flight = max(0, self.in_flight - 1)
        self.decoded += 1

    def stats(self) -> dict:
        return {"enabled": enabled(), "window_s": window_s(), "interval_s": interval_s(), "max_concurrent": self.max_concurrent,
                "in_flight": self.in_flight, "decoded": self.decoded, "skipped": self.skipped}


BUDGET = CaptionBudget()
