"""Demo sessions: HMAC-signed tokens and token-bucket rate limits.

A session token carries the session id, the visitor's analytics id and an expiry, signed with
HMAC-SHA256. Any replica can verify it without shared state, so the service scales out without
a session store. Rate limits are per replica (in memory): good enough to stop a script hammering
one replica, and the edge in front of the service is the place for global limits.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass

# PostHog distinct ids are UUIDv7 strings by default; accept any short printable id.
DISTINCT_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class InvalidToken(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Session:
    session_id: str
    distinct_id: str
    expires_at: int


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class TokenSigner:
    def __init__(self, secret: str, ttl_s: int) -> None:
        if len(secret) < 16:
            raise ValueError("session secret must be at least 16 characters")
        self._key = hashlib.sha256(secret.encode()).digest()
        self.ttl_s = ttl_s

    def _sign(self, payload: bytes) -> str:
        return _b64(hmac.new(self._key, payload, hashlib.sha256).digest())

    def issue(self, distinct_id: str, now: float | None = None) -> tuple[str, Session]:
        if not DISTINCT_ID_RE.match(distinct_id):
            raise ValueError("invalid distinct_id")
        issued = int(now if now is not None else time.time())
        session = Session(str(uuid.uuid4()), distinct_id, issued + self.ttl_s)
        payload = json.dumps(
            {"sid": session.session_id, "did": distinct_id, "exp": session.expires_at},
            separators=(",", ":"),
        ).encode()
        return f"{_b64(payload)}.{self._sign(payload)}", session

    def verify(self, token: str, now: float | None = None) -> Session:
        try:
            body, sig = token.split(".", 1)
            payload = _unb64(body)
        except ValueError as exc:
            raise InvalidToken("malformed token") from exc
        if not hmac.compare_digest(sig, self._sign(payload)):
            raise InvalidToken("bad signature")
        data = json.loads(payload)
        if int(data["exp"]) < (now if now is not None else time.time()):
            raise InvalidToken("expired")
        return Session(str(data["sid"]), str(data["did"]), int(data["exp"]))


class RateLimiter:
    """Token buckets keyed by an arbitrary string, with a bounded LRU of keys."""

    def __init__(self, burst: int, per_s: float, max_keys: int = 100_000) -> None:
        self.burst = float(burst)
        self.per_s = per_s
        self.max_keys = max_keys
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def allow(self, key: str, now: float | None = None) -> tuple[bool, float]:
        """Take one token. Returns (allowed, seconds until a token is available)."""
        t = now if now is not None else time.monotonic()
        tokens, last = self._buckets.pop(key, (self.burst, t))
        tokens = min(self.burst, tokens + (t - last) * self.per_s)
        allowed = tokens >= 1.0
        if allowed:
            tokens -= 1.0
        self._buckets[key] = (tokens, t)
        while len(self._buckets) > self.max_keys:
            self._buckets.popitem(last=False)
        wait = 0.0 if allowed else (1.0 - tokens) / self.per_s
        return allowed, wait
