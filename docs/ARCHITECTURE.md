# Architecture

One service on one GPU server, packaged as one container (decisions D7 and D10). The company's website (ieltsup) uses it the way it would use
a speech provider: one WebSocket per test, one API key. ieltsup keeps booking, sign-in, proctoring and its own test records.

## Parts

| Part | Where | Job |
|---|---|---|
| Language model | vLLM, its own process, Qwen2.5-7B-Instruct-AWQ | Writes follow-up and discussion questions, behind an OpenAI-compatible address on the same server |
| Speech recognition | faster-whisper, in the service | Final transcripts and live captions |
| Voice | Kokoro, in the service | The examiner's speech |
| Voice pipeline | Pipecat (`worker/pipeline.py`) | Audio in, voice activity detection, recognition, voice, audio out |
| Exam rules | `worker/session.py`, `worker/examiner/` | The three parts, timing, which question comes next, what the examiner refuses to do |
| API and server | `worker/server.py`, `public.py`, `tokens.py`, `service_api.py` | `/v1`, `/health`, browser tokens, allowed websites, saved results |
| Safety and upkeep | `worker/load_guard.py`, `retention.py`, `monitor.py` | Refuses new tests when overloaded, deletes old tests, monitoring page |
| Supervisor | `deploy/docker/supervisor.py` | Starts the language model, then the service, and restarts either one |

## Network

| Port | Serves | Reachable from |
|---|---|---|
| 8080 (public) | `/v1/...` and `/health` only | The internet, through https (Cloudflare tunnel or a web server on the same machine) |
| 8081 (internal) | Test bench page and `/ws`, `/monitor`, run log, server log | The server itself only (SSH tunnel) |

ieltsup's server asks `POST /v1/tokens` for a one-use token; the student's browser opens `/v1/session` with it. No API key reaches a browser.

## One turn of a test

Candidate audio, then voice activity detection, then the transcript. The examiner waits for the candidate to finish (the wait adapts to the
answer), the exam rules pick the next line (fixed script, question bank, or a checked language model question with a bank fallback), and the
voice speaks it. If the language model is unavailable, tests continue with bank questions.

## Data

Each test leaves a record (`runs/run_*.json`, with the transcript) and the candidate's recording (`.wav`). Both are written while
the test runs (every `SAVE_EVERY_S`, default 30 s) and deleted after `RETENTION_DAYS` (default 30). There is no database.

## Earlier design

The first plan had a separate control plane with leases, a database and a job queue. It was not built. Its diagrams are on the Whimsical board
"IELTS Speaking Service - Architecture & Plan" (Edumax Labs workspace): https://whimsical.com/DH9KKjvdcwEWYpGkVubkjh
