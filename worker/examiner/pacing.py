"""How long the examiner waits before replying."""
from __future__ import annotations

import re

from worker.examiner.speech import looks_unfinished

THINKING = re.compile(
    r"\b(let me think|let me see|wait a (?:moment|minute|second)|just a (?:moment|minute|second)|"
    r"one (?:moment|minute|second)|give me (?:a )?(?:moment|minute|second|time)|how (?:can|do|to) i say|how to say|"
    r"what (?:is|do you call) it|i am thinking|i'm thinking|let me recall|let me remember)\b", re.I)

SHORT_WORDS = 5
LONG_WORDS = 25


def wait_seconds(text: str, base: float, *, short_extra: float, unfinished_extra: float, think_extra: float,
                 max_wait: float, adaptive: bool = True) -> float:
    """Seconds to wait after this answer."""
    words = len(text.split())
    wait = base
    unfinished = looks_unfinished(text)
    if adaptive:
        if words <= SHORT_WORDS:
            wait += short_extra
        if unfinished:
            wait += unfinished_extra
        if words <= 14 and THINKING.search(text):
            wait += think_extra
        elif words >= LONG_WORDS and not unfinished and text.rstrip().endswith((".", "?", "!")):
            wait *= 0.75
    elif unfinished:
        wait += unfinished_extra
    return min(wait, max_wait)
