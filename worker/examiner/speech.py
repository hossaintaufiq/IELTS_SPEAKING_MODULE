"""Checks recognised speech: noise, unfinished sentences, repeat and off-topic requests."""
from __future__ import annotations

import re

# Phrases Whisper invents from noise
HALLUCINATIONS = {
    "you", "thank you", "thanks", "thanks for watching", "thank you for watching", "thank you so much",
    "bye", "bye bye", "goodbye", "hmm", "mm", "mhm", "uh", "um", "ah", "oh", "huh", "the", "i", "so",
    "please subscribe", "subtitles by the amara.org community",
    "this computer is offline", "this video is unavailable", "see you in the next video", "see you next time",
    "like and subscribe", "subscribe to my channel", "thanks for listening", "we will be right back",
}
_HALLU_PATTERNS = re.compile(r"^(subtitles? by|translated by|transcribed by|www\.|https?://|\[|\(|♪|music)", re.I)

# Words that show an unfinished sentence
UNFINISHED_LAST_WORDS = {
    "and", "but", "because", "so", "or", "then", "also", "like", "that", "which", "when", "if", "um", "uh", "er",
    "well", "the", "a", "an", "to", "of", "my", "is", "are", "was", "with", "for", "in", "on", "at", "as",
    "actually", "basically", "maybe", "perhaps", "means", "about", "from", "by", "than", "how", "what", "who",
    "where", "why", "very", "really", "some", "will", "would", "could", "should",
    "umm", "ummm", "uhh", "erm", "hmm", "aa", "aaa",
}
# Phrases used while thinking
UNFINISHED_ENDINGS = ("for example", "for instance", "such as", "i think", "i mean", "you know", "let me think",
                      "that is", "that means", "because of", "so that", "i don't know how to say", "how to say",
                      "what to say", "kind of", "sort of")

# Polite words that may surround a request
_EDGE = (r"(?:u+h*m+|u+h+|e+r+m*|h+m+|ok(?:ay)?|so|well|no|yes|yeah|and|but|then|actually|just|please|kindly|sir|madam|ma'am|miss|"
         r"teacher|examiner|sorry|i'm sorry|excuse me|pardon me|thank you|thanks|i think|by the way)")
_EDGES = re.compile(rf"^(?:{_EDGE}(?:\s+|$))+|(?:(?:^|\s+){_EDGE})+$")


def clauses(text: str, marks: str = ".!?,;") -> list[str]:
    """Lower-case clauses without the polite words at either end; empty ones are dropped."""
    parts = re.split(f"[{re.escape(marks)}]+", text.lower().replace("\u2019", "'"))
    stripped = (_EDGES.sub("", " ".join(re.findall(r"[a-z0-9'-]+", p))).strip() for p in parts)
    return [c for c in stripped if c]


_REPEAT = re.compile(
    r"\b(sorry|pardon|repeat|say (?:that|it) again|once more|come again|didn'?t (?:hear|catch|get|understand)|"
    r"did not (?:hear|catch|understand)|can'?t hear|what do you mean|what was (?:the|that)|could you (?:say|repeat)|"
    r"can you (?:say|repeat)|i don'?t understand|not clear|what did you say|excuse me|pardon me|once again|again please|"
    r"one more time|speak (?:more )?slowly|slowly please|slow down|too fast|"
    r"i (?:can'?t|cannot|could not|couldn'?t) (?:hear|understand|catch)|"
    r"what is the meaning|what does (?:it|that|this) mean|meaning of (?:this|that|the question))\b", re.I)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' .]", "", text.lower())).strip(" .")


# Thinking noises
_FILLER_WORD = r"(?:u+h*m*|e+r+m*|e+h+|a+h+|a{2,}|h+m+|m+h*m*|o+h+)"
_FILLERS = re.compile(rf"^{_FILLER_WORD}(?:\s+{_FILLER_WORD})*$")
_HONORIFIC = re.compile(r"\b(?:sir|madam|madame|ma'am|maam|mam|miss)\b")


