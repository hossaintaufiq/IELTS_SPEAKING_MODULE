# vast.ai test session: runbook

Goal: try the service on a rented GPU for a few hours (a live test, then the load test), and destroy the instance as soon as the results are
saved. vast.ai instances cannot run Docker, so this path installs the service directly; production uses `deploy/docker/`.

## Before renting (free)

1. Public SSH key is added in the vast.ai console (Account, SSH Keys). Private key: `~/.ssh/vast_ed25519`. Keys apply at instance creation, so this must happen first.
2. Create an API key in the console (Account, API Keys), under the account that holds the credit. Put it in `deploy/vast/.env` as `VAST_API_KEY=...` (copy `.env.example`). Never paste it into chat.

## Run (paid clock starts at step 2)

Use the venv Python from the repo root. The `vastai.exe` launcher is blocked on this PC, so everything goes through `vast.py`.

```
python deploy/vast/vast.py search
python deploy/vast/vast.py rent OFFER_ID --max-price 0.55          # dry run: prints price
python deploy/vast/vast.py rent OFFER_ID --max-price 0.55 --yes    # rents
python deploy/vast/vast.py status                                  # wait for "running", read SSH host/port
```

Offers are volatile: the list changes between calls, so an offer ID may vanish within seconds. If `rent` says "not found", run `search` again and rent the new ID straight away. Tested 2026-11-21: the price cap refuses an offer above `--max-price` correctly; no instance was ever created.

Pick offers with a high `Net_down`, `R` (reliability) above 98, and a $/hr you are comfortable with. Prefer on-demand over interruptible so the run is not cut off.

```
bash deploy/vast/upload.sh HOST PORT      # excludes .env, .venv, runs; NEVER use scp -r . (it would send your API key)
ssh -p PORT -i ~/.ssh/vast_ed25519 root@HOST -L 8081:localhost:8081
cd /root/work/speaking-service && bash deploy/vast/setup_instance.sh
```

The setup script starts the service itself (tmux session `web`). Wait for `Application startup complete` in `/root/work/vllm.log` and for
`"ready": true` from `curl -s http://127.0.0.1:8080/health`, then open `http://localhost:8081` on your PC (the SSH forward makes it a
localhost page, which browsers allow to use the mic).

To restart the service (for example after changing `/root/work/origins.env`):

```
tmux kill-session -t web
tmux new-session -d -s web /root/work/start_web.sh
```

Do not start `python -m worker.server` by hand: `start_web.sh` loads the three keys it needs from `/root/work/keys.env`.

The server has two ports. **8080 is public**: only `/v1/...` and `/health`. **8081 is internal** (loopback only): the test bench page, its
microphone socket, the monitor and the logs, so it is reached through the SSH forward above and never exposed. `setup_instance.sh` starts
it this way and keeps the generated keys in `/root/work/keys.env`.

Take the speaking test with headphones. Each run is saved to `runs/run_*.json` (transcript, phases, reply delays); `scp` it back
and use the UI's Download button too. UI-only dry run with no models: `MOCK=1 python -m worker.server`.

Then the load test, on the box (compare each run with the single-test baseline; options in the README):

```
python -m eval.load_test --sessions 1 --report base.json
python -m eval.load_test --sessions 9 --baseline base.json --gpu --report nine.json
nvidia-smi        # record the GPU memory used
```

Copy the reports and logs back with `scp`, and record the result in `docs/PROJECT_SUMMARY.md`.

## Finish (do not skip)

```
python deploy/vast/vast.py destroy INSTANCE_ID
python deploy/vast/vast.py status     # confirm no instance and check the remaining balance
```

Stopping an instance does not stop billing: disk charges continue. Only destroy ends it. A zero balance auto-stops instances and can lose unsaved work, so copy results off first.

## Known gaps

- A vast.ai host may have no access to Hugging Face: check the network right after the first SSH login.
- Offers vanish within seconds, some machines never accept SSH, and the account's SSH key may have to be attached with `attach ssh`.
- `setup_instance.sh` installs the newest vLLM; the container pins the version that ran on 2026-11-26.
