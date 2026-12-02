"""The estimated band: what is rated, how it is averaged, and how it is saved and sent."""
import asyncio
import json

import pytest

import worker.session as sess
from tests.test_finish_offtopic import make, say
from tests.test_listening import to_part1
from worker.examiner import scoring
from worker.examiner.descriptors import CRITERIA

ANSWER = "I live in a small town near the river and I have lived there for all of my life with my family. "
HISTORY = [("examiner", "Where do you live?"), ("candidate", ANSWER * 4)]


@pytest.fixture(autouse=True)
def tmp_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(sess, "RUNS", tmp_path)


def rater(*bands):
    given = dict(zip((name for name, _ in CRITERIA.values()), bands))

    async def llm(system, prompt):
        name = prompt.split("\n")[0].removeprefix("Criterion: ")
        return {"reason": "ok", "band": given[name]}

    return llm


def test_every_criterion_has_all_nine_bands():
    assert all(sorted(bands) == list(range(1, 10)) for _, bands in CRITERIA.values())


@pytest.mark.parametrize("bands,expected", [([6, 6, 6], 6.0), ([6, 6, 7], 6.0), ([6, 7, 7], 6.5), ([5, 6, 7], 6.0)])
def test_the_band_is_the_average_rounded_down_to_a_half(bands, expected):
    out = asyncio.run(scoring.assess(HISTORY, llm=rater(*bands)))
    assert out["band"] == expected and out["estimated"] and not out["pronunciation_assessed"]


def test_too_little_speech_gets_no_band_and_no_model_call():
    async def llm(system, prompt):
        raise AssertionError("should not be called")

    out = asyncio.run(scoring.assess([("examiner", "Hello?"), ("candidate", "Yes.")], llm=llm))
    assert out["band"] is None and out["why"] == "not enough speech to rate"


@pytest.mark.parametrize("reply", [None, {}, {"band": "seven"}, {"band": 0}, {"band": 12}])
def test_an_unusable_model_reply_gives_no_band(reply):
    async def llm(system, prompt):
        return reply

    out = asyncio.run(scoring.assess(HISTORY, llm=llm))
    assert out["band"] is None and out["why"] == "the scoring model did not answer"


def test_requests_to_the_examiner_are_not_rated():
    history = HISTORY + [("candidate", "Can I change the topic?"), ("candidate", "Could you repeat the question?")]
    assert scoring.answers(history) == [ANSWER * 4]


def test_a_very_long_test_is_cut_to_fit_and_keeps_every_answer():
    history = [x for i in range(30) for x in (("examiner", f"Question {i}?"), ("candidate", f"answer{i} " + ANSWER * 6))]
    text = scoring.transcript(history)
    assert len(text) <= scoring.MAX_CHARS and "answer0 " in text and "answer29 " in text


def test_a_finished_test_saves_and_sends_only_the_band_then_closes():
    events, closed = [], []
    ratings = rater(6, 6, 7)

    async def go():
        s = make(events)
        ordinary = s._raw_llm

        async def llm(system, prompt, **kwargs):
            return await ratings(system, prompt) if system == scoring.SYSTEM else await ordinary(system, prompt)

        async def on_done():
            closed.append(len(events))

        s._raw_llm, s.on_done = llm, on_done
        await to_part1(s)
        for _ in range(4):
            await say(s, ANSWER)
        await s.handle_control({"action": "end"})
        return s

    s = asyncio.run(go())
    sent = next(e for e in events if e["type"] == "score")
    assert sent["band"] == 6.0 and "criteria" not in sent and "reasons" not in sent
    assert [e["type"] for e in events][-2:] == ["done", "score"] and closed == [len(events)]
    record = json.loads(s._run_path.read_text(encoding="utf-8"))
    assert record["assessment"]["criteria"] == {"fluency_coherence": 6, "lexical_resource": 6, "grammar": 7}