def is_noise(text: str) -> bool:
    """True for noise or invented phrases."""
    raw = text.strip()
    n = _norm(raw)
    if not n or n in HALLUCINATIONS or _FILLERS.match(re.sub(r"\s+", " ", re.sub(r"[^a-z]", " ", n)).strip()) or bool(_HALLU_PATTERNS.match(raw)):
        return True
    words = n.split()
    if len(words) >= 4 and len(set(words)) / len(words) <= 0.34:
        return True
    bare =re.sub(r"\s+", " ", _HONORIFIC.sub("", n)).strip(" .")
    return bare != n and (not bare or bare in HALLUCINATIONS)


def looks_unfinished(text: str) -> bool:
    """True if the sentence seems unfinished."""
    raw = text.strip()
    if raw.endswith((",", "-", "–", "…", "...")):
        return True
    n = _norm(raw)
    words = n.split()
    return bool(words) and (words[-1] in UNFINISHED_LAST_WORDS or n.endswith(UNFINISHED_ENDINGS))


# Questions to the examiner
_OFF_TOPIC = [re.compile(p, re.I) for p in (
    r"\b(are|r) you (an? )?(ai|a\.i\.|artificial|robot|bot|machine|computer|program|human|real|person|chat ?gpt|gpt|alive)\b",
    r"\bare you (a )?(man|woman|boy|girl|male|female|teacher|examiner|native)\b",
    r"\b(what|what's|whats) (is )?your (name|age|job|surname|nationality|religion|favou?rite)\b",
    r"\bwho (are you|made you|created you|built you|programmed you|trained you)\b",
    r"\bwhat are you\b",
    r"\bhow old are you\b",
    r"\bwhere (are you from|do you live|were you born)\b",
    r"\b(do|did|have|can|will|would|are) you (like|love|have|speak|know|work|live|get|feel|think|ever|enjoy|want|any|also)\b",
    r"\bwhat about you\b|\band you\s*\?|\bhow about you\b|\byour opinion\b|\bwhat do you think\b",
    r"\bmy (score|band|marks?|result|results|grade)\b|\bhow am i doing\b|\bwas (that|it) (good|ok|okay|correct|right|fine)\b|"
    r"\bis (that|it) (good|ok|okay|correct|right|fine)\b|\bdid i (do|answer|pass|speak)\b|\bhow many (marks|bands|points)\b",
    r"\b(can|could|will|would) you (help|tell|give|show|explain|teach|answer|recommend|suggest)\b",
    r"\btell me (about|something about) yourself\b|\bwhich company\b|\bwho (owns|runs) (this|you)\b",
    r"\b(change|skip|switch)\b.{0,12}\b(topic|question|subject)\b|\b(next|another|different) (topic|question)\b.{0,12}\b(please|now)\b|"
    r"\bcan (i|we) (go|move) (to|on to) (the )?next\b|\b(give|ask) me (the |a |another )?(next|different|easier) (one|question)\b",
)]
_CALL_ME = re.compile(
    r"\b(?:call(?:s)? me|(?:i am|i'm|i was|i'm being) called|i go by|(?:everyone|everybody|people|friends|they) calls? me|"
    r"known as|my nickname is|my short name is|my pet name is|my friends call me)\s+([A-Za-z][A-Za-z'-]+)", re.I)
_NOT_NAMES = {"later", "back", "now", "tomorrow", "please", "again", "anytime", "whatever", "when", "if", "and", "or", "a", "an", "the"}


def is_off_topic_question(text: str) -> bool:
    """True if the candidate asks the examiner something."""
    t = text.strip()
    if len(t.split()) > 14 or is_repeat_request(t):
        return False
    return any(p.search(t) for p in _OFF_TOPIC)


def extract_call_name(text: str) -> str:
    """Name from "call me ...", or ""."""
    m = _CALL_ME.search(text)
    if not m or m.group(1).lower() in _NOT_NAMES:
        return ""
    return m.group(1).capitalize()


def is_repeat_request(text: str) -> bool:
    """True if the candidate asks for a repeat."""
    t = text.strip()
    return len(t.split()) <= 12 and bool(_REPEAT.search(t) or re.fullmatch(r"(what|huh)\??", t.strip(" ."), re.I))


# Remove non-English text, which Whisper can invent on silence
def has_foreign_script(text: str) -> bool:
    return any(ord(c) > 0xFF and c.isalpha() for c in text)


def strip_foreign(text: str) -> str:
    """Drop sentences with non-Latin letters."""
    if not has_foreign_script(text):
        return text
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(p for p in parts if not has_foreign_script(p)).strip()
