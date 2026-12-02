"""Runs one live speaking test: decides what the examiner says and saves the record."""
from __future__ import annotations

import array
import asyncio
import json
import logging
import os
import random
import re
import time
import wave
from pathlib import Path
from typing import Awaitable, Callable

from worker.examiner import llm as llm_module
from worker.examiner import rules, scoring
from worker.examiner.llm import generate_json
from worker.examiner.answered import content_words
from worker.examiner.intents import finish_answer, is_done_talking, is_finish_request
from worker.examiner.naturalness import AckPicker
from worker import load_guard
from worker.examiner.pacing import wait_seconds
from worker.examiner.rules import SCRIPT, NextQuestionInput
from worker.examiner.vocab import unverified_echoes
from worker.examiner.speech import (NOT_NAMES, extract_call_name, is_change_request, is_noise, is_off_topic_question,
                                    is_repeat_request, strip_foreign)

RUNS = Path(__file__).resolve().parent.parent / "runs"
log = logging.getLogger("speaking.session")
Send = Callable[[dict], Awaitable[None]]

# Test phases
INTRO, NAME, PART1, PART2_INTRO, PART2_PREP, PART2_SPEAK, PART2_FOLLOWUP, PART3, DONE = (
    "intro", "name", "part1", "part2_intro", "part2_prep", "part2_speak", "part2_followup", "part3", "done")


def _env_int(key: str, default: int) -> int:
    return int(os.getenv(key, default))


def timings() -> dict:
    """Test timings in seconds; each can be set by an environment variable."""
    t = rules.TIMING
    return {"p1_min": _env_int("PART1_MIN_S", 270), "p1_max": _env_int("PART1_MAX_S", 340),
            "prep": _env_int("PART2_PREP_S", t["part2"]["prepare"]), "speak": _env_int("PART2_SPEAK_S", t["part2"]["speak"]),
            "p3_min": _env_int("PART3_MIN_S", 270), "p3_max": _env_int("PART3_MAX_S", 340),
            "total_max": _env_int("TEST_MAX_S", 960)}


CORE_TOPICS = 3  # planned Part 1 topics; the rest are spares
MIN_Q_PER_TOPIC = 3  # follow-ups do not count
MIN_TOPIC_SLICE_S = 60
RESERVE_SLICE_S = 50


PART3_FOLLOW_UPS = ["Why do you think that is?", "Can you give an example?"]

MAX_RECORDING_S = 1800  # microphone audio kept per test
STUCK_VOICE_S = 20  # give up on a missed "speech stopped" signal
VOICE_RMS = 0.012  # loudness that counts as speech
LINE_START_MAX_S = 45  # longest wait for a line to start playing
P2_REAL_WORDS = 4  # fewer words is not talking
P2_ENOUGH_WORDS = 12  # fewer words: no follow-up question
DONE_TALKING_PAUSE_S = 1.5  # pause after "that's all"
LATE_BEFORE_S = 6.0  # late answer: may start this long before the question ends
LATE_CUE_VOICE_S = 4.5  # the same, for turns starting with "so", "and"...
CONTINUATION_CUE = re.compile(r"^(?:so|and|also|because|but|then|plus|moreover|besides)\b", re.I)
LATE_VOICE_S = 1.8  # late answer: may start this soon after the question
ANSWER_CAP_QUIET_S = 2.0  # cut a long answer only while still talking
QUIET_BEFORE_REPLY_S = 1.0  # silence needed before the examiner replies
VOICE_GRACE_S = 2.0  # silence needed before Part 2 prompts
P2_FINISH_SENTENCE_S = 10  # extra time to finish at two minutes
P2_TRANSCRIPT_WAIT_S = 2.5  # wait for the last words to be transcribed
PART3_GRACE_S = 25  # silence after Part 3 time before closing
SILENT_LIMIT = 3  # unanswered questions in a row before the test ends
SILENCE_PHASES = (INTRO, NAME, PART1, PART2_INTRO, PART2_FOLLOWUP, PART3)  # Part 2 talk has its own prompts
NAME_GIVEN = re.compile(r"\b(?:my (?:full )?name is|i am|i'm|this is|it is|it's)\s+[A-Za-z]{2,}", re.I)
META_TALK = re.compile(r"\b(conversation|discussion|you (?:say|said|mention\w*|told|talked?)|talk(?:ed|ing)? about|topic)\b", re.I)
_QSTOP = {"what", "about", "would", "could", "your", "that", "this", "there", "their", "with", "have", "does", "tell",
          "much", "more", "also", "other", "think", "like", "when", "which", "from", "been", "were", "them", "they",
          "then", "these", "those", "some", "time", "why", "how", "mention", "mentioned", "said", "talk", "talked"}


def nq_origin(nq) -> str:
    return f"{nq.source}:{nq.origin}"


def _grounded(question: str, talk: str, card: str) -> bool:
    """True if the question uses words from the talk or the cue card."""
    have = set(re.findall(r"[a-z']{4,}", f"{talk} {card}".lower()))
    return any(w in have for w in re.findall(r"[a-z']{4,}", question.lower()) if w not in _QSTOP)


def extract_name(text: str) -> str:
    """The name to call the candidate, or "" if unsure."""
    m = re.search(r"(?:call me|my name is|i am|i'm|it's|this is)\s+([A-Za-z][A-Za-z'-]+)", text, re.I)
    if m and m.group(1).lower() not in NOT_NAMES:
        return m.group(1).capitalize()
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
    names = [w for w in words if w.lower() not in NOT_NAMES]
    return names[0].capitalize() if len(words) <= 4 and 0 < len(names) <= 2 else ""


