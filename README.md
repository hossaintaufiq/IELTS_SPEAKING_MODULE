# Speaking Service

Self-hosted IELTS Speaking practice service: an AI examiner that speaks, listens and runs the three parts of the test. It runs on one GPU
server and is called by the company's website (ieltsup) over an API. No external AI APIs are used. It is practice material, never an
official IELTS score; scoring is not built yet.

**Start with [`docs/PROJECT_SUMMARY.md`](docs/PROJECT_SUMMARY.md)** for what works, what has not been verified and what comes next.

## Documents

| Document | What it covers |
|---|---|
| [`LATEST_STATUS.md`](docs/LATEST_STATUS.md) | Where work stands now, open questions and how to run the next test |
| [`PROJECT_SUMMARY.md`](docs/PROJECT_SUMMARY.md) | Status, next steps, known issues, measured performance, history |
| [`BUGS.md`](docs/BUGS.md) | Known bugs, how each was confirmed, and the order to fix them |
| [`ARCHITECTURE.md`](docs/ARCHITECTURE.md) | How the service is put together |
| [`API_CONTRACT_V1.md`](docs/API_CONTRACT_V1.md) | The API for the ieltsup server |
| [`EXAMINER_RULES_AND_PROMPTS.md`](docs/EXAMINER_RULES_AND_PROMPTS.md) | What the examiner says, asks, waits for and refuses |
| [`DEPLOY_SERVER.md`](docs/DEPLOY_SERVER.md) | Running it on a GPU server |
| [`DEPLOY_PUBLIC.md`](docs/DEPLOY_PUBLIC.md) | Giving it a public https address |
| [`GPU_PROVIDER_PRICING.md`](docs/GPU_PROVIDER_PRICING.md) | Hosting options and cost |
| [`DECISIONS.md`](docs/DECISIONS.md) | Why we chose what we chose, and open questions |

## Repository layout

| Folder | What it is |
|---|---|
| `worker/` | The service: examiner rules, speech recognition, voice, server and API |
| `web/` | Test bench page, run log and monitoring page (internal port) |
| `question_bank/` | Questions, cue cards and the list of words the examiner may repeat |
| `deploy/docker/` | The container image, compose file and supervisor |
| `deploy/public/` | Tunnel script for the public address |
| `deploy/vast/` | Renting and setting up a temporary GPU box for tests |
| `deploy/local/` | Running the service on a developer PC without a GPU |
| `eval/` | Operational checks: load test, public address check and the scripted candidates they use |
| `docs/` | The documents above |
| `tests/` | Automated tests |

## Local development

Run everything from the repository root, in a Python 3.10 to 3.12 environment with the packages in `deploy/docker/requirements.txt`.

```
python deploy/local/run_local.py mock     # no models: the examiner "speaks" beeps, to try screens and messages
python deploy/local/run_local.py voice    # speech recognition and voice on the CPU (needs the Kokoro files in .model-cache/)
```

Both serve `http://localhost:8080` (public: `/v1`, `/health`) and `http://localhost:8081` (internal: test bench, monitor, logs). Keys are
created once in `deploy/local/.env`. The CPU mode is slow and says nothing about quality or capacity.

## Tests

Run in the same environment as the service, with `pytest` installed:

```
python -m pytest
```

## Running on a server

One GPU server, one container with all three models and the service (`deploy/docker/`). Full guide: `docs/DEPLOY_SERVER.md`.

> **The image has not been built or run yet.** Expect to fix small things on the first build, and send us the error text.

Run every command from the repository root, on Linux.

### 1. Get the code

```bash
git clone https://github.com/rbrclabs/local_first_speaking_module.git
cd local_first_speaking_module
```

### 2. Build the image

Needs Docker and internet access. No GPU and no keys are needed to build. It downloads several GB, so keep plenty of disk free.

```bash
docker build --platform linux/amd64 -f deploy/docker/Dockerfile -t speaking-service:latest .
```

The dot at the end matters. `.dockerignore` sends only the service's folders to the build, never keys or recordings.

### 3. Push it to a private registry (only if another machine will run it)

The image holds the code and the question bank: keep the registry **private**. Example with GitHub's registry; log in with a token that may write packages.

```bash
docker login ghcr.io -u <github-user>
docker tag speaking-service:latest ghcr.io/rbrclabs/speaking-service:0.1.0
docker push ghcr.io/rbrclabs/speaking-service:0.1.0
```

On the server that will run it (it also needs this repository, for the compose file):

```bash
docker login ghcr.io -u <github-user>
docker pull ghcr.io/rbrclabs/speaking-service:0.1.0
docker tag ghcr.io/rbrclabs/speaking-service:0.1.0 speaking-service:latest
```

### 4. Prepare the GPU server

