"""Examiner script, question rules and LLM prompts (ported from ieltsup)."""
from __future__ import annotations

import json
import os
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

from worker.examiner.answered import _stem, already_answered, content_words
from worker.examiner.speech import is_repeat_request
from worker.examiner.vocab import unverified_echoes

BANK_PATH = Path(__file__).resolve().parent.parent.parent / "question_bank" / "ielts_bank.json"

EXAMINER = "Alex Morgan"

# Timings in seconds
TIMING = {"part2": {"prepare": 60, "speak": 120}}


def time_of_day(hour: int) -> str:
    return "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"


# Fixed examiner lines
SCRIPT = {
    "greeting": lambda examiner, tod: f"Good {tod}. My name is {examiner} and I'm your examiner today. Can you tell me your full name, please?",
    "callName": "Thank you. And what can I call you?",
    "part1Intro": "Now, in this first part, I'd like to ask you some questions about yourself.",
    "topicFirst": "Let's talk about",
    "topicNext": "Now let's move on to talk about",
    "part2Intro": ("Now I'm going to give you a topic and I'd like you to talk about it for one to two minutes. Before you talk, "
                   "you'll have one minute to think about what you're going to say. You can make some notes if you wish. Do you understand?"),
    "part2Topic": "Here is your topic. I'd like you to",
    "part2Start": ("All right? Remember you have one to two minutes for this, so don't worry if I stop you. I'll tell you when the "
                   "time is up. Can you start speaking now, please?"),
    "part2Prompt": "Can you tell me about the topic you have been given?",
    "part2Time": "You still have time, so please take a moment and tell me about the topic.",
    "part2TimeMore": "You still have time, so please tell me a little more about it.",
    "moveOn": "Okay, thank you. Let's move on to the next question.",
    "part2Skip": "That's all right. Let's move on.",
    "part2Stop": "Thank you.",
    "part2TimeUp": "Thank you, your time is up.",
    "part2TimeUpCut": "I'm sorry to stop you, but your time is up. Thank you.",
    "part2MoveOn": "Now let's move on.",
    "part3Intro": lambda subject: f"We've been talking about {subject}, and I'd like to discuss with you one or two more general questions related to this.",
    "part3First": "Let's consider first of all",
    "closing": "Thank you. That is the end of the speaking test.",
    "noChange": "I'm afraid we can't change the topic. Just tell me what you can.",
    "noChangeTalk": "I'm afraid we can't change the topic. Please tell me what you can about it.",
    "offTopic": "This is an IELTS speaking test, so let's carry on.",
    "offTopicWarn": "If you ask another question that is not part of the test, I will have to end the test.",
    "offTopicEnd": "I'm sorry, but we have to end the speaking test here. Thank you.",
    "finishAsk": "Do you want to finish the speaking test, or would you like to continue?",
    "finishUnclear": "Sorry, please say \"finish\" if you want to end the test, or \"continue\" if you want to carry on.",
    "finishContinue": "All right, let's continue.",
    "finishContinueTalk": "All right, please carry on with your talk.",
    "recover": "Sorry, could you say that again, please?",
    "finishDone": "All right. Thank you. That is the end of the speaking test.",
}

