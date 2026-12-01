"""Checks whether the candidate already answered a question."""
from __future__ import annotations

import re

_TIME_QUESTION = re.compile(r"\bwhat time\b|\bwhen do you\b", re.I)
_CLOCK_TIME = re.compile(r"\b\d{1,2}(?::\d{2})?\s*(?:am\b|pm\b|o'?clock)|\bat \d{1,2}(?::\d{2})?\b", re.I)
# A time only answers a question about the same activity
_ACTIVITIES = [re.compile(rf"\b(?:{words})\b", re.I) for words in (
    r"(?:get|gets|got|getting|wake|wakes|woke|waking) up",
    r"(?:go|goes|went|going) to (?:bed|sleep)|sleeps?|slept|bedtime",
    r"starts?|started|starting|begins?|began",
    r"finish(?:es|ed|ing)?|ends?|ended",
)]


def _time_given(question: str, said: str) -> bool:
    """True if one clause of what they said gives a clock time for the activity asked about."""
    asked = [a for a in _ACTIVITIES if a.search(question)]
    said = re.sub(r"\b([ap])\.\s?m\.?", r"\1m", said, flags=re.I)
    parts = re.split(r"[.!?,;]|\b(?:and|but|then)\b", said)
    return any(_CLOCK_TIME.search(p) and any(a.search(p) for a in asked) for p in parts)


_STOP = set("""what when where which who whom whose why how does have your with like would could should ever much many some thing
  things kind most other more than that this those these they them from been into about there their usually often really
  sometimes always never enjoy think feel want""".split())
OVERLAP = 0.6
MIN_WORDS = 3


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def content_words(text: str) -> list[str]:
    words = re.findall(r"[a-z']+", text.lower())
    return list(dict.fromkeys(_stem(w) for w in words if len(w) >= 4 and w not in _STOP))


def already_answered(question: str, candidate_text: str) -> bool:
    """True if their words clearly cover the question."""
    if not candidate_text.strip():
        return False
    if _TIME_QUESTION.search(question) and _time_given(question, candidate_text):
        return True
    q = content_words(question)
    if len(q) < MIN_WORDS:
        return False
    said = set(content_words(candidate_text))
    return sum(1 for w in q if w in said) / len(q) >= OVERLAP
