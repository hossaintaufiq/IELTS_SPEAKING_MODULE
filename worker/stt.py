"""Whisper speech recognition tuned for the exam."""
from __future__ import annotations

import asyncio
import os
import re
from typing import AsyncGenerator

import numpy as np
from pipecat.frames.frames import ErrorFrame, Frame, TranscriptionFrame
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.utils.time import time_now_iso8601

from worker.examiner.speech import has_foreign_script

FIXED = [
    "cue card", "IELTS", "Bangladesh", "Bangladeshi", "Dhaka", "Puran Dhaka", "Chattogram", "Sylhet", "Rajshahi",
    "Khulna", "Barishal", "Cox's Bazar", "Sundarbans", "rickshaw", "Eid", "Pohela Boishakh", "Bangla",
    "BRAC University", "BUET", "North South University", "Dhaka University", "Mirpur", "Dhanmondi", "Gulshan",
    "Uttara", "Mohammadpur", "Narayanganj", "Gazipur", "Mymensingh", "Comilla", "biryani", "fuchka", "pitha",
    "bhorta", "khichuri", "hilsa", "Durga Puja", "Ramadan", "metro rail", "CNG", "bKash",
    "Bashundhara", "Banani", "Motijheel", "Farmgate", "Savar", "Cumilla", "Shaheed Minar", "Victory Day",
    "Ekushey February", "kacchi", "tehari", "lungi", "panjabi", "adda",
]
# Keep this short: a long hint list makes Whisper skip or invent speech.
CORE = ["Bangladesh", "Dhaka", "Chattogram", "Sylhet", "Eid", "Pohela Boishakh", "rickshaw", "biryani", "fuchka", "Bangla"]
STOP = set("""about above after again also always another anything around because been before being
  between both could describe does doing during each either enjoy ever every explain feel
  from have having into just like many more most much often other people person should
  some something sometimes than that their them then there these they thing things think
  this those through usually very want what when where which while whom whose with would
  your yours you'd you're today usually really""".split())
MAX_QUESTION_TERMS = 4


def keyterms_for(question: str | None) -> list[str]:
    words = [w for w in re.sub(r"[^a-z\s'-]", " ", (question or "").lower()).split() if len(w) >= 4 and w not in STOP]
    unique = list(dict.fromkeys(words))[:MAX_QUESTION_TERMS]
    core_lower = {f.lower() for f in CORE}
    return CORE + [w for w in unique if w not in core_lower]


def initial_prompt(question: str | None) -> str:
    return ", ".join(keyterms_for(question)) + "."


def language_code(language) -> str:
    """Return a plain language code such as "en"."""
    code = getattr(language, "value", language) or "en"
    return str(code).split("-")[0].lower()


def level_up(audio: np.ndarray, target: float = 0.08, max_gain: float = 6.0) -> np.ndarray:
    """Make quiet speech louder."""
    n = len(audio) // 4000 * 4000
    if n == 0:
        return audio
    rms = np.sqrt((audio[:n].reshape(-1, 4000) ** 2).mean(axis=1))
    speech = rms[rms > 0.012]
    if len(speech) == 0:
        return audio
    gain = min(max_gain, target / float(np.median(speech)))
    return np.clip(audio * gain, -1.0, 1.0) if gain > 1.05 else audio


def echoes_prompt(text: str, prompt: str) -> bool:
    """True if Whisper only repeated its hint words."""
    words = re.findall(r"[a-z']+", text.lower())
    known = set(re.findall(r"[a-z']+", prompt.lower()))
    return len(words) >= 3 and all(w in known for w in words)


class ExamWhisperSTTService(WhisperSTTService):
    MIN_AVG_LOGPROB = -1.0

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.question_hint: str | None = None

    def _decode(self, audio_float: np.ndarray) -> list[tuple[str, float, float]]:
        segments, _ = self._model.transcribe(
            level_up(audio_float),
            language=language_code(self._settings.language),
            initial_prompt=initial_prompt(self.question_hint),
            condition_on_previous_text=False,
            beam_size=5,
            temperature=[0.0, 0.2],
            log_prob_threshold=-1.0,
            compression_ratio_threshold=2.4,
            vad_filter=os.getenv("STT_VAD_FILTER", "1") == "1",  # set 0 if quiet speech is cut
            vad_parameters={"threshold": 0.35, "min_silence_duration_ms": 600, "speech_pad_ms": 300},
        )
        # Decode here, in the worker thread.
        return [(s.text.strip(), s.no_speech_prob, s.avg_logprob) for s in segments]

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame, None]:
        if not self._model:
            yield ErrorFrame("Whisper model not available")
            return
        await self.start_processing_metrics()
        audio_float = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0
        parts = await asyncio.to_thread(self._decode, audio_float)
        prompt = initial_prompt(self.question_hint)
        text = " ".join(t for t, no_speech, logprob in parts
                        if t and no_speech < self._settings.no_speech_prob and logprob > self.MIN_AVG_LOGPROB
                        and not echoes_prompt(t, prompt) and not has_foreign_script(t))
        await self.stop_processing_metrics()
        if text:
            await self._handle_transcription(text, True, self._settings.language)
            yield TranscriptionFrame(text, self._user_id, time_now_iso8601(), self._settings.language)
