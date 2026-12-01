# Project summary

The state of the IELTS Speaking service on **1 December 2026**: what exists, what was measured, what is still open. It replaces the dated
progress logs, test reports, plans and experiments that were removed in the production cleanup (see [Removed material](#removed-material)).

## 1. Status

| Area | State |
|---|---|
| Live test (speech recognition, examiner, voice) | Runs end to end on a rented GPU, last on 26 November |
| Service API for ieltsup (`/v1`, browser tokens, allowed websites, results) | Built. Tested on the development PC and used on a GPU through an SSH tunnel |
| Overload protection | Session limit and slow-reply refusal seen working on a GPU. GPU memory guard and automatic restart **not verified on a GPU** |
| Retention (30 days) | Built. Checked on the development PC, **not on a GPU** |
| Container (`deploy/docker/`) | Written. **The image has never been built or run** |
| Public https address | Tooling ready (`deploy/public/`). **Not live: needs a domain and a Cloudflare account** |
| ieltsup integration | A browser test of ieltsup's page against the service worked locally. **That code is not merged in ieltsup, and ieltsup does not save results yet** |
| Result webhook | **Not built** (ieltsup asked for it, see `API_CONTRACT_V1.md` section 7) |
| Scoring and feedback | **Not built.** The service returns transcript, timings and recording only |

## 2. Next steps

1. Build the container image (commands in the README) and fix what the first build shows.
2. Choose a GPU server (`GPU_PROVIDER_PRICING.md`), then run the checks in `DEPLOY_SERVER.md` on it, including a 10-candidate load test.
3. Get the domain, ieltsup's exact website addresses and outage alerts; publish with https (`DEPLOY_PUBLIC.md`).
4. With ieltsup: save results on their side, add the webhook, test their real exam flow.
5. Repeat the load test with real recorded voices.

## 3. Known issues and open risks

Software bugs are listed in [`BUGS.md`](BUGS.md): no critical ones are open, but the fixes have not been tried with a real student. The wider
issues and risks:

| Issue | Detail |
|---|---|
| GPU memory is not given back after heavy load | Seen in both GPU tests. A restart frees it. A fix to the restart trigger was made after the last test and is not verified on a GPU. Not expected to trigger at 10 tests or fewer |
| Slow-reply guard never triggers on its own | The 12 s limit is well above what the server measured (6.5 s) even when candidates waited 13 s. The session limit is the protection that works |
| Some Part 3 questions assume things about the candidate | Examiner quality, found in live tests |
| LLM questions fall back to scripted ones | 5 of 16 in one real test |
| Real voices | Every load test used synthetic voices. Recognition accuracy on non-native speech has never been measured |
| Question bank | The company bank plus new topics and cue cards. The new ones need academic review |
| Privacy | Server logs contain what candidates said and are not covered by the 30-day deletion of saved tests (the container setup limits log age). Whether student voices may be processed on a rented host is undecided |
| One server | Tests stop while it is down or being updated (accepted, decision D10) |
| No rate limit per caller | `MAX_SESSIONS` and the overload guard bound GPU use only |
| Tests do not cover real models | `pytest` uses stand-ins for the models. Check changes that touch audio with a live test and the load test |

## 4. Measured performance

Hardware for both runs: one RTX 3090 (24 GB), rented on vast.ai. Software: Pipecat 0.0.108, faster-whisper (`large-v3-turbo` for answers,
`small.en` for captions), Kokoro on GPU, vLLM with Qwen2.5-7B-Instruct-AWQ. Candidates were simulated on the same machine (synthetic voices,
no network delay), so real limits will be somewhat lower.

Reply delay is the wait after the candidate finishes a sentence. It includes the examiner's deliberate pause of about 2 s. The rule for
"good": the 95th percentile (p95) stays within 1 s of a single test, with no refusal, error or unanswered reply.

| Tests at once | p95, 24 Nov | p95, 26 Nov | GPU memory peak, 26 Nov | Result on 26 Nov |
|---:|---:|---:|---:|---|
| 1 | 4.98 s | 5.15 s | 17.5 GB | baseline |
| 6 | 5.20 s | 5.35 s | 18.6 GB | good |
| 9 | 5.94 s | 6.12 s | 18.7 GB | good |
| 12 | 6.49 s | 5.99 s | 18.7 GB | good |
| 16 | 6.98 s | 6.65 s | 18.7 GB | slower than the rule |
| 20 | 7.17 s | 6.71 s | 20.0 GB | slower than the rule |
| 32 | 28.2 s | 13.30 s | 20.3 GB | much too slow |

- On 24 November about half of the answers got no reply at 32 tests (the practical ceiling was about 29). On 26 November none went
  unanswered. The cause of the difference was not isolated.
- Differences of a few tenths of a second between levels are noise (one run per level).
- Recommendation from the measurement: `MAX_SESSIONS` 9, upper end 12. The container ships with 10, for the target of at most 10 students.
- A person's full spoken test (about 13 minutes) through the ieltsup page had a median reply delay of about 3 s, worst 6.9 s.
- Speech from the voice takes about 0.2 s per sentence on the GPU and about 48 s on the CPU build of the voice runtime, so the GPU build
  must be installed last (the container and the setup script do this).

Not measured: real voices under load, the long Part 2 talk under load, network delay from Bangladesh, any card other than the 3090 for load.

## 5. Cost

- Current hosting options and prices: `GPU_PROVIDER_PRICING.md` (web prices of 28 November; none of those servers has been tested).
- GPU testing so far cost a few US dollars in total. Download bandwidth was more than half of the first session's bill: check a host's
  bandwidth price, or keep the models on a persistent volume.
- A planning estimate of 23 November for 3000 students at once: about 164 GPUs and about $150 per exam event with live captions off, or about
  27 GPUs if starts are spread over two hours. Students per GPU and cloud prices in it were **assumptions, not measurements**.
- Owning a GPU beats renting only with near-constant use (roughly two thirds of all hours). Check NVIDIA's licence terms before putting
  GeForce cards in a data centre.

## 6. History

| Date (2026) | Milestone |
|---|---|
| 18 Nov | Architecture proposal (modular monolith, self-hosted models); examiner voice tuned in a browser page |
| 21 Nov | Service started; first live GPU sessions; company examiner rules and question bank ported |
| 22-23 Nov | Examiner behaviour tuned from live tests (pacing, repetition, endings, recognition errors); several devices at once; capacity estimates |
| 24 Nov | Repository root became the service; one-service API agreed with ieltsup; first capacity ramp |
| 25 Nov | Security layer: keys required, public and internal ports split, browser tokens, allowed websites, overload guard, outside check |
| 26 Nov | Second ramp; Part 2 and double-save fixes; 30-day retention; single container and supervisor |
| 28 Nov | GPU provider comparison |
| 1 Dec | Production cleanup |

## 7. Earlier research

**Cost experiments** (19 small studies, run before the service on a laptop with no GPU, with synthetic audio and prices calculated from
published rates). Per test of about 14 minutes: a hosted realtime API at full price $0.35 to $3.40 depending on caching; a hybrid with
scripted Parts 1 and 2 about $0.06; a fully local stack about $0.02 to $0.03 of compute plus a fixed fleet. They recommended the hybrid and
found that local only pays off at volume. The project chose a fully local service anyway (decision D1: no external AI APIs), which the GPU
tests above then measured.

**Examiner voice.** Kokoro-82M (Apache 2.0), British voice, speed 0.95 for learners. The browser study settled on a `bf_emma` / `bf_alice`
blend judged by ear; the service uses `bf_emma` by default (`KOKORO_VOICE`). No listening panel or formal quality score exists.

## Removed material

On 1 December the automated tests (520, all passing that day on the development PC, with an empty stand-in for one audio library whose
dependency that PC blocks), the experiments, the browser speech labs, the unfinished
control-plane and scoring skeletons, unused modules, the model benchmark scripts, the dated progress notes and test reports with their raw
JSON files, and the older planning documents (including the Word and PDF files) were removed. All of it is in the git history; the last
commit that contains it is `8c79b69` on the personal repository's `main` (the company repository's `main` at that time, `ebf4847`, had the
same files).

```bash
git show 8c79b69:docs/PROGRESS.md      # read one old file
# bring the tests back, with the unused modules some of them cover
git checkout 8c79b69 -- tests pyproject.toml control_plane eval/metrics.py worker/examiner/flow.py
```