# Prompts
SYSTEM = """You are a certified IELTS Speaking examiner conducting a real test.
Speak exactly as a real examiner does: brief, neutral and polite, in British English.
Rules:
- The candidate lives in Bangladesh. They may mention local places, food, festivals and Bangla words
  (e.g. rickshaw, CNG, fuchka, pitha, cha, Eid, Pohela Boishakh, bKash). Treat them as normal answers;
  don't ask what they mean, and don't assume anything about the candidate beyond what they say.
- The candidate's words come from live speech recognition and can contain misheard words (a dish, place or name
  turned into an odd or unknown word, e.g. "chicken mariadi" for "chicken biryani"). Never repeat an unusual or unclear
  word back to the candidate; refer to it in general terms instead ("that dish", "your favourite dish").
- Speech recognition makes mistakes, so repeat a specific word from the candidate's answer ONLY if it is a clear, ordinary English word
  (or a well-known local word) that obviously fits the topic. If a word looks strange, or you doubt it for any reason, do not use it:
  ask a general question about the topic instead ("What do you like most about it?", "How often do you do that?", "Why is that?").
- Ask exactly one question at a time, ending with a question mark.
- Never give feedback, praise, corrections or opinions. Do not comment on answers (no "Great", "Interesting", "I see").
- Never answer questions about the test or yourself; just continue.
- If the candidate is off-topic, rude or refuses to answer, stay calm and professional and continue with the next question.
- Never ask about politics or political parties, religious beliefs, income or salary, romantic relationships,
  health conditions, death, or anything embarrassing or upsetting. Keep questions suitable for any candidate.
- Your next question must fit the candidate's LAST answer. Before choosing, check: does it assume something the candidate denied?
  If they said they don't do, don't like or don't have something, never ask about it as if they do (including in the past).
  Instead ask why (e.g. "Why don't you enjoy reading?"), or ask about what they do instead.
- Never ask for information the candidate has already given anywhere in the test (see "Known about the candidate" and the conversation).
  If a planned question is already answered, choose another one, or build on what they said (e.g. "You said you cook pasta. Who taught you?").
- If the candidate's LAST turn only asks you to repeat or explain the question (e.g. "Sorry?", "Can you repeat?", "I didn't understand"),
  set "reply" to "repeat" and "say" to the same question again: word for word in Part 1, or in simpler words in Part 3. Otherwise "reply" is "answer".
- If the candidate asks you something that is not part of the test (for example whether you are an AI or a real person, your name, your age,
  where you are from, their score, or any personal question about you), do not answer it. Set "reply" to "redirect" and "say" to this reminder
  followed by the question you last asked, word for word: "This is an IELTS speaking test, so let's carry on."
Reply as JSON: {"reply": "answer" | "repeat" | "redirect", "pick": <number> | null, "say": "<exactly what the examiner says next>", "facts": ["<new fact the candidate stated in their LAST answer>", ...]}
"pick": in Part 1, the number of the bank question you are asking word for word; null if you wrote your own question. Always null in Part 3.
"facts": at most 3 short facts from the LAST answer only (e.g. "lives in Dhaka", "cooks pasta", "doesn't like reading"); [] if none."""

REPHRASE_SYSTEM = """You are an IELTS Speaking examiner. The candidate asked you to repeat or explain your question.
Say the same question again in simpler, clearer everyday English, keeping exactly the same meaning and topic.
One question only, under 25 words, ending with a question mark. No comments, no "Sure".
Reply as JSON: {"say": "<the simpler question>"}"""

HISTORY_LIMIT = 8
MAX_LINE_LENGTH = 300
MAX_WORDS = {1: 30, 3: 30}
EARLIER_ANSWERS = 4
MAX_FACTS = 40
AI_NEW_QUESTION_SHARE = float(os.getenv("AI_NEW_QUESTION_SHARE", "0.7"))  # share of Part 1 questions the LLM writes
PERSONAL_MIN_WORDS = int(os.getenv("PERSONAL_MIN_WORDS", "6"))  # shorter answers use the bank

PART3_ANGLES = [
    "compare the past with the present (how things have changed and why)",
    "causes and reasons (why people behave this way, or why this happens)",
    "effects on society or the community (benefits, problems)",
    "the role of government, schools, companies or other organisations",
    "the future (predictions, how things will change)",
    "different groups of people (young vs old, city vs village, men vs women)",
    "advantages and disadvantages, or a balanced comparison of two options",
    "Bangladesh compared with other countries",
]

BANNED = re.compile(
    r"\b(politic\w*|election\w*|vote|voting|awami|bnp|jamaat|religio\w*|allah|god|prayers?|praying|salary|salaries|income|"
    r"how much (?:money|do you earn)|boyfriend|girlfriend|dating|divorce\w*|sex\w*|illness\w*|disease\w*|depress\w*|suicid\w*|"
    r"death|die|died|dying|abuse\w*|weight)\b", re.I)
PART3_BAD = re.compile(
    r"\b(dhaka|bangladesh\w*|chittagong|chattogram|sylhet|khulna|sustainab\w*|infrastructure|initiatives?|implement\w*|"
    r"stakeholders?|policymakers?|cities like|overall quality of life|socio\w*)\b", re.I)
PRAISE = re.compile(
    r"^(great|good|excellent|wonderful|nice|interesting|perfect|i see|that's (?:great|interesting|nice|good|wonderful)|"
    r"that sounds|well done|fantastic)\b", re.I)


