"""Bound the cost of native voice retries within one call.

A reservation is permission to attempt a comparison, never identity evidence.
The controller still owns clean-audio, handoff and private-scope checks.
No audio, names, profiles or native results are retained here.
"""
import math
import re
import time


MAX_VOICES = 8
MAX_ATTEMPTS = 3
COOLDOWN_SECONDS = 12.0
MIN_USEFUL_MS = 3000
_SPEAKER = re.compile(r"speaker_[A-Za-z0-9][A-Za-z0-9_-]{0,91}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")


class NativeRechecks:
    """Synchronous call-local rate limiter; create a fresh instance per call."""

    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self.clear()

    def clear(self):
        self._voices = {}
        # Also refuse a replay presented under another temporary speaker ID.
        # At most eight voices times three accepted digests are retained.
        self._digests = set()

    def reserve(self, sid, digest, *, useful_ms, eligible):
        """Consume one comparison slot, returning only a scheduling decision."""
        if (eligible is not True or type(sid) is not str or not _SPEAKER.fullmatch(sid)
                or type(digest) is not str or not _DIGEST.fullmatch(digest)
                or type(useful_ms) not in (int, float) or not math.isfinite(useful_ms)
                or useful_ms < MIN_USEFUL_MS or digest in self._digests):
            return False
        budget = self._voices.get(sid)
        if budget is None and len(self._voices) >= MAX_VOICES:
            return False
        if budget is not None and len(budget["digests"]) >= MAX_ATTEMPTS:
            return False
        try:
            now = self._clock()
        except Exception:
            return False
        if type(now) not in (int, float) or not math.isfinite(now):
            return False
        if budget is not None and now - budget["at"] < COOLDOWN_SECONDS:
            return False
        if budget is None:
            budget = self._voices[sid] = {"at": now, "digests": []}
        budget["at"] = now
        budget["digests"].append(digest)
        self._digests.add(digest)
        return True
