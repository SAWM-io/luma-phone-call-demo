"""A retry budget cannot identify somebody or authorize private memory."""
import hashlib
import math
import unittest

from speaker_recheck import NativeRechecks


def digest(value):
    return hashlib.sha256(str(value).encode()).hexdigest()


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class NativeRechecksTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.budget = NativeRechecks(clock=self.clock)

    def reserve(self, value, sid="speaker_live_call_1", **kwargs):
        return self.budget.reserve(sid, digest(value), useful_ms=kwargs.get("useful_ms", 3000),
                                   eligible=kwargs.get("eligible", True))

    def test_only_three_distinct_attempts_per_stable_voice(self):
        for index in range(3):
            self.clock.now = index * 12
            self.assertIs(self.reserve(index), True)
        self.clock.now = 100000
        self.assertIs(self.reserve(4), False)

    def test_cooldown_does_not_consume_a_rejected_digest(self):
        self.assertTrue(self.reserve(1))
        self.clock.now = 11.999
        self.assertFalse(self.reserve(2))
        self.clock.now = 12
        self.assertTrue(self.reserve(2))

    def test_replay_never_consumes_another_slot_even_after_cooldown(self):
        self.assertTrue(self.reserve(1))
        self.clock.now = 100
        self.assertFalse(self.reserve(1))
        self.assertFalse(self.reserve(1, sid="speaker_live_call_2"))
        self.assertTrue(self.reserve(2))
        self.clock.now = 112
        self.assertTrue(self.reserve(3))

    def test_eight_voices_are_bounded_without_eviction(self):
        for index in range(8):
            self.assertTrue(self.reserve(index, sid=f"speaker_live_call_{index}"))
        self.assertFalse(self.reserve(9, sid="speaker_live_call_9"))
        self.clock.now = 12
        self.assertTrue(self.reserve(10, sid="speaker_live_call_0"))
        self.assertFalse(self.reserve(9, sid="speaker_live_call_9"))

    def test_invalid_audio_eligibility_and_numbers_never_reserve(self):
        for eligible in (False, None, 1, "yes", {}, []):
            self.assertFalse(self.reserve(1, eligible=eligible))
        for duration in (0, 2999.999, True, None, "3000", math.nan, math.inf, -math.inf):
            self.assertFalse(self.reserve(1, useful_ms=duration))
        self.assertTrue(self.reserve(1, useful_ms=3000.0))

    def test_only_real_temporary_voice_ids_and_sha256_digests(self):
        for sid in (None, "owner", "guest", "unknown", "speaker_", "speaker_../owner",
                    "speaker_a\n", "speaker_" + "a" * 100):
            self.assertFalse(self.reserve(1, sid=sid))
        for value in (None, "", "a" * 63, "a" * 65, "g" * 64, "A" * 64, "a" * 64 + "\n"):
            self.assertFalse(self.budget.reserve("speaker_stable", value, useful_ms=3000, eligible=True))
        self.assertTrue(self.reserve(1, sid="speaker_0123456789"))

    def test_backwards_or_unusable_clock_fails_closed(self):
        self.assertTrue(self.reserve(1))
        for value in (-100, math.nan, math.inf, None, True):
            self.clock.now = value
            self.assertFalse(self.reserve(2))
        self.clock.now = 12
        self.assertTrue(self.reserve(2))
        broken = NativeRechecks(clock=lambda: 1 / 0)
        self.assertFalse(broken.reserve("speaker_a", digest(3), useful_ms=3000, eligible=True))

    def test_clear_discards_all_call_local_budgets_and_replay_markers(self):
        self.assertTrue(self.reserve(1))
        self.budget.clear()
        self.assertTrue(self.reserve(1))

    def test_reservation_returns_no_identity_or_authentication_result(self):
        decision = self.reserve(1)
        self.assertIs(type(decision), bool)
        self.assertFalse(hasattr(self.budget, "identify"))
        self.assertFalse(hasattr(self.budget, "profile"))
        self.assertFalse(hasattr(self.budget, "verified"))


if __name__ == "__main__":
    unittest.main()