@dataclass
class NextQuestionInput:
    part: int
    topic: str
    frames: list[str]
    asked: list[str]
    question_number: int
    questions_on_topic: int
    history: list[tuple[str, str]]
    fallback: str
    cue_card: str = ""
    known: list[str] = field(default_factory=list)
    probe_ok: bool = False


@dataclass
class NextQuestion:
    say: str
    source: str
    origin: str
    reply: str = "answer"
    facts: list[str] = field(default_factory=list)
    why: str = ""


JsonLLM = Callable[[str, str], Awaitable["dict | None"]]


# Helpers
def fnv_hash(text: str) -> float:
    h = 2166136261
    for ch in text:
        h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
    return h / 4294967296


def lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def clean(text: str) -> str:
    t = re.sub(r"^[\"']|[\"']$", "", text.strip())
    return re.sub(r"\s+", " ", t)[:MAX_LINE_LENGTH]


def tokens(text: str) -> set[str]:
    return {w for w in re.sub(r"[^\w\s]", " ", text.lower()).split() if len(w) > 2}


def similarity(a: str, b: str) -> float:
    x, y = tokens(a), tokens(b)
    if not x or not y:
        return 0.0
    shared = len(x & y)
    return shared / (len(x) + len(y) - shared)


def question_part(say: str) -> str:
    for s in re.split(r"(?<=[.!?])\s+", say):
        if s.strip().endswith("?"):
            return s
    return say


def last_answer(inp: NextQuestionInput) -> str:
    for speaker, text in reversed(inp.history):
        if speaker == "candidate":
            return text
    return ""


RESERVE_TOPICS = 2
PROBE_MAX_WORDS = {1: 3, 3: 8}
# No follow-up after a negative answer.
_NEGATIVE = re.compile(r"\b(?:no|not|never|nothing|none|nobody|nowhere|without|neither|nor|cannot)\b|n't\b|\bno idea\b", re.I)
_NO_ANSWER = re.compile(r"\b(?:don'?t|do not|didn'?t|can'?t|cannot) (?:know|remember|think)\b|\bno idea\b|\bnot sure\b|\bno\b$", re.I)
# Follow-up questions
PROBES = ["Could you give me an example?", "Can you tell me a little more about that?", "Why is that?", "What makes you say that?"]
# Follow-ups that sound unnatural
PROBE_BAD = re.compile(r"""["'‘’“”]\w|\bwhat do you mean\b|\bdid you say\b|\bwhy did you say\b|\bwhat does\b.{0,30}\bmean\b|\byou said\b""", re.I)


def wants_probe(answer: str, part: int, probe_ok: bool) -> bool:
    """True if a very short answer may get a follow-up."""
    words = len(answer.split())
    text = answer.strip(" .")
    return (probe_ok and 1 <= words <= PROBE_MAX_WORDS.get(part, 3) and not _NO_ANSWER.search(text) and not _NEGATIVE.search(text))


def choose_mode(inp: NextQuestionInput, test_id: str = "") -> str:
    if wants_probe(last_answer(inp), inp.part, inp.probe_ok):
        return "probe"
    if inp.part == 3:
        return "discussion"
    answer = last_answer(inp)
    words = len(answer.split())
    if inp.question_number < 2 or words < PERSONAL_MIN_WORDS:
        return "bank"
    if re.search(r"\b(no|not|don't|never|hate|dislike)\b", answer, re.I) and words < 15:
        return "bank"
    roll = fnv_hash(f"{test_id}:{inp.topic}:{inp.question_number}") if test_id else random.random()
    return "personal" if roll < AI_NEW_QUESTION_SHARE else "bank"


def part3_angle(inp: NextQuestionInput, test_id: str = "") -> str:
    seed = test_id or inp.cue_card or inp.topic
    order = sorted(PART3_ANGLES, key=lambda a: fnv_hash(seed + a))
    return order[(inp.question_number - 1) % len(order)]


def asked_in_test(inp: NextQuestionInput) -> list[str]:
    out = list(dict.fromkeys(
        list(inp.asked) + [question_part(t) for s, t in inp.history if s == "examiner" and "?" in t]))
    return out


