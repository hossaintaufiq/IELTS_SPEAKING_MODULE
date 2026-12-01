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
| [B21](#b21) | Critical | A live test on a GPU could not understand the speaker | Live test |
| [B22](#b22) | High | Almost any short phrase is taken as the candidate's name | Live test |

**Severity:** Critical = can spoil or invalidate a student's test, fix before any student uses it. High = clearly wrong behaviour students or
operators will meet. Medium = wrong in some situations. Low = small or cosmetic.

## Critical

### B21
**Speech not understood in a live test.** Live test, 1 December, through the test page on a GPU server. The recogniser wrote "Birbir,
birbir, birbir...", "The blue, yes.", "Please listen." and text that is not English. Load-test speech made by a computer voice was
transcribed accurately on the same server. The recordings are complete (no gaps, repeats or clipping), and transcribing them again with
other settings also gave nonsense. **The cause is not known**: listen to the recordings first (microphone, language spoken, background
noise).

## High

### B22
**Short phrases become the name.** Live test: after "Please listen." the examiner said "Thank you, Listen." Only a list of excluded words
stops this (`extract_name` in `worker/session.py`). Low-confidence recognition is accepted as an answer.

## Fixed

Checked with the automated tests. B06 and B09 were also run with real speech models on a PC, and B07, B08, B14 and B15 were measured on an
RTX 3090 with simulated candidates. None has been confirmed with real students.

| ID | What was done |
|---|---|
| B01 | A normal answer is taken as "I want to finish", and the test can end. A finish request must be a whole sentence, and only a clear reply ends the test |
| B02 | Normal answers count as off-topic questions, and the third ends the test. Only a turn that ends by asking the examiner something counts |
| B03 | A student can skip through the whole test. next_part is ignored on browser token connections |
| B04 | A normal answer is taken as "please repeat". A repeat request must be what the candidate said, not a word inside an answer |
| B05 | "Sorry?" is accepted as the candidate's name, and repeat requests are ignored in some stages. Repeat requests work at every stage, and ordinary words are never taken as a name |
| B06 | The examiner does nothing when the candidate goes silent. A silent candidate hears the question again, then the test moves on, and ends after three unanswered questions; the 16-minute limit applies everywhere |
| B09 | The connection is not closed after the test, so the result is unavailable until the caller closes it. The service closes /v1/session with code 1000 after saving, and the result is available at once |
| B10 | A crash loses every running test. Running tests are saved every 30 s, so a crash loses at most that much |
| B11 | Unrelated time questions are skipped as "already answered". A clock time only answers a question about the same activity |
| B12 | The vast.ai runbook's start command cannot start the service. The runbook now uses the start script, which loads all three keys |
| B13 | The test page distorts audio from 44.1 kHz microphones. The test page keeps the audio level at every microphone rate |
| B16 | The monitor marks ordinary tests as having problems. A reply counts as slow only above 8 s, so ordinary tests are no longer marked as problems |
| B17 | "Open log" in the monitor fails for older tests. Every test the monitor lists can be opened |
| B18 | A device label is shown on the monitor without escaping. The device label is escaped before it is put into the page |
| B19 | Seasonal topics are asked all year. Seasonal topics are only used in their season |
| B20 | Dead code and out-of-date comments removed |
| B08 | The slow-reply overload guard never triggers. The server now measures the delay students wait, from the end of their speech, so the 12 s limit can trigger at overload |
| B07 | GPU memory is not given back after heavy load. At most four sentences are turned into speech at once, which bounds the memory the voice model keeps; checked on an RTX 3090 |
| B15 | Language model questions often fall back to scripted ones. The model gets one retry before the bank is used, and fewer good questions are rejected; replaced questions fell from about 26% to 11% in simulated tests |
| B14 | Some Part 3 questions assume things about the candidate. The Part 3 instructions now forbid taking things for granted; in simulated tests such questions became rare |

## Not listed here

Missing features are not bugs: scoring and feedback, the result webhook, a built container image, a public address. So are
two design choices to review: tests may run up to 16 minutes (the official test is 11 to 14), and any valid API key can read any test. See
`PROJECT_SUMMARY.md`.
