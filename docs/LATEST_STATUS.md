# Latest status and next test

As of **1 December 2026, end of day**. Read this first when work resumes; update or replace it after the next test.

## 1. Where the code is

| Work | State |
|---|---|
| B01 to B06, B09 to B13, B16 to B19, tests restored | Merged in both repositories |
| B08 (reply delay measurement) | Merged in both repositories |
| B07 (`fix/b07-voice-memory`) | **Pushed, not merged** |
| B15 (`fix/b15-llm-fallbacks`) | **Pushed, not merged** |
| B14 (`fix/b14-part3-assumptions`) | **Pushed, not merged** |
| This document (`docs/latest-status`) | Pushed, not merged. Contains everything above |

**One pull request from `docs/latest-status` brings in B07, B15, B14 and this document** (each repository). Separate pull requests, merged
in that order, work too. Descriptions are saved on the development PC in `.git/pr-drafts/` (files 18 to 21). After merging, delete the
merged branches, including the three fix branches.

### What that pull request changes

| Fix | Change | Files |
|---|---|---|
| B07 | At most 4 sentences are turned into speech at once (`KOKORO_MAX_CONCURRENT`) | `worker/tts.py` |
| B15 | A rejected model question gets one retry; "why" follow-ups, theme words and place names are no longer wrongly rejected | `worker/examiner/rules.py`, `vocab.py` |
| B14 | Part 3 instructions forbid taking things for granted | `worker/examiner/rules.py` |
| Documents | Bug list, summary, examiner rules, README and this file | `docs/`, `README.md` |

## 2. What was measured on 1 December

One rented RTX 3090 (24 GB, Poland, 12 vCPUs), Qwen2.5-7B-Instruct-AWQ, vLLM 0.34.0, simulated candidates.

**Voice memory (B07).** The voice model keeps GPU memory for every sentence generated at the same moment: +1.3 GB one at a time, +6.6 GB
with ten at once, a crash at thirty. Speech recognition stayed flat. Load test, p95 reply delay and GPU memory after the run:

| Sentences at once | 9 students | 16 students | 32 students |
|---|---|---|---|
| no limit | 6.5 s, 18.8 GB | 7.3 s, 19.9 GB | 12.2 s, 21.0 GB |
| **4 (chosen)** | 6.8 s, 18.8 GB | 7.3 s, 18.8 GB | 15.3 s, 19.8 GB |
| 2 | 6.6 s, 18.8 GB | 7.0 s, 18.8 GB | 19.5 s, 18.8 GB, 32 of 192 unanswered |

**Reply delay (B08).** With the fix the server's figure tracks what students wait: 14.6 s against 15.3 s at 32 students (before the fix, on
26 November: 6.5 s against 13.3 s).

**Language model questions (B15, B14), simulated tests with the model also playing the student:**

| Measure | Before | After |
|---|---|---|
| Questions replaced by scripted ones | 25% and 27% | 10.7% and 11.4% |
| Part 3 questions starting with "Why" | 7% and 11% | 0% and 2% |
| Part 3 questions taking something for granted (one reader, 70 sampled) | 8 | rare |
| Model calls, median | 0.6 s | 0.7 s (a retried question costs one more call) |

## 3. Open bugs

Details in [`BUGS.md`](BUGS.md).

### B21 (critical): the examiner could not understand the speaker

Two short live tests through the test page. The recogniser wrote "Birbir, birbir, birbir...", "The blue, yes.", "Please listen.",
"My name is Sammy Field, Sammy Field, Sammy Field" and text that is not English.

| Known | |
|---|---|
| The speech model itself | Transcribed 1,192 load-test answers (computer voice) accurately on the same machine |
| The recordings | Complete: no gaps, repeats or clipping; they look like normal speech |
| Other settings on the same recordings | English without hint words, automatic language and Bangla all gave nonsense |
| Server log | No GPU errors in the service |
| Also seen | A separate script decoding these recordings on the GPU crashed twice with memory errors; on the processor it ran |

**Not known: the cause.** Nobody has listened to the recordings yet. Do that first:
`runs\gpu_20261201\run_20261201_110849_36374647.wav`.