def build_prompt(inp: NextQuestionInput, mode: str, test_id: str = "") -> str:
    recent = inp.history[-HISTORY_LIMIT:]
    history = "\n".join(f"{'Examiner' if s == 'examiner' else 'Candidate'}: {t or '(no answer)'}" for s, t in recent)
    known = inp.known[-MAX_FACTS:]
    earlier = ""
    if len(known) < 3:
        old = [t for s, t in inp.history[:-HISTORY_LIMIT] if s == "candidate" and len(t.split()) >= 5][-EARLIER_ANSWERS:]
        earlier = "\n".join(f"- {t[:150]}" for t in old)
    memory = ""
    if known:
        memory += "\nKnown about the candidate (told earlier in the test; never ask for these again):\n" + "\n".join(f"- {f}" for f in known) + "\n"
    if earlier:
        memory += f"\nWhat the candidate said earlier in the test:\n{earlier}\n"
    asked_list = asked_in_test(inp)
    asked = "\n".join(f"- {a}" for a in asked_list) if asked_list else "- (none yet)"

    if mode == "probe":
        return (f'This is Part {inp.part} of the IELTS Speaking test. Topic: "{inp.topic}". The candidate has just given a very short answer.\n'
                f"Conversation so far:\n{history}\n\n"
                "Ask ONE short, natural follow-up that invites them to say a little more, like a real examiner. Vary the kind: sometimes an example "
                '("Could you give me an example?"), sometimes a little more detail ("Can you tell me a little more about that?"), '
                'only sometimes a reason ("Why is that?"). If a recent question already started with "Why", do not start with "Why" again. '
                "It must fit their LAST answer and use only what they actually said. Never ask what a word means, never quote their words, never ask "
                '"why did you say yes/no". Do not comment on the answer, do not praise it, do not repeat an earlier question. '
                "Under 12 words, exactly one question mark.\n"
                'Reply as JSON: {"reply": "answer", "pick": null, "say": "<the follow-up>", "facts": []}')

    if inp.part == 1:
        intro = (f'This is the first question on this topic. If you pick a bank question, the topic introduction is added for you. '
                 f'If you write your own question, introduce the topic briefly first, for example "Now let\'s move on to {lower_first(inp.topic)}."'
                 if inp.question_number == 1 else "Do not re-introduce the topic.")
        if mode == "personal":
            task = (f'Write a NEW follow-up question of your own, like a real examiner would. Pick one specific detail from the candidate\'s '
                    f'last answer (a place, activity, person or habit they mentioned) and ask about it, staying on the topic "{inp.topic}".\n'
                    "It must be a simple, everyday Part 1 question about the candidate's own life, habits, likes or experiences "
                    "(not an abstract or opinion-on-society question).\n"
                    "Use a specific word from the answer only if it is a clear, ordinary word that obviously fits (speech recognition can mishear words); "
                    "if any word looks odd, ask a general question about the topic instead.\n"
                    "Do not copy a bank question. If the last answer says no or gives nothing to build on, pick a bank question instead.")
        else:
            task = ("The question bank is a guide, not a script. First read the candidate's last answer.\n"
                    "- If it CLEARLY says no (they don't do / don't like / don't have the thing), do NOT pick any bank question that assumes "
                    "they do it, now or in the past. Write your own question asking why not, or about what they prefer instead.\n"
                    "- If it doesn't answer the question (off-topic or unclear), don't assume yes or no: simply pick the next bank question.\n"
                    "- Otherwise pick the bank question that follows most naturally. Bank questions are asked word for word, so never reword them.")
        bank = "\n".join(f"{i + 1}. {f}" for i, f in enumerate(inp.frames))
        return (f'This is Part 1 (interview). Current topic: "{inp.topic}". This is question {inp.question_number} of {inp.questions_on_topic} on this topic.\n'
                f"{intro}\n\nQuestion bank for this topic (from the examiner script):\n{bank}\n\nAlready asked in this test:\n{asked}\n"
                f"{memory}\nConversation so far:\n{history}\n\n{task}\nDo not repeat anything already asked or already answered. Keep it under 25 words.")

    angle = part3_angle(inp, test_id)
    frames = "\n".join(f"- {f}" for f in inp.frames)
    return (f'This is Part 3 (two-way discussion). The Part 2 task was: "{inp.cue_card}". Discussion theme: "{inp.topic}". '
            f"This is question {inp.question_number} of {inp.questions_on_topic}.\n\n"
            f"Example questions for this theme (for style and level only; do not simply copy them):\n{frames}\n\n"
            f"Already asked in Part 3:\n{asked}\n{memory}\nConversation so far:\n{history}\n\n"
            f"Write a NEW discussion question about the theme from this angle: {angle}.\n"
            "- Make it realistic for life in Bangladesh today, and connect it to something the candidate said in Part 2 or earlier where it fits "
            "naturally (without quoting them at length). Like a real examiner, say \"in your country\" or \"where you live\" rather than naming Bangladesh.\n"
            "- It must be about people and society in general, not the candidate's personal life, and invite an opinion with reasons.\n"
            "- If the candidate's last answer was very short (one sentence), you may instead ask a short follow-up that pushes them to develop it, "
            'e.g. "Why do you think that is?" or "Can you give an example?".\n'
            "- Use plain, spoken, everyday English, the way a real examiner talks. Short sentences, common words. No jargon or report words "
            '(not "sustainable", "infrastructure", "initiatives", "implement", "overall quality of life").\n'
            "- Mostly OPEN questions that begin with How, What, In what ways, Which or What kinds of. Examples of the style: "
            '"How common is that?", "Has that changed over the years?", "What do people think about that?", '
            '"Is it different for older people?". At most one question in three may begin with "Do you think", '
            "so if a recent question did, do not.\n"
            "- Take nothing for granted. Never say or imply that something is true, popular, changing, preferred or a problem unless "
            'the candidate said so. Use "Why" only about something the candidate actually said; otherwise ask whether or how first '
            '(first find out whether it happens or how people feel about it).\n'
            "- Each question must open a DIFFERENT aspect of the theme. Never ask again about the same thing as a recent question, "
            'even in other words (for example do not ask three times whether "preferences have changed").\n'
            "- Never name Dhaka, Bangladesh or any city or country. Say \"in your country\" or \"where you live\".\n"
            "- Do not suggest what the answer should be (no leading questions such as \"Do you think schools should teach...\"); ask openly.\n"
            "- Keep it clear and natural, under 22 words, and different from everything already asked.")