One NVIDIA card with 24 GB, 32 GB RAM, 100 GB disk, a recent NVIDIA driver, Docker with the compose plugin, and the NVIDIA Container Toolkit. A rented container (such as a vast.ai instance) cannot run Docker.

```bash
sudo systemctl enable docker                                  # so the service comes back after a reboot
docker run --rm --gpus all ubuntu nvidia-smi                  # must list the GPU
```

### 5. Set the keys (once, on the server)

```bash
cp deploy/docker/.env.example deploy/docker/.env
python3 -c "import secrets; print(secrets.token_urlsafe(32))" # run three times, one value per key
nano deploy/docker/.env                                       # SERVICE_API_KEYS, MONITOR_KEY, TOKEN_SECRET, ALLOWED_ORIGINS
chmod 600 deploy/docker/.env
```

Never commit this file or send it in a chat.

### 6. Start it

```bash
docker compose -f deploy/docker/compose.yaml up -d --no-build
docker compose -f deploy/docker/compose.yaml logs -f          # the supervisor's messages (Ctrl+C leaves them)
curl -s http://127.0.0.1:8080/health                          # wait for "ready": true
```

To build and start in one step on the GPU server itself, replace `--no-build` with `--build` (steps 2 and 3 are then not needed). The first start also downloads the speech and language models and can take a long while.

### 7. Check it and run it

```bash
docker compose -f deploy/docker/compose.yaml ps               # "healthy" once it is ready
docker compose -f deploy/docker/compose.yaml exec speaking tail -f /data/logs/web.log      # also vllm.log
docker compose -f deploy/docker/compose.yaml exec speaking \
  /opt/app/bin/python -m eval.load_test --sessions 1 --api-key <one key from SERVICE_API_KEYS> \
  --model /opt/models/kokoro-v1.0.onnx --voices /opt/models/voices-v1.0.bin                # one scripted test
docker compose -f deploy/docker/compose.yaml down             # stop (models, recordings and logs are kept)
```

Give port 8080 an https address before anyone outside the server uses it (`docs/DEPLOY_PUBLIC.md`). Port 8081 (monitor and logs) is never public.

## Server settings (environment variables)

