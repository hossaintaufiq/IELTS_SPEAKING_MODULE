"""Stops the examiner repeating misheard words."""
from __future__ import annotations

import re
from pathlib import Path

WORDS_PATH = Path(__file__).resolve().parent.parent.parent / "question_bank" / "common_words.txt"
MIN_LETTERS = 4

# Local names that are safe to repeat
LOCAL = """bangladesh bangladeshi bangla dhaka chattogram chittagong sylhet rajshahi khulna barishal sundarbans rickshaw eid pohela boishakh
brac buet mirpur dhanmondi gulshan uttara mohammadpur narayanganj gazipur mymensingh comilla cumilla biryani fuchka pitha bhorta khichuri
hilsa puja ramadan metro bkash bashundhara banani motijheel farmgate savar minar ekushey kacchi tehari lungi panjabi adda
waterlogging loadshedding monsoon cyclone kichuri khichri ilish hilsha phuchka fuska chotpoti haleem borhani kabaddi kabadi jamdani nakshi dhaka's padma meghna jamuna buriganga brahmaputra karnaphuli teesta surma bazar sadarghat
hatirjheel lalbagh kuakata sajek rangamati bandarban baul""".split()

_known: set[str] | None = None


def _forms(word: str) -> set[str]:
    """The word and its likely base forms."""
    forms = {word}
    for suffix, repl in (("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ing", ""), ("ly", ""), ("ing", "e"), ("ed", "e")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            forms.add(word[: -len(suffix)] + repl)
    if len(word) > 5 and word[-3] == word[-4] and word.endswith(("ing", "ed")):
        forms.add(word[: -3 if word.endswith("ing") else -2][:-1])
    for a, b in (("our", "or"), ("ise", "ize"), ("yse", "yze"), ("tre", "ter"), ("ogue", "og"), ("ence", "ense")):
        forms |= {w.replace(a, b) for w in list(forms) if a in w} | {w.replace(b, a) for w in list(forms) if b in w}
    return forms


def _load() -> set[str]:
    global _known
    if _known is None:
        words = set(LOCAL)
        if WORDS_PATH.exists():
            words |= {w.strip() for w in WORDS_PATH.read_text(encoding="utf-8").splitlines() if w.strip()}
        try:
            from worker.examiner.rules import load_bank
            bank = load_bank()
            text = " ".join(q["text"] for t in bank["part1"] for q in t["questions"])
            text += " ".join(" ".join([c["prompt"], c["closing"], *c["bullets"], *c["part3"]]) for c in bank["cueCards"])
            words |= set(re.findall(r"[a-z]+", text.lower()))
        except Exception:
            pass
        _known = words
    return _known


def is_known(word: str) -> bool:
    known = _load()
    return any(f in known for f in _forms(word.lower()))


def unverified_echoes(question: str, said: list[str]) -> list[str]:
    """Repeated words that may be misheard."""
    heard: set[str] = set()
    for text in said:
        for w in re.findall(r"[a-z]+", text.lower()):
            heard |= _forms(w)
    out = []
    for w in dict.fromkeys(re.findall(r"[A-Za-z]+", question)):
        lw = w.lower()
        if len(lw) >= MIN_LETTERS and _forms(lw) & heard and not is_known(lw):
            out.append(lw)
    return out
