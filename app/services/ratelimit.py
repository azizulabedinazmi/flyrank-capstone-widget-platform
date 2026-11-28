"""Token-bucket rate limiter, in memory.

A bucket holds up to `burst` tokens and refills at `rate` tokens/second. Each request takes one token; an empty
bucket means 429 with Retry-After. A flood drains its own bucket only, so other visitors (other buckets) and a
human-paced retry a second later still get through.

Single-process by design (see DESIGN.md non-goals). Redis would be the upgrade for several API replicas.
"""

import math
import threading
import time
from dataclasses import dataclass

MAX_KEYS = 100_000


@dataclass
class _Bucket:
    tokens: float
    updated: float


class TokenBucketLimiter:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, burst: int, rate: float) -> tuple[bool, int]:
        """Take one token. Returns (allowed, retry_after_seconds)."""
        now = self._clock()
        with self._lock:
            b = self._buckets.get(key)
            if b is None:
                if len(self._buckets) >= MAX_KEYS:
                    self._prune(now, burst, rate)
                b = self._buckets[key] = _Bucket(tokens=float(burst), updated=now)
            else:
                b.tokens = min(float(burst), b.tokens + (now - b.updated) * rate)
                b.updated = now
            if b.tokens >= 1.0:
                b.tokens -= 1.0
                return True, 0
            return False, max(1, math.ceil((1.0 - b.tokens) / rate))

    def _prune(self, now: float, burst: int, rate: float) -> None:
        # Drop buckets that have fully refilled: forgetting them changes nothing. Bounds memory under a key flood.
        full_after = burst / rate if rate > 0 else 0
        stale = [k for k, b in self._buckets.items() if now - b.updated >= full_after]
        for k in stale:
            del self._buckets[k]
        if len(self._buckets) >= MAX_KEYS:  # still full: drop the oldest half
            for k, _ in sorted(self._buckets.items(), key=lambda kv: kv[1].updated)[: MAX_KEYS // 2]:
                del self._buckets[k]

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


limiter = TokenBucketLimiter()
