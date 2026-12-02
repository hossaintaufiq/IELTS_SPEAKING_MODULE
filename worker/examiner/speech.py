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
         r"teacher|examiner|sorry|i'm sorry|excuse me|pardon me|pardon|thank you|thanks|i think|by the way)")
_LEADING = re.compile(rf"^(?:{_EDGE}(?:\s+|$))+")
_EDGES = re.compile(rf"{_LEADING.pattern}|(?:(?:^|\s+){_EDGE})+$")


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9'-]+", text.lower().replace("\u2019", "'")))


def clauses(text: str, marks: str = ".!?,;") -> list[str]:
    """Lower-case clauses without the polite words at either end; empty ones are dropped."""
    stripped = (_EDGES.sub("", _words(p)).strip() for p in re.split(f"[{re.escape(marks)}]+", text))
    return [c for c in stripped if c]


# A repeat request: each clause must be one of these (polite words are ignored)
_AGAIN = r"(?: again| once more| one more time)"
_IT = r"(?: (?:that|it|this|the question|your question))"
_CAN_YOU = r"(?:(?:can|could|would|will) you (?:please )?)"
_ASK_AGAIN = (rf"{_CAN_YOU}?(?:repeat{_IT}?{_AGAIN}?|(?:say|ask)(?:{_IT}| me that| me the question)?{_AGAIN})"
              r"(?: more slowly| slowly)?(?: please)?")
_REPEAT = re.compile("|".join((
    _ASK_AGAIN,
    r"what|huh|come again|once more|once again|again|one more time",
    r"i (?:did not|didn't|do not|don't|can't|cannot|could not|couldn't) (?:quite )?(?:hear|catch|understand|get)"
    r"(?: (?:you|that|it|this|the question|your question|what you said|the last part))?(?: (?:properly|clearly|well))?",
    r"(?:i )?(?:did not|didn't|do not|don't) understand (?:the|this|that) (?:word|question)(?: [a-z'-]+)?",
    r"what (?:do you mean(?: by [a-z'-]+)?|did you (?:say|ask)|was that|was the question|is the question)",
    r"what(?: is|'s) the meaning(?: of (?:this|that|it|the question|(?:the word )?[a-z'-]+))?",
    r"what does (?:the word )?[a-z'-]+ mean",
    r"(?:the )?meaning of (?:this|that|the question)",
    rf"{_CAN_YOU}?(?:explain|simplify){_IT}?{_AGAIN}?(?: please)?",
    rf"{_CAN_YOU}?(?:speak|talk|say it|go) (?:a (?:little|bit) )?(?:more )?(?:slow|slowly|slower)(?: please)?",
    r"slowly|slow down",
    r"(?:(?:you are|you're|that was|it was) )?(?:speaking )?too fast",
    r"(?:(?:it|that|the question) (?:is|was) )?not clear(?: to me)?",
)))
# "Can you repeat ..." is clear even with other words around it
_EXPLICIT_REPEAT = re.compile(rf"{_CAN_YOU}(?:repeat{_IT}?{_AGAIN}?|say{_IT}{_AGAIN})(?: please)?")
_APOLOGY = re.compile(r"\b(?:sorry|pardon|excuse me)\b", re.I)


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


