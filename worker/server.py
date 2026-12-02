"""Web server: the API, the test page and the monitor. MOCK=1 runs without models."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import math
import os
import re
import struct
import threading
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from worker import caption_budget
from worker import load_guard
from worker import public
from worker import retention
from worker import monitor as mon
from worker import service_api as svc
from worker import session as sess
from worker import tokens
from worker.session import ExamSession

log = logging.getLogger("speaking.server")
READY = {"done": False, "error": ""}
mon.install_failure_log()
WEB = Path(__file__).resolve().parent.parent / "web"
MOCK = os.getenv("MOCK") == "1"


app = FastAPI(title="Speaking test bench")


# Access code for the test pages (ACCESS_CODE)
ACCESS = {"code": os.getenv("ACCESS_CODE", "")}
COOKIE = "access"
MONITOR_PATHS = ("/api/live", "/api/runs", "/api/serverlog/")


def _code_from(scope) -> tuple[bool, bool]:
    """Return (allowed, code came from the link)."""
    want = ACCESS["code"]
    key = (parse_qs(scope.get("query_string", b"").decode("latin-1")).get("key") or [""])[0]
    if key and hmac.compare_digest(key, want):
        return True, True
    headers = dict(scope.get("headers") or [])
    for part in headers.get(b"cookie", b"").decode("latin-1").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and value and hmac.compare_digest(value, want):
            return True, False
    return False, False


class AccessCodeMiddleware:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        # /v1 and the monitor use their own keys.
        if (scope["type"] not in ("http", "websocket") or not ACCESS["code"] or path in ("/health", "/monitor", "/api/monitor")
                or path.startswith(MONITOR_PATHS) or path.startswith("/v1/")):
            return await self.inner(scope, receive, send)
        ok, from_link = _code_from(scope)
        if not ok:
            if scope["type"] == "websocket":
                await receive()
                return await send({"type": "websocket.close", "code": 1008, "reason": "Access code needed"})
            body = b"Access code needed. Open the link you were given (it ends in ?key=...)."
            await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"text/plain"), (b"content-length", str(len(body)).encode())]})
            return await send({"type": "http.response.body", "body": body})
        if scope["type"] == "http" and from_link:
            async def with_cookie(message):
                if message["type"] == "http.response.start":
                    message = {**message, "headers": [*message.get("headers", []),
                                                      (b"set-cookie", f"{COOKIE}={ACCESS['code']}; Path=/; HttpOnly; SameSite=Lax; Max-Age=86400".encode())]}
                await send(message)
            return await self.inner(scope, receive, with_cookie)
        return await self.inner(scope, receive, send)


app.add_middleware(AccessCodeMiddleware)

if not MOCK:
    from worker import warm

    try:
        warm.install()  # must run before pipecat's Kokoro import
    except Exception:
        log.warning("model cache not installed; sessions will load models themselves")

    @app.on_event("startup")
    async def _require_keys():
        if MOCK:
            return
        try:
            origins = public.parse_origins(os.getenv("ALLOWED_ORIGINS", ""))
        except ValueError as e:
            raise RuntimeError(f"Refusing to start: {e}") from None
        if not origins:
            log.warning("ALLOWED_ORIGINS is not set: no browser can open a test (server-to-server callers still can)")
        missing = [n for n, v in (("SERVICE_API_KEYS", svc.configured_keys()), ("MONITOR_KEY", os.getenv("MONITOR_KEY", "")),
                                  ("TOKEN_SECRET (at least 32 characters)", tokens.secret())) if not v]
        if missing:
            raise RuntimeError(f"Refusing to start: set {' and '.join(missing)} (see README, Server settings). MOCK=1 needs none.")

    WATCH: dict = {}

    async def _watch_gpu():
        """Watch GPU memory and restart if it is not freed."""
        while True:
            await asyncio.sleep(load_guard._float("GPU_POLL_S", 5))
            try:
                reading = await asyncio.to_thread(load_guard.read_gpu_memory)
                if GUARD.watch_step(running_tests(), reading, ready=is_ready()) == "recycle":
                    logging.shutdown()
                    os._exit(load_guard.RESTART_EXIT_CODE)
            except Exception:
                log.exception("GPU watcher failed; it will try again")

    @app.on_event("startup")
    async def _start_gpu_watcher():
        WATCH["task"] = asyncio.create_task(_watch_gpu())

    async def _delete_old_tests():
        """Delete old tests every hour."""
        while True:
            try:
                deleted = await asyncio.to_thread(retention.purge, sess.RUNS, retention.retention_days())
                if deleted:
                    log.info("deleted %d saved test files older than the retention period", len(deleted))
            except Exception:
                log.exception("deleting old tests failed; it will try again")
            await asyncio.sleep(retention.PURGE_EVERY_S)

    @app.on_event("startup")
    async def _start_retention():
        WATCH["retention"] = asyncio.create_task(_delete_old_tests())

    @app.on_event("startup")
    async def _preload_models():
        def work():
            try:
                warm.preload()
                from worker.examiner.llm import generate_json
                asyncio.run(generate_json("Reply as JSON.", 'Reply with {"ok": true}.', timeout=60))
                # Record the baseline before accepting tests.
                GUARD.record_baseline(load_guard.read_gpu_memory())
            except Exception as e:
                log.exception("model preload failed; sessions will load models on demand")
                READY["error"] = f"{type(e).__name__}: {e}"[:200]
            finally:
                READY["done"] = True

        threading.Thread(target=work, daemon=True).start()


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


LIVE: dict = {"session": None}
SESSIONS: dict[str, ExamSession] = {}
GUARD = load_guard.GUARD
MAX_SESSIONS = load_guard.safe_max_sessions(int(os.getenv("MAX_SESSIONS", "6")))


@app.get("/logs")
def logs_page():
    return RedirectResponse("/monitor#runlog")


@app.get("/api/live")
def live_run(request: Request, id: str = ""):
    """Live events of one test or all tests."""
    if (denied := _monitor_guard(request)) is not None:
        return denied
    listing = [{"id": k, "device": v.device, "phase": v.phase, "started": v.started, "active": v.started and v.phase != "done"}
               for k, v in SESSIONS.items()]
    if id == "all":
        merged = [{**e, "dev": v.device or k[:4]} for k, v in SESSIONS.items() for e in v.log]
        merged.sort(key=lambda e: e.get("at", 0))
        return {"active": any(x["active"] for x in listing), "started": bool(listing), "phase": "", "events": merged, "sessions": listing}
    s = SESSIONS.get(id) if id else LIVE["session"]
    if s is None:
        return {"active": False, "started": False, "events": [], "sessions": listing}
    return {"active": s.started and s.phase != "done", "started": s.started, "phase": s.phase, "device": s.device,
            "events": list(s.log), "sessions": listing}


RUN_NAME = re.compile(r"^run_\d{8}_\d{6}(?:_\d{1,8})?$")


@app.get("/api/runs")
def list_runs(request: Request):
    """Saved runs, newest first."""
    if (denied := _monitor_guard(request)) is not None:
        return denied
    runs, _ = mon.recent_runs(sess.RUNS)  # the same tests the monitor lists
    found = [(sess.RUNS / f"{r['run']}.json", r["device"]) for r in runs]
    return [{"name": f.stem, "kb": round(f.stat().st_size / 1024), "saved": f.stat().st_mtime, "device": device} for f, device in found]


@app.get("/api/runs/{name}")
def get_run(name: str, request: Request):
    if (denied := _monitor_guard(request)) is not None:
        return denied
    if not RUN_NAME.match(name):  # the name becomes a file name
        raise HTTPException(404, "no such run")
    path = sess.RUNS / f"{name}.json"
    if not path.exists():
        raise HTTPException(404, "no such run")
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")))


LOG_DIR = Path(os.getenv("LOG_DIR", "/root/work"))
LOG_NAMES = {"web": "web.log", "vllm": "vllm.log", "setup": "setup.log"}
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


@app.get("/api/serverlog/{name}")
def server_log(request: Request, name: str, lines: int = 300, q: str = "", hide_debug: bool = True):
    """Last lines of a server log."""
    if (denied := _monitor_guard(request)) is not None:
        return denied
    if name not in LOG_NAMES:
        raise HTTPException(404, "no such log")
    path = LOG_DIR / LOG_NAMES[name]
    if not path.exists():
        return {"name": name, "path": str(path), "exists": False, "lines": []}
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 600_000))
        text = f.read().decode("utf-8", "replace")
    rows = [ANSI.sub("", r) for r in text.splitlines()]
    if hide_debug:
        rows = [r for r in rows if "| DEBUG" not in r and "DEBUG:" not in r]
    if q:
        rows = [r for r in rows if q.lower() in r.lower()]
    return {"name": name, "path": str(path), "exists": True, "lines": rows[-max(10, min(lines, 2000)):]}


def is_ready() -> bool:
    return MOCK or (READY["done"] and not READY["error"])


def running_tests() -> int:
    return sum(1 for v in SESSIONS.values() if v.phase != "done")


@app.get("/health")
def health(request: Request):
    running = running_tests()
    decision = GUARD.accepting(running, MAX_SESSIONS)
    body = {"ok": True, "tests_running": running, "max_tests": MAX_SESSIONS, "version": svc.API_VERSION, "ready": is_ready(),
            "accepting": is_ready() and decision.ok, "busy_reason": decision.reason}
    if not request.scope.get(public.PUBLIC_MARK):  # no internal details in public
        body.update(mock=MOCK, models_error=READY["error"])
    return body


async def _serve(websocket: WebSocket, session: ExamSession, *, service: bool = False) -> None:
    """Run one test, then save and forget it."""
    LIVE["session"] = session
    SESSIONS[session.test_id] = session

    async def close_when_done():
        SESSIONS.pop(session.test_id, None)          # the result can be fetched from now on
        await websocket.close(code=1000)

    try:
        if service:
            session.on_done = close_when_done
            await websocket.send_json({"type": "test", "id": session.test_id})
        if MOCK:
            await run_mock(websocket, session)
        else:
            await run_real(websocket, session)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        if not service:
            raise
        log.exception("test %s failed", session.test_id)
        session.status, session.end_reason = "failed", session.end_reason or "error"
        try:
            await websocket.send_json({"type": "error", "code": "internal", "message": f"{type(e).__name__}"})
            await websocket.close(code=1011)
        except Exception:
            pass
    finally:
        SESSIONS.pop(session.test_id, None)
        path = session.abort() if session.started else None
        if path:
            log.info("saved run log %s", path)


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await websocket.accept()
    decision = GUARD.admit(running_tests(), MAX_SESSIONS)
    if not decision.ok:
        await websocket.close(code=1013, reason=decision.message)
        return
    session = ExamSession(send=websocket.send_json)
    session.can_skip = True
    session.device = (websocket.query_params.get("device") or "")[:40]
    await _serve(websocket, session)


# Service API (docs/API_CONTRACT_V1.md)
@app.post("/v1/tokens")
async def v1_tokens(request: Request):
    """Give ieltsup a one-use token for a student."""
    if (denied := _guard(request)) is not None:
        return denied
    if tokens.secret() is None:
        return svc.error(503, "no_token_secret", "The service has no token secret configured")
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return svc.error(400, "invalid_request", "Send a JSON object: {\"external_user_id\": \"...\", \"hour\": 0-23 (optional)}")
    external, hour = body.get("external_user_id"), body.get("hour")
    if not isinstance(external, str) or not 1 <= len(external.strip()) <= 120:
        return svc.error(400, "invalid_request", "external_user_id is required (1 to 120 characters)")
    if hour is not None and (not isinstance(hour, int) or isinstance(hour, bool) or not 0 <= hour <= 23):
        return svc.error(400, "invalid_request", "hour must be a whole number from 0 to 23")
    return JSONResponse(tokens.mint(external.strip(), hour), headers={"Cache-Control": "no-store"})


REFUSALS = {"token_invalid": "The token is not valid; ask for a new one", "token_expired": "The token has expired; ask for a new one",
            "token_used": "The token was already used; ask for a new one", "origin_not_allowed": "This website is not allowed to open a test"}


async def _tell_and_close(websocket: WebSocket, code: str) -> None:
    """Send the reason and close."""
    await websocket.send_json({"type": "error", "code": code, "message": REFUSALS[code]})
    await websocket.close(code=1008)


async def _refuse(websocket: WebSocket, code: str) -> None:
    """Accept only to refuse."""
    await websocket.accept()
    await _tell_and_close(websocket, code)


@app.websocket("/v1/session")
async def v1_session(websocket: WebSocket):
    """One live test, by API key or browser token."""
    params = websocket.query_params
    claims = None
    if not public.origin_allowed(websocket.headers.get("origin")):
        return await _refuse(websocket, "origin_not_allowed")
    if params.get("token") is not None:
        try:
            claims = tokens.verify(params["token"])
        except tokens.TokenError as e:
            return await _refuse(websocket, e.code)
        external, hour = claims.external_user_id, claims.hour
    else:
        # Closing before accept() returns HTTP 403.
        if svc.check_bearer(websocket.headers.get("authorization")) != "ok":
            await websocket.close(code=1008)
            return
        external = (params.get("external_user_id") or "").strip()[:120]
        hour_text = params.get("hour")
        if not external or (hour_text is not None and not (hour_text.isdigit() and 0 <= int(hour_text) <= 23)):
            await websocket.close(code=1008)
            return
        hour = int(hour_text) if hour_text is not None else None
    await websocket.accept()
    if not is_ready():
        await websocket.close(code=1013, reason="Service is starting")
        return
    decision = GUARD.admit(running_tests(), MAX_SESSIONS)
    if not decision.ok:
        await websocket.close(code=1013, reason=decision.message)
        return
    # Use the token only now, so a refused one can retry.
    if claims is not None and not tokens.USED.consume(claims):
        await _tell_and_close(websocket, "token_used")
        return
    session = ExamSession(send=websocket.send_json, hour=hour)
    session.external_user_id = external
    session.can_skip = claims is None
    session.device = (params.get("device") or "")[:40]
    await _serve(websocket, session, service=True)


def _guard(request: Request):
    """Error response for a bad API key."""
    return svc.auth_error(svc.check_bearer(request.headers.get("authorization")))


@app.get("/v1/tests/{test_id}")
def v1_test(test_id: str, request: Request):
    if (denied := _guard(request)) is not None:
        return denied
    live = SESSIONS.get(test_id) if svc.TEST_ID.match(test_id) else None
    if live is not None:
        stamps = [e["at"] for e in live.log if "at" in e]
        return {"id": live.test_id, "external_user_id": live.external_user_id, "status": live.status, "started_at": stamps[0] if stamps else None,
                "ended_at": None, "end_reason": "", "phase": live.phase}
    path = svc.run_file(test_id)
    if path is None:
        return svc.error(404, "not_found", "No such test")
    return svc.summary(svc.load_record(path))


@app.get("/v1/tests/{test_id}/result")
def v1_result(test_id: str, request: Request):
    if (denied := _guard(request)) is not None:
        return denied
    if test_id in SESSIONS:
        return svc.error(404, "not_finished", "The test is still running")
    path = svc.run_file(test_id)
    if path is None:
        return svc.error(404, "not_found", "No such test")
    return JSONResponse(svc.load_record(path))


@app.get("/v1/tests/{test_id}/assessment")
def v1_assessment(test_id: str, request: Request):
    """Estimated band of a finished test."""
    if (denied := _guard(request)) is not None:
        return denied
    if test_id in SESSIONS:
        return svc.error(404, "not_finished", "The test is still running")
    path = svc.run_file(test_id)
    if path is None:
        return svc.error(404, "not_found", "No such test")
    found = svc.load_record(path).get("assessment")
    if not found:
        return svc.error(404, "not_assessed", "This test has no assessment")
    return {"id": test_id, **{k: found[k] for k in ("band", "estimated", "pronunciation_assessed", "why") if k in found}}


@app.get("/v1/tests/{test_id}/audio")
def v1_audio(test_id: str, request: Request):
    if (denied := _guard(request)) is not None:
        return denied
    if test_id in SESSIONS:
        return svc.error(404, "not_finished", "The test is still running")
    path = svc.run_file(test_id)
    wav = path.with_suffix(".wav") if path else None
    if wav is None or not wav.exists():
        return svc.error(404, "not_found", "No recording for this test")
    return FileResponse(wav, media_type="audio/wav")


# Monitoring page
MONITOR_COOKIE = "monitor"


def _monitor_verdict(request: Request, *, from_link_ok: bool = False) -> tuple[str, bool]:
    """Check the monitor key; closed if none is set (except mock)."""
    want = os.getenv("MONITOR_KEY", "")
    if not want:
        return ("ok", False) if MOCK else ("no_key", False)
    scheme, _, bearer = (request.headers.get("authorization") or "").partition(" ")
    offered = [(bearer.strip(), False)] if scheme.lower() == "bearer" else []
    offered.append((request.cookies.get(MONITOR_COOKIE, ""), False))
    if from_link_ok:
        offered.append((request.query_params.get("key", ""), True))
    for value, link in offered:
        if value and hmac.compare_digest(value.encode(), want.encode()):
            return "ok", link
    return "bad", False


def _monitor_denied(verdict: str):
    if verdict == "no_key":
        return PlainTextResponse("The monitoring page is closed: set MONITOR_KEY on the server.", status_code=503)
    return PlainTextResponse("Monitor key needed. Open /monitor?key=<your key> once.", status_code=401, headers={"WWW-Authenticate": "Bearer"})


def _monitor_guard(request: Request):
    """Refusal for monitor data, or None."""
    verdict, _ = _monitor_verdict(request)
    return None if verdict == "ok" else _monitor_denied(verdict)


@app.get("/monitor")
def monitor_page(request: Request):
    verdict, from_link = _monitor_verdict(request, from_link_ok=True)
    if verdict != "ok":
        return _monitor_denied(verdict)
    response = FileResponse(WEB / "monitor.html")
    if from_link:
        response.set_cookie(MONITOR_COOKIE, os.getenv("MONITOR_KEY", ""), httponly=True, samesite="lax", max_age=86400, path="/")
    return response


@app.get("/api/monitor")
def monitor_data(request: Request):
    verdict, _ = _monitor_verdict(request)
    if verdict != "ok":
        return _monitor_denied(verdict)
    return mon.snapshot(sessions=SESSIONS, runs_dir=sess.RUNS, max_tests=MAX_SESSIONS, ready=is_ready(), models_error=READY["error"],
                        mock=MOCK, version=svc.API_VERSION, captions=caption_budget.BUDGET.stats(), load=GUARD.stats())


async def run_real(websocket: WebSocket, session: ExamSession):
    from pipecat.pipeline.runner import PipelineRunner

    from worker.pipeline import WorkerConfig, build_task

    session.await_audio = True
    task = build_task(websocket, WorkerConfig(), session)
    await PipelineRunner(handle_sigint=False).run(task)


async def run_mock(websocket: WebSocket, session: ExamSession):
    """Fake examiner that beeps, for testing screens."""

    class FakeTask:
        async def queue_frames(self, frames):
            await websocket.send_bytes(beep())

    session.task = FakeTask()
    while True:
        msg = await websocket.receive()
        if msg.get("type") == "websocket.disconnect":
            return
        if msg.get("text"):
            await session.handle_control(json.loads(msg["text"]))
        elif msg.get("bytes"):
            session.note_audio(msg["bytes"])


def beep(ms: int = 300, hz: int = 660, rate: int = 24000) -> bytes:
    n = rate * ms // 1000
    return b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * hz * i / rate))) for i in range(n))


app.mount("/static", StaticFiles(directory=WEB), name="static")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    host, port = os.getenv("HOST", "127.0.0.1"), int(os.getenv("PORT", "8080"))

    if os.getenv("SINGLE_PORT") == "1":
        public.serve_single(app, host=host, port=port)
    else:
        internal_host, internal_port = public.internal_address()
        raise SystemExit(asyncio.run(public.serve_both(app, public_host=host, public_port=port,
                                                       internal_host=internal_host, internal_port=internal_port)))