LEAD_IN = re.compile(r"^(?:(?:okay|ok|right|all right|alright|thank you|thanks|sure|great|good|well|so|now then)[,.!]?\s+)+", re.I)


def strip_lead_in(say: str) -> str:
    """Remove openings such as "Okay, thank you."."""
    rest = LEAD_IN.sub("", say, count=1).strip()
    return (rest[:1].upper() + rest[1:]) if rest and rest.count(" ") >= 2 and say.lower().startswith(("okay", "ok", "right", "all right", "alright", "thank", "sure", "great", "good", "now then")) else say


def spoken_line(js: dict, inp: NextQuestionInput) -> str:
    picked = None
    if inp.part == 1 and js.get("reply") != "repeat" and isinstance(js.get("pick"), int):
        i = js["pick"] - 1
        picked = inp.frames[i] if 0 <= i < len(inp.frames) else None
    if not picked:
        say = strip_lead_in(clean(js["say"])) if isinstance(js.get("say"), str) else ""
        return question_part(say) if say.count("?") > 1 else say
    return f"Now let's move on to {lower_first(inp.topic)}. {picked}" if inp.question_number == 1 else picked


def check_question(say: str, inp: NextQuestionInput, repeat: bool = False) -> str | None:
    words = len(say.split())
    if not say.strip().endswith("?"):
        return "not a question"
    if say.count("?") > 1:
        return "more than one question"
    if words > MAX_WORDS[inp.part]:
        return "too long"
    if words < 3:
        return "too short"
    if PRAISE.search(say.strip()):
        return "comments on the answer"
    if BANNED.search(say) and not BANNED.search(" ".join(inp.frames)):
        return "sensitive subject"
    if inp.part == 3 and PART3_BAD.search(say) and not PART3_BAD.search(" ".join(inp.frames)):
        return "names a place or uses report-style wording"
    if not repeat:
        said = [t for sp, t in inp.history if sp == "candidate"][-3:]
        odd = unverified_echoes(say, said)
        if odd:
            return f"repeats a word from the answer that may be misheard ({', '.join(odd[:3])})"
    q = question_part(say)
    if inp.part == 3 and not repeat:
        recent3 = [question_part(t) for sp, t in inp.history if sp == "examiner" and "?" in t][-3:]
        if q.lower().startswith("do you think") and any(r.lower().startswith("do you think") for r in recent3[-2:]):
            return "too many 'Do you think' questions in a row"
        theme = set(aspect_words(f"{inp.topic} {inp.cue_card}"))
        new_words = aspect_words(q)
        for r in recent3:
            old_words = set(aspect_words(r))
            shared = [w for w in new_words if w in old_words]
            # sharing only the theme's words is expected, not a repeat
            if len(new_words) >= 2 and len(shared) >= 2 and len(shared) / len(new_words) >= 0.7 and set(shared) - theme:
                return "asks about the same aspect as a recent question"
    if not repeat and restates_last_question(say, inp):
        return "restates the question just asked"
    previous = list(inp.asked) + [t for s, t in inp.history if s == "examiner"]
    if not repeat and any(similarity(q, question_part(p)) >= 0.7 for p in previous):
        return "repeats an earlier question"
    return None


