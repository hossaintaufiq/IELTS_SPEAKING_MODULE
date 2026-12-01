"""A silent candidate is prompted, moved on, and finally the test ends."""
import asyncio

import pytest

import worker.session as sess
from worker.examiner.rules import SCRIPT
from tests.test_finish_offtopic import make
from tests.test_listening import spoken


@pytest.fixture(autouse=True)
def tmp_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(sess, "RUNS", tmp_path)


def clocked(phase):
    """A session in `phase` with a clock the test controls, just after a question."""
    now = [100.0]
    s = make()
    s.clock = lambda: now[0]
    s.t0, s.started, s.muted = now[0], True, False

    async def enter():
        if phase == "part1":
            await s.start_part1("Let's begin.")
        else:
            await s.set_phase(phase)
            s.last_question = "What did you enjoy most?"
            await s.say(s.last_question)

    return s, now, enter


async def wait(s, now, seconds):
    for _ in range(int(seconds * 2)):
        now[0] += 0.5
        if s.phase != sess.DONE:
            await s._on_tick(s._limit(s.phase))


@pytest.mark.parametrize("phase", ["intro", "name", "part1", "part2_intro", "part2_followup", "part3"])
def test_silence_repeats_the_question(phase):
    async def go():
        s, now, enter = clocked(phase)
        await enter()
        asked, before = s.last_question, len(spoken(s))
        await wait(s, now, 9)
        assert len(spoken(s)) == before
        await wait(s, now, 2)
        return s, asked, before

    s, asked, before = asyncio.run(go())
    assert spoken(s)[before:] == [asked] and s.phase == phase


@pytest.mark.parametrize("phase,after", [("intro", "part1"), ("part2_intro", "part2_prep"), ("part2_followup", "part3"), ("part3", "part3")])
def test_continued_silence_moves_on(phase, after):
    async def go():
        s, now, enter = clocked(phase)
        await enter()
        asked = s.last_question
        await wait(s, now, 21)
        return s, asked

    s, asked = asyncio.run(go())
    assert s.phase == after and spoken(s)[-1] != asked


def test_a_candidate_who_never_answers_ends_the_test():
    async def go():
        s, now, enter = clocked("part1")
        await enter()
        await wait(s, now, 120)
        return s

    s = asyncio.run(go())
    assert s.phase == "done" and s.end_reason == "no_response" and spoken(s)[-1] == SCRIPT["closing"]


def test_an_answer_resets_the_count():
    async def go():
        s, now, enter = clocked("part1")
        await enter()
        await wait(s, now, 45)
        await s.on_candidate_turn("I live in a small house near the river.")
        await s.settle()
        assert s._unanswered == 0
        return s

    assert asyncio.run(go()).phase == "part1"


def test_no_prompt_while_the_candidate_is_speaking():
    async def go():
        s, now, enter = clocked("part1")
        await enter()
        before = len(spoken(s))
        s.vad_started()
        s._last_loud_at = 10 ** 9
        await wait(s, now, 30)
        return s, before

    s, before = asyncio.run(go())
    assert len(spoken(s)) == before


def test_speech_that_is_not_recognised_never_ends_the_test():
    async def go():
        s, now, enter = clocked("part1")
        await enter()
        for _ in range(6):
            await wait(s, now, 3)
            s.vad_started()
            s.vad_stopped()                                      # a voice, but no transcript follows
            await wait(s, now, 11)
        return s

    s = asyncio.run(go())
    assert s.phase != "done" and s._unanswered == 0


def test_the_time_limit_applies_at_every_stage():
    async def go():
        s, now, enter = clocked("part1")
        await enter()
        now[0] += s.cfg["total_max"]
        await s._on_tick(s._limit(s.phase))
        return s

    assert asyncio.run(go()).phase == "done"
