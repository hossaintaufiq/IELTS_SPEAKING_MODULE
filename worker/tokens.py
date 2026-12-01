"""One-use signed tokens that let a browser open a test without an API key."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass

SECRET_MIN_LEN = 32
TTL_DEFAULT_S = 120
TTL_MAX_S = 600
MAX_TOKEN_CHARS = 1024
VERSION = 1


class TokenError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Claims:
    jti: str
    external_user_id: str
    hour: int | None
    exp: float


def secret() -> bytes | None:
    """TOKEN_SECRET, or None if missing or too short."""
    value = os.getenv("TOKEN_SECRET", "")
    return value.encode() if len(value) >= SECRET_MIN_LEN else None


def ttl_s() -> int:
    try:
        value = int(os.getenv("TOKEN_TTL_S", TTL_DEFAULT_S))
    except ValueError:
        value = TTL_DEFAULT_S
    return max(10, min(value, TTL_MAX_S))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(key: bytes, part: str) -> str:
    return _b64(hmac.new(key, part.encode(), hashlib.sha256).digest())


def mint(external_user_id: str, hour: int | None = None, *, now: float | None = None) -> dict:
    """Create a token."""
    key = secret()
    if key is None:
        raise RuntimeError("TOKEN_SECRET is not set (at least 32 characters)")
    issued = time.time() if now is None else now
    ttl = ttl_s()
    payload = {"v": VERSION, "jti": secrets.token_urlsafe(12), "sub": external_user_id, "iat": int(issued), "exp": int(issued) + ttl}
    if hour is not None:
        payload["hour"] = hour
    part = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return {"token": f"{part}.{_sign(key, part)}", "expires_at": payload["exp"], "expires_in": ttl}


def verify(token: str, *, now: float | None = None) -> Claims:
    """Check a token and return its claims."""
    key = secret()
    if key is None or not isinstance(token, str) or len(token) > MAX_TOKEN_CHARS or token.count(".") != 1:
        raise TokenError("token_invalid")
    part, _, signature = token.partition(".")
    if not hmac.compare_digest(signature.encode(), _sign(key, part).encode()):  # check the signature before reading
        raise TokenError("token_invalid")
    try:
        payload = json.loads(_unb64(part))
        jti, sub, exp, hour = payload["jti"], payload["sub"], float(payload["exp"]), payload.get("hour")
        if payload.get("v") != VERSION or not isinstance(jti, str) or not isinstance(sub, str) or not sub:
            raise ValueError
        if hour is not None and (not isinstance(hour, int) or isinstance(hour, bool) or not 0 <= hour <= 23):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise TokenError("token_invalid") from None
    if (time.time() if now is None else now) >= exp:
        raise TokenError("token_expired")
    return Claims(jti=jti, external_user_id=sub, hour=hour, exp=exp)


class UsedTokens:
    """Tokens already used."""

    def __init__(self):
        self._seen: dict[str, float] = {}

    def consume(self, claims: Claims, *, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        self._seen = {j: e for j, e in self._seen.items() if e > current}
        if claims.jti in self._seen:
            return False
        self._seen[claims.jti] = claims.exp
        return True

    def __len__(self) -> int:
        return len(self._seen)


USED = UsedTokens()