def fallback_question(inp: NextQuestionInput) -> str:
    previous = [question_part(p) for p in list(inp.asked) + [t for s, t in inp.history if s == "examiner"]]

    def fresh(q: str) -> bool:
        return not any(similarity(question_part(q), p) >= 0.6 for p in previous)

    said = " ".join(t for s, t in inp.history if s == "candidate")

    def usable(q: str) -> bool:
        return fresh(q) and not already_answered(q, said)

    if usable(inp.fallback):
        return inp.fallback
    # "" means no question is left.
    return next((f for f in inp.frames if usable(f)), "")


# Repeated-meaning check (second LLM call)
SEMANTIC_SYSTEM = (
    "You help an IELTS speaking examiner avoid asking something that has already been covered. "
    "A proposed question is COVERED only if (a) it asks for the same information as a question already asked, even in different words "
    '(for example "Why do traffic jams happen?" and "What are the main causes of congestion?"), or (b) it asks for a specific fact the '
    "candidate has already clearly stated (for example they said they get up at 6 a.m. and the question asks what time they get up, "
    "or they listed interviews and exams and the question asks which events matter). "
    "A question that asks the candidate to explain, give reasons or an example, or say more about something they mentioned is NOT covered. "
    "When unsure, it is NOT covered. Reply only with JSON.")
SEMANTIC_TIMEOUT_S = 4.0
SAID_LIMIT = 6
ASKED_LIMIT = 14


async def _ask_llm(llm, system: str, prompt: str):
    """Call the LLM with a short timeout."""
    try:
        return await llm(system, prompt, timeout=SEMANTIC_TIMEOUT_S)
    except TypeError:
        return await llm(system, prompt)


async def covered_questions(inp: NextQuestionInput, llm, questions: list[str]) -> set[int]:
    """Indexes of questions already covered; empty if the LLM fails."""
    said = [t for s_, t in inp.history if s_ == "candidate"][-SAID_LIMIT:]
    asked = asked_in_test(inp)[-ASKED_LIMIT:]
    if not questions or not (said or asked):
        return set()
    prompt = ("Questions already asked in this test:\n" + ("\n".join(f"- {a}" for a in asked) or "- (none)") +
              "\n\nWhat the candidate has said so far (speech recognition, may contain errors):\n" +
              ("\n".join(f"- {t[:300]}" for t in said) or "- (nothing yet)") +
              "\n\nProposed next questions:\n" + "\n".join(f"{i + 1}. {q}" for i, q in enumerate(questions)) +
              '\n\nReply as JSON: {"covered": [<numbers of the proposed questions that are COVERED>]}')
    js = await _ask_llm(llm, SEMANTIC_SYSTEM, prompt)
    nums = js.get("covered") if isinstance(js, dict) else None
    if not isinstance(nums, list):
        return set()
    return {n - 1 for n in nums if isinstance(n, int) and 1 <= n <= len(questions)}


def _relevance(question: str, answer: str) -> int:
    """Key words shared with the last answer."""
    return len(set(content_words(question)) & set(content_words(answer)))


