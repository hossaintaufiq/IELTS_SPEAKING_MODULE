"""Fewer good questions from the language model are thrown away."""
import asyncio

import pytest

from worker.examiner import rules
from worker.examiner.rules import NextQuestionInput
from worker.examiner.vocab import unverified_echoes


def inp(part, history, topic="your hometown", frames=("Where is your hometown?",), **kw):
    return NextQuestionInput(part=part, topic=topic, frames=list(frames), asked=[t for w, t in history if w == "examiner"],
                             question_number=2, questions_on_topic=4, history=history, fallback=frames[0], **kw)


def test_why_after_an_answer_is_a_follow_up_not_the_same_question():
    history = [("examiner", "Would you like to take an art class in the future?"), ("candidate", "No, I would not like to take one.")]
    assert rules.check_question("Why not take an art class in the future?", inp(1, history, topic="art")) is None
    again = rules.check_question("Would you take an art class in the future?", inp(1, history, topic="art"))
    assert again is not None


def test_words_of_the_theme_do_not_make_two_questions_the_same():
    history = [("examiner", "Do people enjoy visiting crowded places?"), ("candidate", "Some of them do.")]
    case = inp(3, history, topic="Crowded places", frames=("Why do people dislike crowds?",), cue_card="Describe a crowded place you visited.")
    assert rules.check_question("How can crowded places be visited safely?", case) is None
    assert rules.check_question("Do people enjoy visiting crowded places a lot?", case) is not None


@pytest.mark.parametrize("part", [1, 3])
def test_a_rejected_question_gets_one_more_try(part):
    history = [("examiner", "Where is your hometown?"), ("candidate", "My hometown is a small town near a river in the north.")]
    replies = iter(["Great, where is your hometown?", "What do people there do for a living?"])
    seen = []

    async def model(system, prompt, **kw):
        if system == rules.SEMANTIC_SYSTEM:
            return {"covered": []}
        seen.append(prompt)
        return {"reply": "answer", "pick": None, "say": next(replies), "facts": []}

    result = asyncio.run(rules.next_question(inp(part, history), model, "t"))
    assert result.say == "What do people there do for a living?" and result.source == "ai"
    assert len(seen) == 2 and "not accepted" in seen[1]


def test_a_second_bad_question_still_falls_back_to_the_bank():
    history = [("examiner", "Where is your hometown?"), ("candidate", "In the north.")]
    calls = []

    async def model(system, prompt, **kw):
        if system == rules.SEMANTIC_SYSTEM:
            return {"covered": []}
        calls.append(1)
        return {"reply": "answer", "pick": None, "say": "Great job?", "facts": []}

    frames = ("Where is your hometown?", "What is your town known for?")
    result = asyncio.run(rules.next_question(inp(1, history, frames=frames), model, "t"))
    assert len(calls) == 2 and result.source == "script" and result.say == "What is your town known for?"


def test_river_and_place_names_are_not_treated_as_misheard():
    assert unverified_echoes("Have you seen the Brahmaputra or the Padma?", ["I swim in the Brahmaputra and the Padma."]) == []