# Questions to the examiner, matched from the start of a sentence ending in "?"
_ASKS_EXAMINER = re.compile("|".join((
    r"(?:are|r) you (?:an? )?(?:ai|artificial|robot|bot|machine|computer|program|human|real|person|chat ?gpt|gpt|alive)\b",
    r"are you (?:an? )?(?:man|woman|boy|girl|male|female|teacher|examiner|native)\b",
    r"(?:what|what's|whats) (?:is )?your (?:name|age|job|surname|nationality|religion|favou?rite|opinion)\b",
    r"who (?:are you|made you|created you|built you|programmed you|trained you|owns (?:this|you)|runs (?:this|you))\b",
    r"what are you(?: sir| madam)?$",
    r"how old are you\b",
    r"where (?:are you from|do you live|were you born)\b",
    r"(?:do|did|have|can|will|would|are) you (?:like|love|have|speak|know|work|live|get|feel|think|ever|enjoy|want(?! me\b)|any|also)\b",
    r"(?:can|could|will|would) you (?:help|tell|give|show|explain|teach|answer|recommend|suggest)\b",
    r"what do you think\b",
    r"how am i doing\b",
    r"(?:was|is) (?:that|it)(?: (?:good|ok|okay|correct|right|fine))?(?: sir| madam)?$",
    r"did i (?:do|answer|pass|speak)\b",
    r"(?:what(?:'s| is| was)?|how (?:is|was)|did i get) my (?:score|band|marks?|results?|grade)\b",
    r"how many (?:marks|bands|points)\b",
    r"tell me (?:about|something about) yourself\b",
    r"which company\b",
)))
_AND_YOU = re.compile(r"\b(?:what about you|how about you|and you)(?: sir| madam)?$")
# Asking to change the topic or question: the whole sentence, with or without "?"
_ANOTHER = r"(?:another|a different|a new|an easier)"
_THING = r"(?:topic|question|subject|card)"
_CHANGE = re.compile("(?:" + "|".join((
    r"(?:(?:can|could|may) (?:i|we) |(?:can|could|would|will) you |(?:i want|i would like|i'd like) (?:you )?to |let'?s )?(?:please )?"
    rf"(?:change|skip|switch) (?:the|this|that|to (?:another|a different|the next)) {_THING}",
    rf"(?:next|another|different) {_THING}(?: now)?",
    r"(?:can|could|may) (?:i|we) (?:go|move) (?:to|on to) the next(?: (?:one|question|topic))?",
    rf"(?:(?:can|could|would|will) you )?(?:please )?(?:give|ask) me (?:(?:the|a) (?:next|different|easier)|{_ANOTHER}) (?:one|{_THING})",
    rf"(?:(?:can|could|may) (?:i|we) (?:have|get)|i want|i would like|i'd like) {_ANOTHER} {_THING}",
    rf"(?:i am|i'm) not (?:very |really )?comfortable (?:with|about|talking about) (?:this|that|the) {_THING}",
    rf"i (?:don't|do not) (?:want|wish) to (?:talk|speak) about (?:this|that)(?: {_THING})?",
)) + ")(?: please)?")
_CALL_ME = re.compile(
    r"\b(?:call(?:s)? me|(?:i am|i'm|i was|i'm being) called|i go by|(?:everyone|everybody|people|friends|they) calls? me|"
    r"known as|my nickname is|my short name is|my pet name is|my friends call me)\s+([A-Za-z][A-Za-z'-]+)", re.I)
# Words that are never a name
NOT_NAMES = set("""a again am an and anytime back call can could do don't dont excuse fine full good hello here hey hi hmm how huh i i'm if
  is it it's just know later madam me miss my name no not now ok okay only or pardon please repeat sir so sorry sure teacher thank thanks
  that the there this tomorrow uh uhh um umm well whatever what what's when why would yeah yes you your""".split())


def is_off_topic_question(text: str) -> bool:
    """True if the candidate ends by asking the examiner something."""
    if len(text.split()) > 14 or is_repeat_request(text) or is_change_request(text):
        return False
    for sentence in reversed(re.findall(r"[^.!?]+[.!?]*", re.sub(r"\ba\.i\.?", "ai", text, flags=re.I))):
        if clauses(sentence):
            words = _LEADING.sub("", _words(sentence))
            return "?" in sentence and bool(_ASKS_EXAMINER.match(words) or _AND_YOU.search(words))
    return False


def is_change_request(text: str) -> bool:
    """True if the candidate ends by asking for a different topic or question."""
    if len(text.split()) > 20 or is_repeat_request(text):
        return False
    for sentence in reversed(re.findall(r"[^.!?]+[.!?]*", text)):
        if clauses(sentence):
            return bool(_CHANGE.fullmatch(_EDGES.sub("", _words(sentence))))
    return False


def extract_call_name(text: str) -> str:
    """Name from "call me ...", or ""."""
    m = _CALL_ME.search(text)
    if not m or m.group(1).lower() in NOT_NAMES:
        return ""
    return m.group(1).capitalize()


def is_repeat_request(text: str) -> bool:
    """True if the candidate asks for a repeat."""
    parts = clauses(text)
    if not parts:                                   # only polite words: "Sorry?", "Excuse me?"
        return bool(_APOLOGY.search(text))
    return all(_REPEAT.fullmatch(c) for c in parts) or any(_EXPLICIT_REPEAT.fullmatch(c) for c in parts)


# Remove non-English text, which Whisper can invent on silence
def has_foreign_script(text: str) -> bool:
    return any(ord(c) > 0xFF and c.isalpha() for c in text)


def strip_foreign(text: str) -> str:
    """Drop sentences with non-Latin letters."""
    if not has_foreign_script(text):
        return text
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(p for p in parts if not has_foreign_script(p)).strip()