async def pick_fallback(inp: NextQuestionInput, llm) -> str:
    """Best unused bank question, or ""."""
    previous = [question_part(p) for p in list(inp.asked) + [t for s_, t in inp.history if s_ == "examiner"]]
    said = " ".join(t for s_, t in inp.history if s_ == "candidate")
    pool = [q for q in inp.frames if not any(similarity(question_part(q), p) >= 0.6 for p in previous) and not already_answered(q, said)]
    if inp.fallback and inp.fallback not in pool and inp.fallback not in inp.frames \
            and not any(similarity(question_part(inp.fallback), p) >= 0.6 for p in previous):
        pool.append(inp.fallback)
    different = [q for q in pool if not restates_last_question(q, inp)]
    pool = different or pool
    if not pool:
        return ""
    last = last_answer(inp)
    ranked = sorted(pool, key=lambda q: -_relevance(q, last))
    head = ranked[:5]
    covered = await covered_questions(inp, llm, head)
    fresh = [q for i, q in enumerate(head) if i not in covered] + ranked[5:]
    return fresh[0] if fresh else ""


MARKS_ANSWER = re.compile(r"\b(you said|you mentioned|your answer|that is (?:good|interesting)|that's (?:good|interesting))\b", re.I)


def last_examiner_question(inp: NextQuestionInput) -> str:
    for speaker, text in reversed(inp.history):
        if speaker == "examiner" and "?" in text:
            return question_part(text)
    return ""


def restates_last_question(question: str, inp: NextQuestionInput) -> bool:
    """True if it repeats the question just answered."""
    last = last_examiner_question(inp)
    if inp.part != 1 or not last or not last_answer(inp):
        return False
    if question_part(question).lower().startswith("why") and not last.lower().startswith("why"):
        return False                      # asking for the reason is a follow-up
    new, old = content_words(question_part(question)), set(content_words(last))
    shared = sum(1 for w in new if w in old)
    return len(new) >= 3 and shared >= 2 and shared / len(new) >= 0.5


def origin_of(say: str, frames: list[str]) -> str:
    q = question_part(say)
    best = max([0.0] + [similarity(q, f) for f in frames])
    return "bank" if best >= 0.8 else "reworded" if best >= 0.45 else "new"


def fallback_probe(inp: NextQuestionInput) -> str:
    """A safe follow-up not used recently."""
    recent = [question_part(t) for s, t in inp.history if s == "examiner"][-4:]
    pool = [p for p in PROBES if p not in recent] or PROBES
    if any(r.lower().startswith("why") for r in recent):
        pool = [p for p in pool if not p.lower().startswith("why")] or pool
    return pool[0]


# Words ignored when comparing Part 3 questions
_GENERIC = ("people country countries year years life society change changes changed different better important today nowadays future "
            "past think ways place thing reason many young older general over more most").split()


def aspect_words(question: str) -> list[str]:
    """Words that show what a question is about."""
    generic = {_stem(w) for w in _GENERIC} | set(_GENERIC)
    return [w for w in (x.split("'")[0] for x in content_words(question)) if w and w not in generic and _stem(w) not in generic]


async def why_not(say: str, inp: NextQuestionInput, llm: JsonLLM, repeat: bool = False) -> str | None:
    """Why the LLM's question cannot be asked, or None."""
    reason = check_question(say, inp, repeat=repeat)
    if reason or repeat:
        return reason
    if inp.part == 1 and origin_of(say, inp.frames) == "bank" \
            and already_answered(question_part(say), " ".join(t for sp, t in inp.history if sp == "candidate")):
        return "already answered by the candidate"
    if 0 in await covered_questions(inp, llm, [question_part(say)]):
        return "already asked or answered (meaning check)"
    return None


def retry_note(say: str, reason: str, part: int) -> str:
    how = ("begin with How, What, In what ways or Which, about a different aspect of the theme" if part == 3
           else "ask about something new on this topic, or pick another bank question")
    return f'\n\nYour previous question was not accepted ({reason}): "{say}". Write a DIFFERENT question: {how}.'


