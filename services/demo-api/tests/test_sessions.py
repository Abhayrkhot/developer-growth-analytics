from __future__ import annotations

import pytest
from dga_demo.sessions import InvalidToken, RateLimiter, TokenSigner, _b64, _unb64

SECRET = "test-secret-at-least-16"


def test_token_round_trip() -> None:
    s = TokenSigner(SECRET, ttl_s=60)
    token, session = s.issue("0190c1f2-7a3b-7c4d-8e9f-0123456789ab", now=1000)
    got = s.verify(token, now=1010)
    assert got == session
    assert got.expires_at == 1060


@pytest.mark.parametrize("bad", ["", "x", "a.b", "e30.AAAA"])
def test_malformed_tokens_are_rejected(bad: str) -> None:
    with pytest.raises(InvalidToken):
        TokenSigner(SECRET, 60).verify(bad, now=0)


def test_tampered_expired_and_foreign_tokens_are_rejected() -> None:
    s = TokenSigner(SECRET, ttl_s=60)
    token, _ = s.issue("visitor-1", now=1000)
    body, sig = token.split(".")
    forged = _b64(_unb64(body).replace(b"visitor-1", b"visitor-2"))
    with pytest.raises(InvalidToken, match="signature"):
        s.verify(f"{forged}.{sig}", now=1000)
    with pytest.raises(InvalidToken, match="expired"):
        s.verify(token, now=2000)
    with pytest.raises(InvalidToken, match="signature"):
        TokenSigner("another-secret-16+", 60).verify(token, now=1000)


def test_distinct_id_and_secret_are_validated() -> None:
    with pytest.raises(ValueError, match="distinct_id"):
        TokenSigner(SECRET, 60).issue("has spaces")
    with pytest.raises(ValueError, match="secret"):
        TokenSigner("short", 60)


def test_rate_limiter_bursts_then_refills() -> None:
    rl = RateLimiter(burst=3, per_s=1.0)
    assert [rl.allow("k", now=0)[0] for _ in range(4)] == [True, True, True, False]
    allowed, wait = rl.allow("k", now=0)
    assert not allowed
    assert wait == pytest.approx(1.0)
    assert rl.allow("k", now=1.01)[0]
    assert rl.allow("other", now=0)[0]  # buckets are per key


def test_rate_limiter_bounds_its_memory() -> None:
    rl = RateLimiter(burst=1, per_s=1.0, max_keys=10)
    for i in range(100):
        rl.allow(f"k{i}", now=0)
    assert len(rl._buckets) == 10