| If the recording sounds | Look at |
|---|---|
| Muffled, faint or distorted | The chosen microphone, browser audio processing, `web/worklet.js` |
| Clear English | Recognition itself: settings in `worker/stt.py`, another model, another machine |
| Another language, background talk or noise | Test conditions; how the service should react to unclear speech |

### B22 (high): short phrases become the name

"Please listen." produced "Thank you, Listen." (`extract_name` in `worker/session.py`). Low-confidence recognition is accepted as an answer.

## 4. Not verified

- The overload guard **refusing** a student: the server's delay passes the 12 s limit at overload, but no refusal has been observed since
  the fix. Students arriving gradually did not overload the GPU
- Any fix with a real student (all measurements used simulated ones)
- B14 by the academic team; about 17% of Part 3 questions now start "How common is it"
- The container image has never been built

## 5. To decide

| Question | Background |
|---|---|
| Keep the "already covered" question check? | On 53 hand-labelled cases it rejected, it was right only about half the time; no other wording did better |
| Keep `docs/Judgement/ielts-speaking-band-descriptors.pdf` in the repositories? | It was committed by mistake together with the restored tests. Confirm the right to share it; removing it from history would rewrite `main` |
| Season months for topics | Summer March to June, monsoon June to September, winter November to February: needs confirmation |

## 6. Running the next test

A full session cost about $0.35 for 1 hour 40 minutes at $0.22 an hour. About $3.69 of vast.ai credit was left. Setup takes about 15 minutes.

Run on the development PC from the repository root. Keys are in `deploy/vast/.env`; never share them.

1. **Find and rent** (offers vanish within seconds; search again if one is gone):
   ```
   .venv\Scripts\python.exe deploy\vast\vast.py search --gpu RTX_3090
   .venv\Scripts\python.exe deploy\vast\vast.py rent OFFER_ID --gpu RTX_3090 --max-price 0.30 --disk 80 --yes
   .venv\Scripts\python.exe deploy\vast\vast.py status
   ```
2. **Connect.** The account's SSH key must be attached to the instance (vast.ai console, or `vastai attach ssh`). A Europe host worked well.
3. **Upload** (Git Bash). `upload.sh` also sends new files that git does not ignore, so check the list first:
   ```
   bash deploy/vast/upload.sh --list
   bash deploy/vast/upload.sh HOST PORT
   ```
4. **Set up** on the machine. Pin the language model server to the version that was tested:
   ```
   cd /root/work/speaking-service
   sed -i 's/pip install -q vllm )/pip install -q vllm==0.34.0 )/' deploy/vast/setup_instance.sh
   bash deploy/vast/setup_instance.sh
   ```
   Wait for `Application startup complete` in `/root/work/vllm.log` and `"ready": true` from `curl -s http://127.0.0.1:8080/health`.
5. **Open the test page** from the PC, then go to `http://localhost:8081` in Chrome or Edge:
   ```
   ssh -p PORT -i ~/.ssh/vast_ed25519 -N -L 8081:localhost:8081 root@HOST
   ```
6. **Afterwards** copy `runs/` and `/root/work/*.log` back, then destroy the machine and confirm that none is left:
   ```
   .venv\Scripts\python.exe deploy\vast\vast.py destroy INSTANCE_ID
   .venv\Scripts\python.exe deploy\vast\vast.py status
   ```

### Test checklist

Use headphones and a microphone close to the mouth. Check the microphone name on the page. Write down the time of anything that feels wrong.

| Try | Expected |
|---|---|
| One clear English sentence first | Written correctly on screen (B21) |
| "Sorry?" when asked your name | The question is repeated, and "Sorry" is not your name |
| "I want to finish my studies first." | The test carries on |
| "My friend felt sorry for me." | The next question, not a repeat |
| "Can I stop?" then "continue" | Asks to confirm, then carries on |
| Silence for 10 seconds, then 10 more | The question is repeated, then the test moves on |
| Part 2: speak, then stop early | "You still have time", then the test moves on |
| Part 3: short opinions | No question about things you never said |
| Close the page mid-test | The record is saved as aborted |
| The monitor (`/monitor`, key in `/root/work/keys.env`) | The test appears with reply delays |

## 7. Saved on the development PC only

`runs/gpu_20261201/` (not in git, contains a real voice): the two live test records and recordings, `results/` with all measurement
reports and probe scripts, and `server_logs.tar.gz`.
