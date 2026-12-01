"""Normal answers must not be read as requests (see docs/BUGS.md)."""
import asyncio

import pytest

import worker.session as sess
from worker.examiner.intents import finish_answer, is_finish_request
from worker.examiner.rules import SCRIPT
from worker.examiner.speech import is_off_topic_question, is_repeat_request
from worker.session import extract_name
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


# B02: questions to the examiner
@pytest.mark.parametrize("answer", [
    "I was very happy with my result.", "I decided to change my subject at university.", "Where do you live? I live in Mirpur.",
    "Do you like tea? Yes, we drink it every day.", "I think it is good.", "My teacher asked what is your name.",
    "Do you want me to describe my house?", "I want to change my job next year.",
])
def test_statements_are_not_questions_to_the_examiner(answer):
    assert not is_off_topic_question(answer)


@pytest.mark.parametrize("question", [
    "I live in Dhaka, what about you?", "Okay sir, are you a robot?", "Are you an A.I.?", "How old are you, sir?",
    "Was that okay?", "What is my score?", "Can we change the topic please", "Next question please.",
])
def test_questions_to_the_examiner_are_still_detected(question):
    assert is_off_topic_question(question)


def test_three_honest_answers_do_not_end_the_test():
    async def go():
        s = make()
        await to_part1(s)
        for answer in ("I was very happy with my result.", "I decided to change my subject at university.",
                       "Where do you live? I live in Mirpur."):
            await say(s, answer)
        return s

    s = asyncio.run(go())
    assert s.off_topic_count == 0 and s.phase == "part1"


# B04: asking for a repeat
@pytest.mark.parametrize("answer", [
    "My friend felt sorry for me.", "The cars there are too fast.", "I didn't understand maths when I was young.",
    "Sometimes my mother asks me to repeat things.", "Sorry, I'm from Dhaka.", "I'm sorry, I don't know.",
    "I like to go there once again every year.", "It was not clear to me why people left.",
])
def test_answers_with_repeat_words_are_not_repeat_requests(answer):
    assert not is_repeat_request(answer)


@pytest.mark.parametrize("request_", [
    "Sorry?", "Pardon me?", "Excuse me, sir?", "Sorry, can you repeat the question, I was not listening.",
    "Could you say that again, please?", "I'm sorry, I didn't understand the question.", "What does hobby mean?",
    "Can you explain the question?", "Sorry, what?", "Can you speak more slowly?",
])
def test_repeat_requests_are_still_detected(request_):
    assert is_repeat_request(request_)


def test_an_answer_with_sorry_in_it_moves_to_the_next_question():
    async def go():
        s = make()
        await to_part1(s)
        first = s.last_question
        await say(s, "My friend felt sorry for me.")
        return s, first

    s, first = asyncio.run(go())
    assert spoken(s)[-1] != first


# B05: names, and repeat requests at every stage
@pytest.mark.parametrize("said,name", [
    ("Just Rahim.", "Rahim"), ("Rahim, please.", "Rahim"), ("Hello, Rahim", "Rahim"), ("Sorry?", ""), ("Pardon?", ""),
    ("I don't know.", ""), ("Yes sir.", ""), ("I am fine.", ""), ("Call me later", ""),
])
def test_only_names_are_taken_as_names(said, name):
    assert extract_name(said) == name


@pytest.mark.parametrize("phase", ["intro", "name", "part2_intro", "part2_followup"])
def test_asking_to_repeat_repeats_the_line_and_stays_in_the_stage(phase):
    async def go():
        s = make()
        s.started, s.muted = True, False
        if phase == "part2_intro":
            await s.start_part2_intro()
        else:
            await s.set_phase(phase)
            s.last_question = "What did you enjoy most?"
        await say(s, "Sorry, can you repeat that?")
        return s

    s = asyncio.run(go())
    expected = SCRIPT["part2Intro"] if phase == "part2_intro" else "What did you enjoy most?"
    assert spoken(s)[-1] == expected and s.phase == phase and not s.name
