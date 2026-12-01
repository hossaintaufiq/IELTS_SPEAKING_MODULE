"""Loads the models once at startup and shares them between tests."""
from __future__ import annotations

import logging
import os

log = logging.getLogger("speaking.warm")
_installed = False


def _cached(cls):
    cache: dict = {}

    def factory(*args, **kwargs):
        key = (args, tuple(sorted(kwargs.items())))
        if key not in cache:
            cache[key] = cls(*args, **kwargs)
        return cache[key]

    factory.__wrapped__ = cls
    return factory


def install() -> None:
    """Run before importing pipecat's Kokoro service."""
    global _installed
    if _installed:
        return
    import faster_whisper
    import kokoro_onnx

    faster_whisper.WhisperModel = _cached(faster_whisper.WhisperModel)
    kokoro_onnx.Kokoro = _cached(kokoro_onnx.Kokoro)
    _installed = True


def preload() -> None:
    """Load every model (blocking)."""
    from faster_whisper import WhisperModel
    from kokoro_onnx import Kokoro

    device = os.getenv("WHISPER_DEVICE", "cuda")
    compute = os.getenv("WHISPER_COMPUTE", "float16")
    from worker import caption_budget
    names = {os.getenv("WHISPER_MODEL", "large-v3-turbo")}
    if caption_budget.enabled():
        names.add(os.getenv("CAPTION_MODEL", "small.en"))
    for name in sorted(names):
        WhisperModel(name, device=device, compute_type=compute)
        log.info("preloaded whisper %s", name)
    # Same arguments as Pipecat, so the cache is used.
    from pathlib import Path
    Kokoro(str(Path(os.getenv("KOKORO_MODEL", "models/cache/kokoro-v1.0.onnx"))),
           str(Path(os.getenv("KOKORO_VOICES", "models/cache/voices-v1.0.bin"))))
    log.info("preloaded kokoro")
    import pipecat.services.kokoro.tts  # noqa: F401
    import pipecat.services.whisper.stt  # noqa: F401
    log.info("models ready")
