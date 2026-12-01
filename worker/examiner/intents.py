"""Detects requests to finish the test."""
from __future__ import annotations

import re

from worker.examiner.speech import clauses

_TEST = r"(?:the|this) (?:speaking )?(?:test|exam|examination|interview|session)"
_OBJECT = rf"(?: (?:it|this|{_TEST}))"
_NOW = r"(?: (?:now|here|today|right now|for now|please))"
_ASK = (r"(?:(?:i|we) (?:really )?(?:want to|wanna|would like to|need to|have to|am going to)|(?:i'd|we'd) like to|i'm going to|let'?s|"
        r"(?:can|could|may) (?:i|we)(?: please)?)")
# A whole clause must be the request, so "I want to finish my studies" is an answer
_FINISH_REQUEST = re.compile("|".join((
    rf"{_ASK} (?:finish|end|stop){_OBJECT}?{_NOW}*",
    rf"{_ASK} (?:leave|quit|terminate|cancel)(?:{_OBJECT}{_NOW}*|{_NOW}+)",
    rf"(?:finish|end|stop|quit|cancel){_OBJECT}{_NOW}*",
    r"(?:finish|end|stop) (?:right )?now",
    rf"(?:i|we) (?:don't|do not|no longer) want to (?:continue|go on|carry on|do this|take {_TEST})"
    rf"(?:(?: with)?{_OBJECT}| any ?more)?{_NOW}*",
    rf"(?:i'm|i am|we're|we are) (?:done|finished)(?: (?:now|with (?:it|this|{_TEST})))?",
    rf"(?:that's|that is) enough{_NOW}*",
    r"let'?s call it(?: a day)?",
)))
# Naming this test is clear even with other words around it
_NAMES_TEST = re.compile(rf"{_ASK} (?:finish|end|stop|leave|quit|terminate|cancel) {_TEST}{_NOW}*")
# A short reply that clearly means "finish"
_CONFIRM = re.compile(rf"(?:(?:i )?(?:want to |would like to )?|i'd like to |let'?s )(?:finish|end|stop|quit){_OBJECT}?{_NOW}*"
                      r"|(?:i'm )?(?:finished|done)")


def is_finish_request(text: str) -> bool:
    parts = clauses(text)
    return bool(parts) and (all(_FINISH_REQUEST.fullmatch(c) for c in parts) or any(_NAMES_TEST.fullmatch(c) for c in parts))


_NEGATED_FINISH = re.compile(r"\b(?:not|don'?t|do not|never)\s+(?:want to\s+|wish to\s+|like to\s+)?(?:finish|end|stop|quit|leave)\b", re.I)
_CONTINUE_WORDS = re.compile(r"\b(?:continue|go on|carry on|keep going|proceed|resume|go ahead|let'?s go)\b", re.I)
_PLAIN_NO = re.compile(r"^\W*(?:no|nope|nah)\b", re.I)


def finish_answer(text: str) -> str:
    """Return "finish", "continue" or "unclear"; only a clear reply finishes the test."""
    t = text.strip()
    if _NEGATED_FINISH.search(t):
        return "continue"
    last = (clauses(t) or [""])[-1]
    if _CONFIRM.fullmatch(last) or _FINISH_REQUEST.fullmatch(last):
        return "finish"
    if _CONTINUE_WORDS.search(t) or _PLAIN_NO.match(t):
        return "continue"
    return "unclear"


# End of the Part 2 talk
_DONE_TALKING = re.compile(
    r"\b(?:that'?s|that is) (?:all|it|everything|about it)\b|\bi(?:'ve| have| am|'m) (?:finished|done)\b|"
    r"\b(?:nothing|no) (?:more|else)\b|\bthat'?s the end\b", re.I)
_AFTER_DONE = {"now", "thank", "thanks", "you", "sir", "madam", "please", "so", "for", "listening", "and", "that's", "all", "ok", "okay"}


def is_done_talking(text: str) -> bool:
    """True if the talk ends with "that's all" or similar."""
    t = text.strip()
    if len(t.split()) < 2:
        return False
    for m in _DONE_TALKING.finditer(t):
        after = re.findall(r"[a-z']+", t[m.end():].lower())
        if len(after) <= 3 and all(w in _AFTER_DONE for w in after):
            return True
    return False