class ExamSession:
    def __init__(self, send: Send, clock=time.monotonic, seed: int | None = None, llm=generate_json,
                 plan: dict | None = None, hour: int | None = None):
        self.send, self.clock = send, clock
        self.cfg = timings()
        rng = random.Random(seed)
        self.plan = plan or rules.choose_plan(rng=rng)
        self.hour = time.localtime().tm_hour if hour is None else hour
        self.test_id = str(rng.random())[2:10]
        self.can_skip = False         # next_part is for testing: never for a student's browser
        self.on_done = None           # called once the finished test is saved
        self.device = ""
        self.external_user_id = ""
        self.end_reason = ""  # completed, ended_by_candidate, off_topic, no_response, skipped_to_end, aborted
        self.status = "created"  # created, running, completed, aborted or failed
        self.phase = INTRO
        self.muted = True  # microphone ignored
        self.bot_speaking = False
        self._bot_since = 0.0
        self.quiet_until = 0.0  # ignore the microphone briefly after the examiner
        self.started = False
        self.task = None  # voice pipeline task
        self.stt = None  # told the last question as a hint
        self.log: list[dict] = []
        self.mic_chunks, self.mic_rms = 0, 0.0
        self._mic_pcm = bytearray()  # recording
        self.t0 = clock()
        self._phase_start = clock()
        self._ticker: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        # Conversation
        self.history: list[tuple[str, str]] = []
        self.asked: list[str] = []
        self.known: list[str] = []
        self.name = ""
        self.topic_idx = 0
        self.q_in_topic = 0
        self.q_target = 5
        self.last_question = ""
        self.part3_q = 0
        self.long_turn: list[str] = []
        self.long_turn_last = 0.0
        self.p2_nudges = 0  # Part 2 silence prompts given
        self._bot_stopped_at = 0.0
        # Part 2 silence limits (seconds)
        self.p2_silence_s = float(os.getenv("PART2_SILENCE_S", "6"))
        self.p2_remind_s = float(os.getenv("PART2_REMIND_S", "5"))
        self.p2_giveup_s = float(os.getenv("PART2_GIVEUP_S", "5"))
        self.p2_early_s = float(os.getenv("PART2_EARLY_STOP_S", "4"))
        self.p2_early_giveup_s = float(os.getenv("PART2_EARLY_GIVEUP_S", "6"))
        self._p2_time_said = False
        self._end_task: asyncio.Task | None = None
        self.await_audio = False
        self.silence_s = float(os.getenv("SILENCE_S", "10"))
        self._said_at = 0.0
        self._repeated = False         # the current question was repeated after silence
        self._unanswered = 0
        # Waiting time before replying (seconds)
        self.pause_s = float(os.getenv("ANSWER_PAUSE_S", "2.2"))
        self.p3_pause_s = float(os.getenv("PART3_PAUSE_S", "3.0"))
        self.other_pause_s = float(os.getenv("OTHER_PAUSE_S", "1.8"))
        self.extra_s = float(os.getenv("INCOMPLETE_EXTRA_S", "2.0"))
        self.short_extra_s = float(os.getenv("SHORT_ANSWER_EXTRA_S", "1.5"))
        self.think_extra_s = float(os.getenv("THINKING_EXTRA_S", "4.0"))
        self.max_wait_s = float(os.getenv("MAX_WAIT_S", "10.0"))
        self.adaptive_wait = os.getenv("ADAPTIVE_WAIT", "1") == "1"
        self.acks = AckPicker(rng, float(os.getenv("EXAMINER_ACK_PROB", "0.12")), int(os.getenv("EXAMINER_ACK_GAP", "3")))
        self._raw_llm = llm
        self.llm_error = ""
        self.llm = self._interruptible_llm
        self._interruptible = False  # LLM is writing: new speech can still cancel it
        self._tick_errors = 0
        self.topic_t0, self.topic_slice = 0.0, 90.0
        self._last_was_probe = False  # follow-up limits
        self._probes_in_topic = 0
        self._since_probe = 99
        self._p1_probes = 0
        self.confirm_end = False  # waiting for "finish or continue?"
        self.finish_unclear = 0
        self.off_topic_count = 0
        self.off_topic_limit = int(os.getenv("OFFTOPIC_LIMIT", "3"))
        self._change_declined: tuple[str, str] | None = None  # question where a topic change was refused
        self._pending: list[str] = []
        self._pause_task: asyncio.Task | None = None
        self._responding = False
        self._user_active, self._user_active_since = False, 0.0
        self.speech_s = 0.0  # time the candidate was heard speaking
        self.assessment: dict | None = None
        self._score_task: asyncio.Task | None = None
        # Longest answer (seconds)
        self.answer_cap = {PART1: float(os.getenv("PART1_MAX_ANSWER_S", "60")), PART3: float(os.getenv("PART3_MAX_ANSWER_S", "90"))}
        self._answer_since: float | None = None
        self._cut_next = False
        self._late_continuation = False  # next turn belongs to the previous answer
        self._line_due: float | None = None  # line queued but not yet heard
        self._mic_limit = int(float(os.getenv("MAX_RECORDING_S", MAX_RECORDING_S)) * 16000 * 2)
        self.recording_truncated = False
        self._wav_saved = 0  # bytes of the recording already on disk
        self._wav = None  # open recording while the test runs
        self.save_every_s = float(os.getenv("SAVE_EVERY_S", "30"))  # so a crash loses little
        self._saved_at = clock()
        self._run_path: Path | None = None
        self._last_loud_at = -1e9
        self._last_voice_at = -1e9
        self._voice_ended_at: float | None = None  # when the candidate last stopped speaking
        self._reply_since: float | None = None     # the same, for the answer being replied to

    # Events and run log
    def listening_blocked(self) -> bool:
        """True while the examiner speaks, so it does not hear itself."""
        if self.bot_speaking and self.clock() - self._bot_since > 30:  # never lock the microphone for good
            self.bot_speaking = False
        return self.bot_speaking or self.clock() < self.quiet_until

    def _line_waiting(self) -> bool:
        return self._line_due is not None and self.clock() - self._line_due < LINE_START_MAX_S

    def bot_started(self) -> None:
        self._line_due = None
        self.bot_speaking = True
        self._bot_since = self.clock()

    def bot_stopped(self, tail: float = 0.7) -> None:
        self.bot_speaking = False
        self._answer_since = None
        self._bot_stopped_at = self.clock()
        self.quiet_until = self.clock() + tail

    def note_audio(self, data: bytes) -> None:
        a = array.array("h", data[: len(data) // 2 * 2])
        self.mic_chunks += 1
        if len(self._mic_pcm) < self._mic_limit:
            self._mic_pcm.extend(data)
        else:
            self.recording_truncated = True
        if a:
            rms = (sum(x * x for x in a) / len(a)) ** 0.5 / 32768
            if rms >= VOICE_RMS:
                self._last_loud_at = self.clock()
            self.mic_rms = max(rms, self.mic_rms * 0.85)

    async def emit(self, event: dict) -> None:
        event = {**event, "t": round(self.clock() - self.t0, 2), "at": round(time.time(), 2)}
        self.log.append(event)
        if event.get("type") in ("transcript", "note", "ignored", "phase", "done"):
            what = event.get("role") or event.get("type")
            text = event.get("text") or event.get("phase") or ""
            log.info("[%s] %s %s: %s", self.device or self.test_id[:4], event.get("phase") or "-", what, str(text)[:200])
        await self.send(event)

    async def say(self, text: str, origin: str = "script", why: str = "") -> None:
        """Show and speak an examiner line; `origin` records where it came from."""
        from pipecat.frames.frames import TTSSpeakFrame

        self.history.append(("examiner", text))
        self._answer_since, self._said_at = None, self.clock()
        if self.await_audio:
            self._line_due = self.clock()
        if self.stt is not None:
            self.stt.question_hint = text
        await self.emit({"type": "transcript", "role": "examiner", "text": text, "origin": origin, **({"why": why} if why else {})})
        await self.task.queue_frames([TTSSpeakFrame(text)])

    async def set_phase(self, phase: str, **extra) -> None:
        self.phase, self._phase_start = phase, self.clock()
        self.confirm_end = False
        await self.emit({"type": "phase", "phase": phase, "limit": self._limit(phase), **extra})

    def _limit(self, phase: str) -> int | None:
        c = self.cfg
        return {PART1: c["p1_max"], PART2_PREP: c["prep"], PART2_SPEAK: c["speak"], PART3: c["p3_max"]}.get(phase)

    def elapsed(self) -> float:
        return self.clock() - self._phase_start

    # Browser commands
    async def handle_control(self, msg: dict) -> None:
        action = msg.get("action")
        if action == "start" and not self.started:
            await self.start()
        elif action == "next_part" and self.started and self.can_skip:
            async with self._lock:
                await self.skip_part()
        elif action == "skip_prep" and self.started:
            async with self._lock:
                if self.phase == PART2_PREP:
                    await self.start_long_turn()
        elif action == "end":
            if self.started and self.phase != DONE:
                self._drop_pending()
                async with self._lock:
                    await self.close(reason="ended_by_candidate")
            elif self.phase != DONE:
                self.end_reason = self.end_reason or "ended_by_candidate"
                await self.finish()

    async def start(self) -> None:
        self.started, self.muted, self.status = True, False, "running"
        await self.set_phase(INTRO)
        self.last_question = "Can you tell me your full name, please?"
        await self.say(SCRIPT["greeting"](rules.EXAMINER, rules.time_of_day(self.hour)))
        self._ticker = asyncio.create_task(self._tick_loop())

    # Candidate turns
    def vad_started(self) -> None:
        self._user_active, self._user_active_since = True, self.clock()
        self._last_voice_at = self.clock()
        if self._answer_since is None and self.phase in (PART1, PART3) and not self.bot_speaking and not self.muted:
            self._answer_since = self.clock()
        if self._responding and self._interruptible and self._pause_task:
            # Still talking: drop the question being written.
            self._pause_task.cancel()
            self._pause_task = asyncio.create_task(self._answer_after_pause())

    def vad_stopped(self) -> None:
        if self._user_active:
            self.speech_s += self.clock() - self._user_active_since
        self._user_active = False
        self._last_voice_at = self.clock()

    def voice_ended(self) -> None:
        self._voice_ended_at = self.clock()

    async def on_audio(self) -> None:
        """Examiner audio arrived: record how long the candidate waited for this reply."""
        if self._reply_since is not None:
            waited, self._reply_since = self.clock() - self._reply_since, None
            await self.on_latency(waited)

    def _speaking_now(self) -> bool:
        # Loud audio also counts, as long talks send no new signal.
        return self._user_active and self.clock() - max(self._user_active_since, self._last_loud_at) < STUCK_VOICE_S

    async def on_candidate_turn(self, text: str) -> None:
        """Collect a finished turn; the reply comes after a pause."""
        text = strip_foreign(text.strip())
        if not text or self.phase == DONE:
            return
        if is_noise(text):
            await self.emit({"type": "ignored", "text": text, "why": "noise"})
            if self._pending and not self._responding and self.phase != PART2_SPEAK:
                self._restart_wait()
            return
        self._repeated, self._unanswered = False, 0
        await self.emit({"type": "transcript", "role": "user", "text": text})
        if self.phase == PART2_SPEAK and not self.confirm_end and not self._p2_started() and is_change_request(text):
            async with self._lock:
                if self.phase == PART2_SPEAK:
                    self.history.append(("candidate", text))
                    await self._handle_change_request()
            return
        done_talking = self.phase == PART2_SPEAK and is_done_talking(text)
        if self.phase == PART2_SPEAK and not self.confirm_end and (done_talking or not is_finish_request(text)):
            was_talking = self._p2_started()
            self.long_turn.append(text)
            if was_talking or len(text.split()) >= 3:
                self.long_turn_last = self.clock()
            if done_talking:
                self._end_task = asyncio.create_task(self._end_talk_soon())
            return
        if self._is_late_continuation(text):
            self._late_continuation = True
            await self.emit({"type": "note", "text": "the candidate was still finishing the previous answer: it is added to that answer, not taken as the reply to the new question"})
        self._pending.append(text)
        if self._responding:
            if self._interruptible and self._pause_task:
                self._pause_task.cancel()
                self._pause_task = asyncio.create_task(self._answer_after_pause())
            return
        self._restart_wait()

    def _is_late_continuation(self, text: str) -> bool:
        """True if this turn still belongs to the previous answer."""
        if self.phase not in (PART1, PART3) or not self.last_question or self._pending or not self._bot_stopped_at:
            return False
        words = text.split()
        gap = self._user_active_since - self._bot_stopped_at
        cue = bool(CONTINUATION_CUE.match(text.strip()))
        if len(words) < (3 if cue else 10) or not -LATE_BEFORE_S <= gap < (LATE_CUE_VOICE_S if cue else LATE_VOICE_S):
            return False
        prev = next((t for who, t in reversed(self.history) if who == "candidate"), "")
        asked = {w for w in content_words(self.last_question)}
        said = set(content_words(text))
        return bool(prev) and not (said & asked) and bool(said & set(content_words(prev)))

    def _restart_wait(self) -> None:
        if self._pause_task and not self._responding:
            self._pause_task.cancel()
        self._pause_task = asyncio.create_task(self._answer_after_pause())

    def test_mode(self) -> None:
        """No waits or acknowledgements, for scripted checks."""
        self.pause_s = self.p3_pause_s = self.other_pause_s = self.extra_s = 0.0
        self.short_extra_s = self.think_extra_s = 0.0
        self.max_wait_s = 60.0
        self.acks.probability = 0.0

    def _why(self, nq) -> str:
        """Why a scripted question was used."""
        if nq.why.startswith("the LLM did not answer") and self.llm_error:
            return f"the LLM did not answer: {self.llm_error}"
        return nq.why

    async def _interruptible_llm(self, *args, **kwargs):
        self._interruptible = True
        try:
            out = await self._raw_llm(*args, **kwargs)
            if not out:
                self.llm_error = llm_module.last_error
            return out
        finally:
            self._interruptible = False

    def _wait_for(self, text: str) -> float:
        base = {PART1: self.pause_s, PART3: self.p3_pause_s}.get(self.phase, self.other_pause_s)
        return wait_seconds(text, base, short_extra=self.short_extra_s if self.phase in (PART1, PART3, PART2_FOLLOWUP) else 0.0,
                            unfinished_extra=self.extra_s, think_extra=self.think_extra_s,
                            max_wait=self.max_wait_s, adaptive=self.adaptive_wait)

    async def settle(self) -> None:
        """Wait until the examiner has replied."""
        while self._pause_task and not self._pause_task.done():
            await asyncio.wait([self._pause_task])

    async def _answer_after_pause(self) -> None:
        try:
            await asyncio.sleep(self._wait_for(" ".join(self._pending)))
            # Never reply while the candidate is talking.
            while self._speaking_now() or self.clock() - self._last_voice_at < QUIET_BEFORE_REPLY_S:
                await asyncio.sleep(0.2)
        except asyncio.CancelledError:
            return
        text, self._pending = " ".join(self._pending).strip(), []
        if not text or self.phase == DONE:
            return
        self._responding = True
        self._reply_since, self._voice_ended_at = self._voice_ended_at, None
        try:
            async with self._lock:
                await self._respond(text)
        except Exception as e:
            log.exception("examiner turn failed")
            await self.emit({"type": "note", "text": f"error in this turn: {type(e).__name__}: {e}"[:300]})
            try:
                await self.say(SCRIPT["recover"])
            except Exception:
                log.exception("could not even say the recovery line")
        except asyncio.CancelledError:
            # Cancelled while writing the question: restore the answer.
            if self.history and self.history[-1] == ("candidate", text):
                self.history.pop()
            self._pending.insert(0, text)
        finally:
            self._responding = False

    # Finish requests and off-topic questions
    async def _ask_to_finish(self) -> None:
        self.confirm_end, self.finish_unclear = True, 0
        await self.emit({"type": "note", "text": "asked to finish: the examiner asks finish or continue"})
        await self.say(SCRIPT["finishAsk"])

    async def _answer_finish_question(self, text: str) -> None:
        choice = finish_answer(text)
        await self.emit({"type": "note", "text": f"answer to finish-or-continue: {choice}"})
        if choice == "unclear" and self.finish_unclear == 0:
            self.finish_unclear = 1
            await self.say(SCRIPT["finishUnclear"])
            return
        self.confirm_end = False
        if choice == "finish":
            await self.close(SCRIPT["finishDone"], reason="ended_by_candidate")
        elif self.phase == PART2_SPEAK:
            self.long_turn_last, self.p2_nudges, self._p2_time_said = self.clock(), 0, False
            await self.say(SCRIPT["finishContinueTalk"])
        else:
            await self.say(f"{SCRIPT['finishContinue']} {self.last_question}".strip())

    async def _handle_off_topic(self) -> None:
        """Remind, then warn, then end the test."""
        self.off_topic_count += 1
        n, limit = self.off_topic_count, self.off_topic_limit
        await self.emit({"type": "note", "text": f"irrelevant question {n} of {limit}" + (": ending the test" if n >= limit else "")})
        if n >= limit:
            await self.close(SCRIPT["offTopicEnd"], reason="off_topic")
        elif n == limit - 1:
            await self.say(f"{SCRIPT['offTopic']} {SCRIPT['offTopicWarn']} {self.last_question}".strip())
        else:
            await self.say(f"{SCRIPT['offTopic']} {self.last_question}".strip())

    async def _handle_change_request(self) -> None:
        """Refuse politely; if asked again for the same question, move on."""
        talk = self.phase == PART2_SPEAK
        asked = (self.phase, "" if talk else self.last_question)
        if self._change_declined == asked:
            self._change_declined = None
            await self.emit({"type": "note", "text": "asked again to change the topic: moving on"})
            if talk:
                await self.end_long_turn(gave_up=True)
            else:
                await self._move_on()
            return
        self._change_declined = asked
        await self.emit({"type": "note", "text": "asked to change the topic: refused"})
        await self.say(SCRIPT["noChangeTalk"] if talk else f"{SCRIPT['noChange']} {self.last_question}".strip())

    async def _respond(self, text: str) -> None:
        if self._late_continuation:
            # Add it to the previous answer, then ask the question again.
            self._late_continuation = False
            i = max((k for k, (who, _t) in enumerate(self.history) if who == "candidate"), default=None)
            if i is not None:
                self.history[i] = ("candidate", f"{self.history[i][1]} {text}")
            await self.say(self.last_question, origin="repeat")
            return
        self.history.append(("candidate", text))
        p = self.phase
        gave_name = p in (INTRO, NAME) and bool(extract_call_name(text) or (p == NAME and extract_name(text))
                                                or (p == INTRO and NAME_GIVEN.search(text)))
        if self.confirm_end:
            await self._answer_finish_question(text)
        elif is_finish_request(text) and p not in (DONE, PART2_PREP):
            await self._ask_to_finish()
        elif p not in (PART2_PREP, DONE) and is_repeat_request(text) and self.last_question:
            await self.repeat_question()
        elif p in (INTRO, NAME, PART1, PART2_FOLLOWUP, PART3) and not gave_name and self.last_question and is_change_request(text):
            await self._handle_change_request()
        elif p in (INTRO, NAME, PART1, PART2_FOLLOWUP, PART3) and not gave_name and self.last_question \
                and is_off_topic_question(text):
            await self._handle_off_topic()
        elif p == INTRO:
            called = extract_call_name(text)
            if called:
                self.name = called
                self.known.append(f"likes to be called {called}")
                await self.start_part1(f"Thank you, {called}. " + SCRIPT["part1Intro"])
            else:
                await self.set_phase(NAME)
                self.last_question = SCRIPT["callName"].replace("Thank you. ", "")
                await self.say(SCRIPT["callName"])
        elif p == NAME:
            self.name = extract_call_name(text) or extract_name(text)
            if self.name:
                self.known.append(f"likes to be called {self.name}")
            lead = f"Thank you, {self.name}." if self.name else "Thank you."
            await self.start_part1(lead + " " + SCRIPT["part1Intro"])
        elif p == PART1:
            await self.part1_next(text)
        elif p == PART2_INTRO:
            await self.show_card()
        elif p == PART2_FOLLOWUP:
            await self.start_part3()
        elif p == PART3:
            await self.part3_next(text)

    def ack(self, answer: str, topic_change: bool = False) -> str:
        """A short "Okay." before a question, usually empty."""
        a = self.acks.pick(answer, topic_change)
        return f"{a} " if a else ""

    async def repeat_question(self) -> None:
        """Repeat the question (simpler words in Part 3)."""
        q = self.last_question
        if self.phase == PART3:
            q = await rules.rephrase_question(q, self.llm)
        await self.say(q, origin="rephrase" if self.phase == PART3 else "repeat")

    # Part 1
    def _topic(self) -> dict:
        return self.plan["part1"][self.topic_idx]

    async def start_part1(self, lead: str) -> None:
        await self.set_phase(PART1)
        self.topic_idx, self.q_in_topic = 0, 0
        await self.ask_bank_question(first_topic=True, lead=lead)

    async def ask_bank_question(self, first_topic: bool, lead: str = "") -> None:
        t = self._topic()
        self.topic_t0 = self.elapsed()
        self.topic_slice = self._slice_for_topic()
        self._last_was_probe = False
        self._probes_in_topic = 0
        self._since_probe += 1
        await self.emit({"type": "note", "text": f"Part 1 topic {self.topic_idx + 1} ({t['topic']}): about {self.topic_slice:.0f} s"
                                                 f" of {self.cfg['p1_max']} s, {self.elapsed():.0f} s used"})
        opener = (SCRIPT["topicFirst"] if first_topic else SCRIPT["topicNext"]) + f" {rules.lower_first(t['topic'])}."
        q = t["questions"][0]["text"]
        self.q_in_topic = 1
        self.asked.append(q)
        self.last_question = q
        await self.say(" ".join(x for x in (lead, opener, q) if x), origin="bank")

    def _p1_target(self) -> float:
        return (self.cfg["p1_min"] + self.cfg["p1_max"]) / 2

    def _slice_for_topic(self) -> float:
        """Seconds for this topic."""
        if self.topic_idx >= CORE_TOPICS:
            return RESERVE_SLICE_S
        return max(MIN_TOPIC_SLICE_S, (self._p1_target() - self.elapsed()) / (CORE_TOPICS - self.topic_idx))

    def _topic_done(self) -> bool:
        """True when the topic's time is used or answers dry up."""
        if self.q_in_topic < MIN_Q_PER_TOPIC:
            return False
        if self.elapsed() - self.topic_t0 >= self.topic_slice:
            return True
        said = [t for who, t in self.history if who == "candidate"][-2:]
        return self.q_in_topic >= 3 and len(said) == 2 and all(len(t.split()) <= 3 for t in said)

    def _probe_ok(self, part: int) -> bool:
        """Follow-ups are limited and never two in a row."""
        if self._last_was_probe or self._since_probe < 2:
            return False
        return part == 3 or (self._probes_in_topic < 1 and self._p1_probes < 3)

    async def _ask_probe(self, nq) -> None:
        """Ask a short follow-up."""
        self._last_was_probe = True
        self._probes_in_topic += 1
        self._p1_probes += 1 if self.phase == PART1 else 0
        self._since_probe = 0
        self.last_question = nq.say
        await self.say(nq.say, origin=nq_origin(nq), why=self._why(nq))

    async def part1_next(self, answer: str) -> None:
        c, el = self.cfg, self.elapsed()
        if el >= c["p1_max"] or (el >= self._p1_target() and self.q_in_topic >= MIN_Q_PER_TOPIC):
            await self.start_part2_intro()
            return
        probe = rules.wants_probe(answer, 1, self._probe_ok(1))
        if not probe and self._topic_done():
            await self.next_topic_or_part2(answer)
            return
        t = self._topic()
        frames = [q["text"] for q in t["questions"]]
        left = self.unasked(frames)
        if not left and not probe:
            await self.next_topic_or_part2(answer)
            return
        inp = NextQuestionInput(
            part=1, topic=t["topic"], frames=frames, asked=list(self.asked),
            question_number=self.q_in_topic + 1, questions_on_topic=self.q_target, history=list(self.history),
            fallback=left[0] if left else "", known=list(self.known), probe_ok=self._probe_ok(1))
        nq = await rules.next_question(inp, self.llm, self.test_id)
        if nq.origin == "probe":
            await self._ask_probe(nq)
            return
        if not nq.say:
            await self.next_topic_or_part2(answer)
            return
        if nq.reply == "redirect":
            await self._handle_off_topic()
            return
        self._last_was_probe = False
        self._since_probe += 1
        self.known.extend(f for f in nq.facts if f not in self.known)
        self.q_in_topic += 1
        self.asked.append(rules.question_part(nq.say))
        self.last_question = rules.question_part(nq.say)
        await self.say(self._lead(answer) + nq.say, origin=nq_origin(nq), why=self._why(nq))

    def unasked(self, frames: list[str]) -> list[str]:
        """Bank questions not asked yet."""
        prev = [rules.question_part(a) for a in self.asked]
        return [f for f in frames if not any(rules.similarity(rules.question_part(f), p) >= 0.6 for p in prev)]

    async def next_topic_or_part2(self, answer: str = "") -> None:
        nxt = self.topic_idx + 1
        if nxt >= len(self.plan["part1"]) or (nxt >= CORE_TOPICS and self.elapsed() >= self._p1_target() - 40):
            await self.start_part2_intro()
            return
        self.topic_idx = nxt
        await self.ask_bank_question(first_topic=False, lead=self._lead(answer, topic_change=True))

    # Part 2
    async def start_part2_intro(self) -> None:
        await self.set_phase(PART2_INTRO)
        self.last_question = SCRIPT["part2Intro"]
        await self.say("Thank you. " + SCRIPT["part2Intro"])

    async def show_card(self) -> None:
        card = self.plan["cueCard"]
        self.muted = True
        await self.set_phase(PART2_PREP, cue_card={"prompt": card["prompt"], "bullets": card["bullets"], "closing": card["closing"]})
        await self.say(f"{SCRIPT['part2Topic']} {rules.lower_first(card['prompt'])}")

    async def start_long_turn(self) -> None:
        self.muted = False
        self.long_turn, self.long_turn_last, self.p2_nudges = [], 0.0, 0
        self._p2_time_said = False
        card = self.plan["cueCard"]
        await self.set_phase(PART2_SPEAK, cue_card={"prompt": card["prompt"], "bullets": card["bullets"], "closing": card["closing"]})
        await self.say(SCRIPT["part2Start"])

    def _p2_started(self) -> bool:
        return sum(len(t.split()) for t in self.long_turn) >= P2_REAL_WORDS

    async def end_long_turn(self, gave_up: bool = False, time_up: bool = False, cut: bool = False) -> None:
        """End the talk and ask one follow-up question, or go to Part 3."""
        talk = " ".join(self.long_turn).strip()
        if talk:
            self.history.append(("candidate", talk))
        stop = SCRIPT["part2TimeUpCut"] if cut else SCRIPT["part2TimeUp"] if time_up else SCRIPT["part2Stop"]
        if len(talk.split()) < P2_ENOUGH_WORDS:
            if gave_up or not talk:
                await self.start_part3(lead=SCRIPT["part2Skip"])
            else:
                await self.start_part3(lead=f"{stop} {SCRIPT['part2MoveOn']}" if time_up else stop)
            return
        await self.set_phase(PART2_FOLLOWUP)
        card = self.plan["cueCard"]["prompt"]
        prompt = (f'Part 2 has just ended. The candidate talked about: "{card}".\n'
                  f"What they said (speech recognition, may contain errors): {talk}\n"
                  "Ask ONE short rounding-off question, as a real IELTS examiner does after Part 2 (under 12 words, ending with a "
                  "question mark). It must be about the MAIN subject of the topic, not a small incidental detail they happened to "
                  "mention (not a tea stall, a colour, a brand), be easy to answer in a sentence or two, and link to the candidate's "
                  'own life, habits, feelings or plans, for example "Do you often get stuck in traffic like that?", '
                  '"Do you still have it?", "Do you think you will go there again?", "Did you tell anyone about it?", '
                  '"Do many people in your country do this?". '
                  "Use only what they said; never add or assume any detail they did not mention, and never refer to "
                  'the conversation, the talk, or what they "said" or "mentioned". '
                  "Do not use a name or word they did not say. "
                  'Reply as JSON: {"say": "<the question>"}')
        js = await self.llm(rules.SYSTEM, prompt)
        q = rules.clean(js["say"]) if js and isinstance(js.get("say"), str) else ""
        follow_origin, follow_why = "ai:new", ""
        if (not q.endswith("?") or rules.BANNED.search(q) or q.count("?") != 1 or len(q.split()) > 14
                or META_TALK.search(q) or not _grounded(q, talk, card) or unverified_echoes(q, [talk])):
            why = "the LLM wrote nothing usable" if not q else "rejected: not a clean question or not about what was said"
            await self.emit({"type": "note", "text": f"no rounding-off question ({why}): thank them and go to Part 3"})
            await self.start_part3(lead=f"{stop} {SCRIPT['part2MoveOn']}" if time_up else stop)  # no question is better than a bad one
            return
        self.last_question = q
        await self.say(f"{stop} {q}", origin=follow_origin, why=follow_why)

    # Part 3
    async def start_part3(self, lead: str = "") -> None:
        card = self.plan["cueCard"]
        await self.set_phase(PART3)
        subject = card["topic"]
        first = self.plan["part3"]["questions"][0]
        self.part3_q = 1
        self._last_was_probe = False
        self.asked.append(first)
        self.last_question = first
        intro = f"{SCRIPT['part3Intro'](subject)} {SCRIPT['part3First']} {rules.lower_first(self.plan['part3']['topic'])}. {first}"
        await self.say(f"{lead} {intro}" if lead else intro, origin="bank")

    async def part3_next(self, answer: str) -> None:
        c, el = self.cfg, self.elapsed()
        total = self.clock() - self.t0
        target = (c["p3_min"] + c["p3_max"]) / 2
        if el >= c["p3_max"] or total >= c["total_max"] or (el >= target and self.part3_q >= 3):
            await self.close()
            return
        qs = self.plan["part3"]["questions"]
        probe = rules.wants_probe(answer, 3, self._probe_ok(3))
        left = self.unasked(qs) or self.unasked(PART3_FOLLOW_UPS)
        if not left and not probe:
            await self.close()
            return
        inp = NextQuestionInput(
            part=3, topic=self.plan["part3"]["topic"], frames=qs, asked=list(self.asked), question_number=self.part3_q + 1,
            questions_on_topic=8, history=list(self.history), cue_card=self.plan["cueCard"]["prompt"],
            fallback=left[0] if left else "", known=list(self.known), probe_ok=self._probe_ok(3))
        nq = await rules.next_question(inp, self.llm, self.test_id)
        if nq.origin == "probe":
            await self._ask_probe(nq)
            return
        if nq.reply == "redirect":
            await self._handle_off_topic()
            return
        say = nq.say
        if not say:
            generic = self.unasked(PART3_FOLLOW_UPS)
            say = generic[0] if generic else ""
        if not say:
            await self.close()
            return
        self._last_was_probe = False
        self._since_probe += 1
        self.known.extend(f for f in nq.facts if f not in self.known)
        self.part3_q += 1
        self.asked.append(rules.question_part(say))
        self.last_question = rules.question_part(say)
        await self.say(self._lead(answer) + say, origin=nq_origin(nq) if nq.say else "script:fallback", why=self._why(nq))

    async def close(self, line: str = "", reason: str = "completed") -> None:
        """Say the closing line, then end the test."""
        self.end_reason = self.end_reason or reason
        self.muted, self.confirm_end = True, False
        await self.say(line or SCRIPT["closing"])
        await self._wait_for_speech_to_end()
        await self.set_phase(DONE)
        await self.finish()

    async def _wait_for_speech_to_end(self, start_within: float = 5.0, at_most: float = 25.0) -> None:
        if not self.await_audio:
            return
        t0 = self.clock()
        while not self.bot_speaking and self.clock() - t0 < start_within:
            await asyncio.sleep(0.1)
        while self.bot_speaking and self.clock() - t0 < at_most:
            await asyncio.sleep(0.1)
        await asyncio.sleep(1.0)  # let the browser finish playing

    # Skip and timers
    def _drop_pending(self) -> None:
        """Drop the answer waiting for a reply."""
        if self._pause_task and not self._responding:
            self._pause_task.cancel()
        self._pending = []

    async def skip_part(self) -> None:
        self._drop_pending()
        p = self.phase
        if p in (INTRO, NAME):
            self.name = self.name or ""
            await self.start_part1(SCRIPT["part1Intro"])
        elif p == PART1:
            await self.start_part2_intro()
        elif p == PART2_INTRO:
            await self.show_card()
        elif p == PART2_PREP:
            await self.start_long_turn()
        elif p == PART2_SPEAK:
            await self.end_long_turn()
        elif p == PART2_FOLLOWUP:
            await self.start_part3()
        elif p == PART3:
            await self.close(reason="skipped_to_end")

    async def _tick_loop(self) -> None:
        try:
            while self.phase != DONE:
                await asyncio.sleep(0.5)
                limit = self._limit(self.phase)
                try:
                    await self.send({"type": "timer", "phase": self.phase, "elapsed": round(self.elapsed(), 1), "limit": limit,
                                     "mic_chunks": self.mic_chunks, "mic_rms": round(self.mic_rms, 4)})
                    async with self._lock:
                        self._checkpoint()
                        await self._on_tick(limit)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # one bad tick must not stop the timers
                    log.exception("timer tick failed")
                    self._tick_errors += 1
                    if self._tick_errors in (1, 10, 100):
                        await self.emit({"type": "note", "text": f"error in a timer tick ({self._tick_errors}): {type(e).__name__}: {e}"[:300]})
        except asyncio.CancelledError:
            pass

    def _lead(self, answer: str, topic_change: bool = False) -> str:
        """Words before the next question."""
        if self._cut_next:
            self._cut_next = False
            return "Okay, thank you. " if topic_change else SCRIPT["moveOn"] + " "
        return self.ack(answer, topic_change)

    async def _check_answer_cap(self) -> bool:
        """Politely cut an answer that is too long."""
        cap = self.answer_cap.get(self.phase)
        if not cap or self._answer_since is None or self.confirm_end or self._responding or self.listening_blocked():
            return False
        if self.clock() - self._answer_since < cap:
            return False
        if not (self._speaking_now() or self.clock() - self._last_voice_at < ANSWER_CAP_QUIET_S):
            return False
        await self.emit({"type": "note", "text": f"the answer has gone on for {self.clock() - self._answer_since:.0f} s (limit {cap:.0f} s): "
                                                 "the examiner ends it politely and moves on"})
        if self._pause_task:
            self._pause_task.cancel()
        text, self._pending = " ".join(self._pending).strip(), []
        self._answer_since, self._cut_next, self._responding = None, True, True
        try:
            await self._respond(text or "(a very long answer)")
        finally:
            self._cut_next, self._responding = False, False
        return True

    def _busy(self) -> bool:
        """True while either side is speaking or an answer is being handled."""
        return bool(self._pending or self._responding or self._speaking_now() or self.listening_blocked() or self._line_waiting())

    async def _check_silence(self) -> None:
        """No answer: repeat the question, then move on; end after several in a row."""
        if self.phase not in SILENCE_PHASES or self._busy():
            return
        if self.clock() - max(self._said_at, self._bot_stopped_at, self._last_voice_at, self._phase_start) < self.silence_s:
            return
        if self.confirm_end:
            self.confirm_end = False
            await self.say(f"{SCRIPT['finishContinue']} {self.last_question}".strip())
        elif not self._repeated:
            self._repeated = True
            await self.say(self.last_question, origin="repeat")
        else:
            self._repeated = False
            if self._last_voice_at < self._said_at:  # speech that was not recognised never ends the test
                self._unanswered += 1
            await self.emit({"type": "note", "text": f"no answer ({self._unanswered} of {SILENT_LIMIT} in a row)"})
            if self._unanswered >= SILENT_LIMIT:
                await self.close(reason="no_response")
            else:
                await self._move_on()

    async def _move_on(self) -> None:
        """Go to the next question without an answer."""
        if self.phase == PART1 and self.elapsed() < self.cfg["p1_max"]:
            await self.next_topic_or_part2()
        elif self.phase == PART3:
            left = self.unasked(self.plan["part3"]["questions"]) or self.unasked(PART3_FOLLOW_UPS)
            if not left:
                await self.close()
                return
            self.part3_q += 1
            self.asked.append(left[0])
            self.last_question = left[0]
            await self.say(f"{SCRIPT['part2MoveOn']} {left[0]}", origin="bank")
        else:
            await self.skip_part()

    async def _on_tick(self, limit) -> None:
        if self.clock() - self.t0 >= self.cfg["total_max"] and not self._busy():
            await self.close()
            return
        if self.phase in (PART1, PART3) and await self._check_answer_cap():
            return
        if self.phase == PART2_PREP and self.elapsed() >= limit:
            await self.start_long_turn()
        elif self.phase == PART2_SPEAK:
            if self.elapsed() >= limit:
                over = self.elapsed() - limit
                talking = self._speaking_now()
                if (talking or self.clock() - self._last_voice_at < P2_TRANSCRIPT_WAIT_S) and over < P2_FINISH_SENTENCE_S:
                    return
                await self.end_long_turn(time_up=True, cut=talking)
            else:
                await self._part2_silence_check()
        elif self.phase == PART3 and self.elapsed() >= (limit or 0) + PART3_GRACE_S:
            if not self._busy():
                await self.close(reason="no_response")
        else:
            await self._check_silence()

    async def _part2_silence_check(self) -> None:
        """Prompt a silent candidate in Part 2, then move on."""
        if self.p2_nudges >= 3 or self.confirm_end or self.listening_blocked() or self._line_waiting() or self._speaking_now():
            return
        if self.clock() - self._last_voice_at < VOICE_GRACE_S:
            return
        started = self._p2_started()
        # Count silence from the latest sound or event.
        since = max(self.long_turn_last, self._last_voice_at, self._bot_stopped_at, self._phase_start)
        quiet = self.clock() - since
        if started:
            need, line = (self.p2_early_giveup_s, None) if self._p2_time_said else (self.p2_early_s, SCRIPT["part2TimeMore"])
        elif self.p2_nudges == 0:
            need, line = self.p2_silence_s, SCRIPT["part2Prompt"]
        elif not self._p2_time_said:
            need, line = self.p2_remind_s, SCRIPT["part2Time"]
        else:
            need, line = self.p2_giveup_s, None
        if quiet < need:
            return
        if line is None:
            self.p2_nudges = 3
            await self.end_long_turn(gave_up=not started)
            return
        if line in (SCRIPT["part2Time"], SCRIPT["part2TimeMore"]):
            self._p2_time_said = True
        self.p2_nudges += 1
        await self.say(line)

    async def _end_talk_soon(self) -> None:
        """End the talk shortly after "that's all"."""
        try:
            await asyncio.sleep(DONE_TALKING_PAUSE_S)
            if self.phase != PART2_SPEAK or self.confirm_end:
                return
            if self._speaking_now() or self.clock() - self._last_voice_at < 1.2:
                return
            async with self._lock:
                if self.phase == PART2_SPEAK:
                    await self.emit({"type": "note", "text": "the candidate said they had finished: moving on"})
                    await self.end_long_turn()
        except asyncio.CancelledError:
            pass

    # Pipeline callbacks
    async def on_latency(self, seconds: float) -> None:
        load_guard.GUARD.record_delay(seconds)
        await self.emit({"type": "latency", "seconds": round(seconds, 2)})

    # End and save
    async def finish(self) -> Path | None:
        self._drop_pending()
        if self._ticker and self._ticker is not asyncio.current_task():  # do not cancel the current task
            self._ticker.cancel()
        self.muted = True
        self.end_reason = self.end_reason or "completed"
        self.status = "completed"
        await self.emit({"type": "done", "reason": self.end_reason})
        path = self.save()
        if self._score_task is None:
            self._score_task = asyncio.create_task(self._score())
        await asyncio.shield(self._score_task)  # a disconnect must not stop the scoring
        return path

    async def _score(self) -> None:
        """Rate the test, send the band, then close."""
        history = list(self.history)
        if self.phase == PART2_SPEAK and self.long_turn:  # ended during the talk
            history.append(("candidate", " ".join(self.long_turn)))
        try:
            llm = scoring.ask_llm if self._raw_llm is generate_json else self._raw_llm
            self.assessment = await scoring.assess(history, speech_s=self.speech_s, llm=llm)
        except Exception as e:
            log.exception("scoring failed")
            self.assessment = {"band": None, "estimated": True, "why": f"scoring failed: {type(e).__name__}"}
        self.save()
        try:
            sent = {k: self.assessment[k] for k in ("band", "estimated", "pronunciation_assessed", "why") if k in self.assessment}
            await self.emit({"type": "score", **sent})
            self.save()
        except Exception:
            log.warning("the candidate left before the score could be sent")
        if self.on_done:
            await self.on_done()

    def abort(self) -> Path | None:
        """Save what exists after a disconnect."""
        if self._pause_task:
            self._pause_task.cancel()
        if self._ticker:
            self._ticker.cancel()
        self.muted = True
        if self.status not in ("completed", "failed"):
            self.status, self.end_reason = "aborted", self.end_reason or "aborted"
        return self.save()

    def _checkpoint(self) -> None:
        """Save a running test now and then."""
        if self.phase != DONE and self.clock() - self._saved_at >= self.save_every_s:
            self._saved_at = self.clock()
            self.save(final=False)

    def _save_audio(self, path: Path, final: bool) -> None:
        """Add the audio received since the last save to the recording."""
        end = len(self._mic_pcm) // 2 * 2
        if end > self._wav_saved:
            if self._wav is None:
                self._wav_saved = 0
                file = path.with_suffix(".wav").open("wb")
                self._wav = wave.open(file, "wb"), file
                self._wav[0].setnchannels(1)
                self._wav[0].setsampwidth(2)
                self._wav[0].setframerate(16000)
            self._wav[0].writeframes(bytes(self._mic_pcm[self._wav_saved:end]))  # also updates the header
            self._wav[1].flush()
            self._wav_saved = end
        if final and self._wav:
            self._wav[0].close()
            self._wav[1].close()
            self._wav = None

    def _mic_stats(self) -> dict:
        import numpy as np
        a = np.frombuffer(bytes(self._mic_pcm[: len(self._mic_pcm) // 2 * 2]), dtype="<i2").astype(np.float64)
        return {"mic_seconds": round(len(a) / 16000, 1), "mic_peak": round(float(np.abs(a).max()) / 32768, 4),
                "mic_rms": round(float(np.sqrt(np.mean(a * a))) / 32768, 4), "recording_truncated": self.recording_truncated}

    def save(self, final: bool = True) -> Path | None:
        """Write the record. Before the end it is marked as interrupted, which is what it is if the service dies."""
        if not self.log:
            return None
        RUNS.mkdir(exist_ok=True)
        # One file per test; later saves replace it.
        if self._run_path is None:
            self._run_path = RUNS / f"run_{time.strftime('%Y%m%d_%H%M%S')}_{self.test_id}.json"
        path = self._run_path
        self._save_audio(path, final)
        mic = self._mic_stats() if final and len(self._mic_pcm) > 1 else {}
        status, reason = (self.status or "aborted", self.end_reason) if final else ("aborted", "interrupted")
        lat = [e["seconds"] for e in self.log if e["type"] == "latency"]
        stamps = [e["at"] for e in self.log if "at" in e]
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({**mic,
            "test_id": self.test_id, "external_user_id": self.external_user_id, "status": status,
            "end_reason": reason, "started_at": stamps[0] if stamps else None, "ended_at": stamps[-1] if stamps else None,
            "topics": [t["topic"] for t in self.plan["part1"]], "card": self.plan["cueCard"]["prompt"],
            "name": self.name, "device": self.device, "known_facts": self.known, "mic_chunks_received": self.mic_chunks,
            "latencies_s": lat, **({"assessment": self.assessment} if self.assessment else {}),
            "events": self.log}, indent=2), encoding="utf-8")
        os.replace(temp, path)                   # never leaves a half-written record
        return path
