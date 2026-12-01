# Known bugs

Bugs open as of **1 December 2026**. Fixed bugs move to the table at the end. Update this file in the same change that fixes a bug.

**How each was confirmed**

| Label | Meaning |
|---|---|
| Reproduced | The project's code was run in a scratch copy, with the language model off or mock mode, and no real audio or GPU |
| Measured | Seen in a GPU test (`PROJECT_SUMMARY.md`) |
| From code | Read in the code, not run |
| Live test | Seen in an earlier live test, cause not investigated |

The review was not exhaustive, and nothing here was tried with a real student.

## Overview

| ID | Severity | Bug | Confirmed |
|---|---|---|---|
| [B02](#b02) | Critical | Normal answers count as off-topic questions, and the third ends the test | Reproduced |
| [B03](#b03) | Critical | A student can skip through the whole test | Reproduced |
| [B04](#b04) | High | A normal answer is taken as "please repeat" | Reproduced |
| [B05](#b05) | High | "Sorry?" is accepted as the candidate's name, and repeat requests are ignored in some stages | Reproduced |
| [B06](#b06) | High | The examiner does nothing when the candidate goes silent | Reproduced |
| [B07](#b07) | High | GPU memory is not given back after heavy load | Measured |
| [B08](#b08) | Medium | The slow-reply overload guard never triggers | Measured |
| [B09](#b09) | Medium | The connection is not closed after the test, so the result is unavailable until the caller closes it | Reproduced |
| [B10](#b10) | Medium | A crash loses every running test | From code |
| [B11](#b11) | Medium | Unrelated time questions are skipped as "already answered" | Reproduced |
| [B12](#b12) | Medium | The vast.ai runbook's start command cannot start the service | From code |
| [B13](#b13) | Medium | The test page distorts audio from 44.1 kHz microphones | Reproduced |
| [B14](#b14) | Medium | Some Part 3 questions assume things about the candidate | Live test |
| [B15](#b15) | Medium | Language model questions often fall back to scripted ones | Live test |
| [B16](#b16) | Low | The monitor marks ordinary tests as having problems | From code |
| [B17](#b17) | Low | "Open log" in the monitor fails for older tests | From code |
| [B18](#b18) | Low | A device label is shown on the monitor without escaping | From code |
| [B19](#b19) | Low | Seasonal topics are asked all year | From code |

**Severity:** Critical = can spoil or invalidate a student's test, fix before any student uses it. High = clearly wrong behaviour students or
operators will meet. Medium = wrong in some situations. Low = small or cosmetic.

## Critical

### B02
**Normal answers count as off-topic questions.** Reproduced: these three answers in a row ended a test.

| Answer | Examiner's response |
|---|---|
| "I was very happy with my result." | Reminder that this is a test |
| "I decided to change my subject at university." | Warning |
| "Where do you live? I live in Mirpur." | **Test ended** |

- **Cause:** patterns such as "my result" or "change ... subject" match inside statements of up to 14 words
  (`_OFF_TOPIC` in `worker/examiner/speech.py`); three matches end the test (`_handle_off_topic`).
- **Fix idea:** match only real questions to the examiner, and do not end a test on keyword matches alone.

### B03
**A student can skip through the whole test.** Reproduced on `/v1/session` (mock mode, API key connection): sending `next_part` repeatedly
went from the introduction to the end. Browser token connections use the same handler (from code).

- **Cause:** `next_part`, meant for testing only, is accepted from every connection (`handle_control` in `worker/session.py`).
- **Fix idea:** refuse it on browser token connections. The load test and `eval/ws_flow.py` use it, so keep it for API key and bench
  connections.

## High

### B04
**A normal answer is taken as "please repeat".** Reproduced. In Parts 1 and 3 the examiner repeats the question instead of moving on.
Triggered by: "My friend felt sorry for me", "The cars there are too fast", "I didn't understand maths when I was young", "Sometimes my
mother asks me to repeat things".

- **Cause:** words such as "sorry" or "too fast" match anywhere in an answer of up to 12 words (`_REPEAT` and `is_repeat_request` in `worker/examiner/speech.py`).

### B05
**"Sorry?" is accepted as the name, and repeat requests are ignored in some stages.** Reproduced.

| Stage | Student says | Examiner does |
|---|---|---|
| Introduction (full name) | "Sorry?" | Moves on to "what can I call you?" |
| Name | "Sorry?" or "Pardon?" | "Thank you, Sorry." and starts Part 1 |
| Name | "Just Rahim." | "Thank you, Just." |
| Part 2 introduction | "Sorry, can you repeat that?" | Shows the cue card |
| Part 2 follow-up | "Sorry, can you repeat that?" | Starts Part 3 |

- **Cause:** repeat requests are handled only in Parts 1 and 3, and any one or two words count as a name (`extract_name` and `_respond` in
  `worker/session.py`).

### B06
**Nothing happens when the candidate goes silent.** Reproduced with 20 simulated minutes of silence: no prompt and no end in the
introduction, Part 1, the Part 2 introduction or the Part 2 follow-up. Only Part 3 ended the test. The 16-minute limit is checked only when
a Part 3 answer arrives. Whether the voice library closes an idle connection by itself was not checked.

- **Cause:** the timer handles silence only in Parts 2 and 3 (`_on_tick` in `worker/session.py`).

### B07
**GPU memory is not given back after heavy load.** Measured in both GPU tests (about 2 to 5 GB higher afterwards); a restart frees it. The
automatic restart did not trigger. A fix to its trigger was made afterwards and **has not been verified on a GPU**
(`worker/load_guard.py`). Not expected at 10 tests or fewer.

## Medium

### B08
**The slow-reply guard never triggers.** Measured: the limit is 12 s, the server's own figure reached 6.5 s while candidates waited
13.3 s. Only the session limit protects the service.

### B09
**The connection stays open after the test.** Reproduced in mock mode: 8 s after `done` the service had not closed `/v1/session`, and
`GET /v1/tests/{id}/result` answered `404 not_finished` until the caller closed it. The contract (`API_CONTRACT_V1.md`, 3.3) says the
service ends normally with code 1000. In real mode no code closes it either (from code; `v1_result` in `worker/server.py`).

### B10
**A crash or restart loses running tests.** From code: the record and recording are written only when a test ends or disconnects
(`finish`, `abort` and `save` in `worker/session.py`).

### B11
**Time questions are wrongly skipped.** Reproduced: after "I wake up at 6 a.m.", the questions "What time do you usually go to bed?" and
"When do you usually finish work?" count as already answered.

- **Cause:** any clock time answers every time question (`already_answered` in `worker/examiner/answered.py`).

### B12
**The runbook's manual start fails.** From code: the command in `deploy/vast/RUNBOOK.md` sets no `TOKEN_SECRET`, and the service refuses
to start without it. `setup_instance.sh` already starts the service correctly.

### B13
**Audio distortion on the test page.** Reproduced by running `web/worklet.js` with a constant signal: with a 48 kHz microphone the level
stays at 1.00; with 44.1 kHz it varies between 0.67 and 1.00. The effect on recognition was not measured. This file serves our test page;
ieltsup's own page was not checked.

- **Cause:** each block of samples is divided by a fractional position instead of the number of samples (`process` in `web/worklet.js`).

### B14
**Part 3 questions that assume things.** Live test. Some questions take for granted something the candidate never said.

### B15
**Fallbacks to scripted questions.** Live test: 5 of 16 language model questions were replaced by scripted ones in one test.

## Low

### B16
From code: a reply over 3 s counts as slow (`SLOW_REPLY_S` in `worker/monitor.py`) and any slow reply marks a test as a problem. Measured typical delays
are 3 to 5 s, so most tests would be marked. `MONITOR_SLOW_S` changes the limit.

### B17
From code: the monitor lists up to 100 recent tests, but the run list behind "Open log" returns only 40 (`list_runs` in `worker/server.py`,
the `openlog` handler in `web/monitor.js`), so older ones show "no log saved".

### B18
From code: the `device` label comes from the connection address, and `loadList` in `web/logs.js` puts it into the page without escaping. It is limited
to 40 characters and placed inside a drop-down list, which browsers restrict. Whether it can be exploited was **not confirmed**.

### B19
From code: topics marked monsoon, summer or winter in the question bank are chosen at any time of year (`choose_plan` in `worker/examiner/rules.py`).

## Fixed

| ID | What was done |
|---|---|
| B20 | Dead code and out-of-date comments removed |
| B01 | A normal answer is taken as "I want to finish", and the test can end. A finish request must be a whole sentence, and only a clear reply ends the test |

## Not listed here

Missing features are not bugs: scoring and feedback, the result webhook, a built container image, a public address. So are
two design choices to review: tests may run up to 16 minutes (the official test is 11 to 14), and any valid API key can read any test. See
`PROJECT_SUMMARY.md`.