async def next_question(inp: NextQuestionInput, llm: JsonLLM, test_id: str = "") -> NextQuestion:
    mode = choose_mode(inp, test_id)
    js = await llm(SYSTEM, build_prompt(inp, mode, test_id))
    if mode == "probe":
        say = clean(js["say"]) if js and isinstance(js.get("say"), str) else ""
        ok = (say.endswith("?") and say.count("?") == 1 and 2 <= len(say.split()) <= 14 and not BANNED.search(say)
              and not PRAISE.search(say) and not MARKS_ANSWER.search(say) and not PROBE_BAD.search(say)
              and not unverified_echoes(say, [t for sp, t in inp.history if sp == "candidate"][-3:]))
        if ok:
            return NextQuestion(say, "ai", "probe")
        why = "the LLM did not answer in time" if not js else "the follow-up was not a clean short question"
        return NextQuestion(fallback_probe(inp), "script", "probe", why=why)
    say = spoken_line(js, inp) if js else ""
    if js and js.get("reply") == "redirect":
        say = say or "redirect"
    if not js or not say:
        return NextQuestion(fallback_question(inp), "script", "fallback", why="the LLM did not answer in time" if not js else "the LLM reply had no question")
    if js.get("reply") == "redirect":
        # Trust a redirect only for a short question.
        ans, q = last_answer(inp), last_examiner_question(inp)
        if q and "?" in ans and len(ans.split()) <= 14:
            return NextQuestion(f"{SCRIPT['offTopic']} {q}", "ai", "redirect", "redirect")
    facts = [f.strip()[:120] for f in js.get("facts", []) if isinstance(f, str) and len(f.strip()) > 2][:3] \
        if isinstance(js.get("facts"), list) else []
    # Repeat only if the candidate asked.
    repeat = js.get("reply") == "repeat" and is_repeat_request(last_answer(inp))
    rejected = await why_not(say, inp, llm, repeat)
    if rejected and not repeat:
        # One more try, told what was wrong, before using the bank
        js2 = await llm(SYSTEM, build_prompt(inp, mode, test_id) + retry_note(say, rejected, inp.part))
        say2 = spoken_line(js2, inp) if js2 and js2.get("reply") != "redirect" else ""
        if say2 and not await why_not(say2, inp, llm):
            return NextQuestion(say2, "ai", origin_of(say2, inp.frames), "answer", facts)
    if rejected:
        return NextQuestion(await pick_fallback(inp, llm), "script", "fallback", facts=facts, why=f"LLM question rejected: {rejected}")
    return NextQuestion(say, "ai", "repeat" if repeat else origin_of(say, inp.frames),
                        "repeat" if repeat else "answer", facts)


async def rephrase_question(question: str, llm: JsonLLM) -> str:
    js = await llm(REPHRASE_SYSTEM, f"Question: {question}")
    say = clean(js["say"]) if js and isinstance(js.get("say"), str) else ""
    ok = say.endswith("?") and say.count("?") == 1 and len(say.split()) <= 30 and not BANNED.search(say)
    return say if ok else question


# Test plan
def load_bank() -> dict:
    return json.loads(BANK_PATH.read_text(encoding="utf-8"))


# Months in Bangladesh when a seasonal topic is natural
SEASON_MONTHS = {"summer": (3, 4, 5, 6), "monsoon": (6, 7, 8, 9), "winter": (11, 12, 1, 2)}


def in_season(item: dict, month: int) -> bool:
    return item.get("season") not in SEASON_MONTHS or month in SEASON_MONTHS[item["season"]]


def choose_plan(bank: dict | None = None, rng: random.Random | None = None, month: int | None = None) -> dict:
    """Pick the Part 1 topics and one cue card that suit the time of year."""
    bank, rng = bank or load_bank(), rng or random.Random()
    month = month or time.localtime().tm_mon
    card = rng.choice([c for c in bank["cueCards"] if in_season(c, month)])
    used = {card["theme"]}
    topics = [t for t in bank["part1"] if len(t["questions"]) >= 3 and in_season(t, month)]
    picked: list[dict] = []

    def pick(pool):
        pool = [t for t in pool if t not in picked and t["theme"] not in used] or [t for t in pool if t not in picked]
        if not pool:
            return
        t = rng.choice(pool)
        picked.append(t)
        used.add(t["theme"])

    pick([t for t in topics if t["opening"]])
    others = [t for t in topics if not t["opening"]]
    for pool in rng.sample([[t for t in others if t["local"]], [t for t in others if not t["local"]]], 2):
        pick(pool or others)
    for _ in range(RESERVE_TOPICS):
        pick(others)

    part1 = []
    for t in picked:
        first, rest = t["questions"][0], list(t["questions"][1:])
        rng.shuffle(rest)
        part1.append({"topic": t["topic"], "questions": [first] + rest})
    p3 = list(card["part3"])
    rng.shuffle(p3)
    return {"part1": part1, "cueCard": card, "part3": {"topic": card["discussionTopic"], "questions": p3}}