| Variable | What it does |
|---|---|
| `SERVICE_API_KEYS` | API keys for `/v1`, comma separated, one per caller. **With none set, every `/v1` call is refused.** |
| `TOKEN_SECRET` | At least 32 random characters. Signs the short-lived browser tokens (`POST /v1/tokens`); the service refuses to start without it. Changing it voids every token. |
| `TOKEN_TTL_S` | How long a token can be used to open a test (default 120, between 10 and 600). The test itself may run longer. |
| `ALLOWED_ORIGINS` | The websites whose pages may open a test from a browser: exact origins, comma separated, e.g. `https://ieltsup.org,https://www.ieltsup.org`. No wildcard, path or trailing slash; plain `http` only for localhost. **Not set: no browser is allowed** (a start-up warning says so). Callers that send no `Origin` header (ieltsup's server, our load test) are not browsers and are not affected. |
| `MONITOR_KEY` | Key for the monitoring page. **With none set, the page is closed** (except in `MOCK=1`). |
| `HOST`, `PORT` | Address of the **public** port (default `127.0.0.1:8080`): serves only `/v1/...` and `/health`. This is the one to expose. |
| `INTERNAL_HOST`, `INTERNAL_PORT` | Address of the **internal** port (default `127.0.0.1:8081`): test bench page and `/ws`, `/monitor`, run log, server log. The service refuses to start if `INTERNAL_HOST` is not a loopback address (unless `INTERNAL_ALLOW_REMOTE=1`); reach it with an SSH tunnel. |
| `SINGLE_PORT` | `1` serves everything on `PORT`, as before. For local development only: it puts the bench and monitor wherever `/v1` is. |
| `MAX_SESSIONS` | Tests allowed at once (default 6). Over that, a new test is refused with close code 1013. Kept at or below `SAFE_MAX_SESSIONS` (default 20; the 24 GB card broke at 29). `ALLOW_UNSAFE_MAX_SESSIONS=1` lifts the ceiling, for the load test that looks for the breaking point. |
| `GPU_MIN_FREE_MB` | A new test is refused ("Server is busy", close 1013) while less than this much GPU memory is free (default 1500). Read with `nvidia-smi` every `GPU_POLL_S` seconds (default 5); with no NVIDIA GPU this guard is off. |
| `SLOW_P95_S`, `SLOW_CLEAR_P95_S`, `REPLY_WINDOW_S`, `REPLY_MIN_SAMPLES` | A new test is refused while the 95th percentile of the last 60 s of reply delays (at least 10 replies; from the end of the candidate's speech to the examiner's voice) is above 12 s; it opens again below 8 s. Tests already running are never touched. |
| `RECYCLE_ON_LEAK` | `1`: with no test running, if GPU memory is still more than `RECYCLE_EXTRA_MB` (3000) above its start-up level (read when the models have loaded, before the first test) after a cleanup, the service exits with code 75 and `start_web.sh` starts it again. Off by default; `deploy/vast/setup_instance.sh` and the container turn it on. |
| `SILENCE_S` | Seconds of silence before the examiner repeats a question, and again before moving on (default 10). |
| `KOKORO_MAX_CONCURRENT` | Most sentences turned into speech at the same moment (default 4). The voice model keeps GPU memory for each one running. |
| `SAVE_EVERY_S` | A running test is saved this often, so a crash loses little (default 30). |
| `RETENTION_DAYS` | Saved tests (transcript and recording) are deleted this many days after they were saved: at start, then every hour (default 30). `0` keeps them for ever; a value that is not a number also deletes nothing. Server logs are not covered. |
| `MAX_RECORDING_S` | How much of a candidate's microphone is recorded per test, in seconds (default 1800). It is held in memory until the test ends: about 58 MB per test at the limit. A record whose recording was cut says `recording_truncated: true`. |
| `ACCESS_CODE` | Optional code for the browser test bench pages (`/`, `/logs`). Does not apply to `/v1` or the monitor. |
| `MONITOR_SLOW_S` | A reply slower than this many seconds counts as slow on the monitor (default 8; typical delays are 3 to 5 s). |
| `CAPTIONS` | `off` switches live captions off completely (the small caption model is not even loaded). Default on. |
| `CAPTION_WINDOW_S` | Live captions re-decode only the last N seconds of speech (default 8; it was 15). |
| `CAPTION_INTERVAL_S` | Seconds between caption updates (default 1.2; it was 0.9). |
| `CAPTION_MAX_CONCURRENT` | Most caption decodes at one moment in the whole server (default 2). A caption that finds them busy is skipped, so captions can never delay a real answer. The monitor shows how many were skipped. |

The overload numbers (`GPU_MIN_FREE_MB`, `SLOW_P95_S` ...) come from one measurement series on one RTX 3090 (`docs/PROJECT_SUMMARY.md`, section 4). They are first guesses until the next GPU session; `/api/monitor` shows the live values under `load` (reply delay, GPU memory, refusals by reason).

The caption defaults are a first guess to be tuned by the load test below, not measured values.

## Load test (run on the GPU box)

`eval/load_test.py` runs N scripted candidates at once and reports reply delay (p50, p95), refusals, errors and, with `--gpu`, the busiest the GPU got.
Run one session first as the baseline, then more, and keep `/monitor` open while it runs:

```
python -m eval.load_test --sessions 1 --report base.json    # bench /ws on the internal port 8081; with --api-key it uses /v1/session on 8080
python -m eval.load_test --sessions 3 --baseline base.json
python -m eval.load_test --sessions 9 --baseline base.json --gpu --report nine.json     # add --part2 for the long talk
```

To find the breaking point (as in the earlier GPU tests) start the service with the guards off, otherwise it refuses the extra tests, which is what it should do:
`MAX_SESSIONS=200 ALLOW_UNSAFE_MAX_SESSIONS=1 GPU_MIN_FREE_MB=0 SLOW_P95_S=100000`. To check the guards, run the same ramp with the normal settings and expect refusals instead of silent tests.

It passes when the p95 reply delay is no more than 1 s (`--allow-extra-s`) above the baseline and nobody is refused or left without a reply.
The examiner deliberately waits about 2 s for the candidate's pause, so the delay of a single session is never near zero: compare, do not expect 2 s.
To compare caption settings run the same test with `CAPTIONS=off` and with the defaults. Use `--audio wav --wav a.wav b.wav` for your own 16 kHz mono
recordings; `--audio fake` (noise) only checks that sessions connect. Use `--api-key` to test the service API (`/v1/session`) instead of the bench.

## Checking the public address

`python -m eval.check_public --base https://<public address> --origin https://<ieltsup site> --api-key <key>` looks at the service from the outside
(certificate, nothing internal reachable, key and CORS rules, headers, token round trip) and exits non-zero if the address is not fit to hand over.
See `docs/DEPLOY_PUBLIC.md`.

## Monitoring page

Open `http://localhost:8081/monitor?key=<MONITOR_KEY>` (internal port, through the SSH tunnel) once; the browser keeps a cookie after that. It shows whether the service is ready,
tests running against the limit, every live test, reply-delay figures (p50, p95), recent tests with how each ended, failures
(warnings and errors the service logged, plus tests that were aborted, failed, had errors or slow replies) and the server log.
Scripts can read the same data from `GET /api/monitor` with `Authorization: Bearer <MONITOR_KEY>`. It never includes what a candidate said.
