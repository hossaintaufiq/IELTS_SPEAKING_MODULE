"""Normal answers must not be read as requests (see docs/BUGS.md)."""
import asyncio

import pytest

import worker.session as sess
from worker.examiner.intents import finish_answer, is_finish_request
from tests.test_finish_offtopic import ASK, make, say
from tests.test_listening import spoken, to_part1


@pytest.fixture(autouse=True)
def tmp_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(sess, "RUNS", tmp_path)


# B01: finishing the test
@pytest.mark.parametrize("answer", [
    "I want to finish my studies first.", "After I finish my exam, I will travel to Sylhet.",
    "I need to leave home very early because of traffic.", "I would like to stop eating fast food.",
    "We will finish this project next month.", "I want to quit my job and start a business.",
    "I don't want to continue studying maths.", "I want to finish my exam first.", "Yes, I want to leave my village one day.",
    "My father wants to stop smoking.", "I have to finish it before the weekend, so I work late.",
])
def test_answers_about_finishing_things_are_not_requests(answer):
    assert not is_finish_request(answer)


@pytest.mark.parametrize("request_", [
    "Sorry sir, I want to stop the test.", "I'm not feeling well. I want to end this exam.", "Please stop the test.",
    "Can we finish now, please?", "I would like to finish.", "That's enough.", "I don't want to continue the test.",
])
def test_clear_requests_are_still_recognised(request_):
    assert is_finish_request(request_)


@pytest.mark.parametrize("reply,expected", [
    ("I mean I will finish my degree next year.", "unclear"), ("No, I am talking about my studies, not the end.", "continue"),
    ("When I finish work I play cricket.", "unclear"), ("Stop.", "finish"), ("I'm done.", "finish"),
    ("I don't want to continue.", "finish"), ("Continue. No, finish.", "finish"), ("Finish. No, continue.", "continue"),
])
def test_only_a_clear_reply_finishes(reply, expected):
    assert finish_answer(reply) == expected


def test_an_answer_about_studies_keeps_the_test_running():
    async def go():
        s = make()
        await to_part1(s)
        await say(s, "I want to finish my studies first.")
        await say(s, "I mean I will finish my degree next year.")
        return s

    s = asyncio.run(go())
    assert ASK not in spoken(s) and s.phase == "part1"


def test_an_unclear_reply_with_finish_in_it_does_not_end_the_test():
    async def go():
        s = make()
        await to_part1(s)
        await say(s, "Can I stop?")
        await say(s, "I mean I will finish my degree next year.")
        await say(s, "I am talking about my degree.")
        return s

    s = asyncio.run(go())
    assert s.phase == "part1" and not s.confirm_end
