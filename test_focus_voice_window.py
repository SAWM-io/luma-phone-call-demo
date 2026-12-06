"""Coherent pending audio is a candidate, never identity or native proof."""
import math
import struct
import unittest

from focus_voice_window import FocusVoiceWindow


def pcm(marker,ms=1000):return struct.pack('<h',marker)*(16*ms)
def angle(degrees):return (math.cos(math.radians(degrees)),math.sin(math.radians(degrees)))


class Clock:
    def __init__(self):self.now=100.
    def __call__(self):return self.now
    def advance(self,seconds):self.now+=seconds


class VoiceWindow(unittest.TestCase):
    def setUp(self):self.clock=Clock();self.window=FocusVoiceWindow(clock=self.clock)
    def add(self,marker,vector=(1.,0.),ms=1000,useful_ms=None,**opts):
        return self.window.add(pcm(marker,ms),vector,useful_ms=ms if useful_ms is None else useful_ms,
                               pending=opts.pop('pending',True),**opts)

    def test_three_clean_pending_takes_emit_exact_bounded_bytes_then_reset(self):
        self.assertIsNone(self.add(1));self.assertIsNone(self.add(2))
        self.assertEqual(self.add(3),pcm(1)+pcm(2)+pcm(3))
        state=self.window.snapshot();self.assertEqual((state['clips'],state['pcm_bytes'],state['useful_ms']),(0,0,0))
        self.assertTrue(state['candidate_only']);self.assertFalse(state['private_authorized'])

    def test_no_absolute_owner_threshold_is_needed_for_coherent_english_candidate(self):
        # These can all be weak against an external owner reference. Only
        # mutual first/recent coherence is tested here; no owner ref is stored.
        first=angle(55);same=angle(60)
        self.assertLess(first[0],.70)
        self.assertIsNone(self.add(1,first));self.assertIsNone(self.add(2,same))
        self.assertIsNotNone(self.add(3,angle(58)))

    def test_first_canonical_comparison_prevents_a_weak_similarity_chain(self):
        self.add(1,angle(0));self.add(2,angle(30))
        self.assertIsNone(self.add(3,angle(60)))
        self.assertEqual(self.window.snapshot()['clips'],0)
        self.assertIsNone(self.add(3,angle(60)),'An incompatible replay cannot seed a new window.')
        self.assertEqual(self.window.snapshot()['clips'],0)
        self.add(4,angle(60));self.assertEqual(self.window.snapshot()['clips'],1)

    def test_recent_comparison_prevents_jumping_between_two_canonical_variants(self):
        self.add(1,angle(0));self.add(2,angle(45))
        self.assertIsNone(self.add(3,angle(-45)))
        self.assertEqual(self.window.snapshot()['clips'],0)

    def test_unique_digest_cannot_add_duration_or_be_replayed_after_emission(self):
        self.add(1)
        for _ in range(10):self.assertIsNone(self.add(1))
        self.assertEqual((self.window.snapshot()['clips'],self.window.snapshot()['useful_ms']),(1,1000))
        self.add(2);self.assertIsNotNone(self.add(3))
        self.assertIsNone(self.add(1));self.assertIsNone(self.add(2));self.assertIsNone(self.add(3))
        self.assertEqual(self.window.snapshot()['clips'],0)

    def test_ttl_is_fixed_at_first_take_and_expired_current_take_is_discarded(self):
        self.add(1);self.clock.advance(19);self.add(2);self.clock.advance(1)
        self.assertIsNone(self.add(3));self.assertEqual(self.window.snapshot()['clips'],0)
        self.assertIsNone(self.add(3));self.assertEqual(self.window.snapshot()['clips'],0)
        self.add(4);self.assertEqual(self.window.snapshot()['clips'],1)

    def test_replay_does_not_extend_ttl(self):
        self.add(1);self.clock.advance(19);self.add(1);self.clock.advance(1)
        self.assertIsNone(self.add(2));self.assertEqual(self.window.snapshot()['clips'],0)

    def test_expired_replay_or_snapshot_releases_pcm_without_seeding_a_window(self):
        self.add(1);self.clock.advance(20);self.add(1)
        self.assertEqual(self.window.snapshot()['pcm_bytes'],0)
        self.add(2);self.clock.advance(20)
        self.assertEqual(self.window.snapshot()['pcm_bytes'],0)

    def test_every_barrier_discards_existing_and_current_candidate(self):
        for opts in ({'pending':False},{'raw_status':'overlap'},{'raw_status':'uncertain'},
                     {'raw_status':'unavailable'},{'handoff':True},{'contradiction':True}):
            with self.subTest(opts=opts):
                self.window.clear();self.add(1);self.add(2,**opts)
                self.assertEqual(self.window.snapshot()['clips'],0)
                self.add(2);self.assertEqual(self.window.snapshot()['clips'],0)
                self.add(3);self.assertEqual(self.window.snapshot()['clips'],1)

    def test_invalid_vector_resets_without_seeding_current_take(self):
        for vector in (None,(),(float('nan'),0.),(2.,0.),(0.,0.),(1.,)*600):
            with self.subTest(vector=vector):
                self.window.clear();self.add(1);self.assertIsNone(self.add(2,vector))
                self.assertEqual(self.window.snapshot()['clips'],0)
                self.assertIsNone(self.add(2));self.assertEqual(self.window.snapshot()['clips'],0)

    def test_minimum_is_useful_speech_not_padded_duration(self):
        self.add(1)
        self.assertIsNone(self.add(2,ms=2000,useful_ms=600))
        self.assertEqual(self.window.snapshot()['clips'],0)
        for marker in range(3,7):self.assertIsNone(self.add(marker,ms=700))
        self.assertIsNotNone(self.add(7,ms=700))

    def test_useful_duration_and_byte_thresholds_are_both_required(self):
        self.add(1,ms=1000,useful_ms=700);self.add(2,ms=1000,useful_ms=700)
        self.assertIsNone(self.add(3,ms=1000,useful_ms=700))
        self.assertIsNone(self.add(4,ms=1000,useful_ms=700))
        sample=self.add(5,ms=1000,useful_ms=700)
        self.assertEqual(len(sample),160000)

    def test_twelve_second_byte_bound_rejects_without_truncating_or_restarting(self):
        self.assertIsNone(self.add(1,ms=11000,useful_ms=700))
        self.assertIsNone(self.add(2,ms=2000,useful_ms=700))
        self.assertEqual(self.window.snapshot()['pcm_bytes'],0)
        self.assertIsNone(self.add(3,ms=12001,useful_ms=1000))
        self.assertEqual(self.window.snapshot()['clips'],0)

    def test_odd_silent_or_fabricated_useful_audio_resets(self):
        for audio,useful in ((b'abc',700),(bytes(32000),1000),(pcm(2),1001),(pcm(2),True)):
            self.window.clear();self.add(1)
            self.assertIsNone(self.window.add(audio,(1.,0.),useful_ms=useful,pending=True))
            self.assertEqual(self.window.snapshot()['clips'],0)

    def test_replay_history_is_bounded_and_clear_erases_audio_vectors_and_digests(self):
        for marker in range(1,90):self.add(marker)
        self.assertLessEqual(self.window.snapshot()['seen_count'],64)
        self.assertLessEqual(self.window.snapshot()['clips'],6)
        self.window.clear()
        self.assertEqual(self.window.snapshot()['seen_count'],0)
        self.assertEqual(self.window.snapshot()['pcm_bytes'],0)
        self.assertIsNone(self.add(1));self.assertEqual(self.window.snapshot()['clips'],1)

    def test_discard_keeps_replay_history_and_bad_clock_closes_the_window(self):
        self.add(1);self.window.discard();self.add(1)
        self.assertEqual(self.window.snapshot()['clips'],0)
        self.add(2);self.clock.now=float('nan');self.add(3)
        self.assertEqual(self.window.snapshot()['clips'],0)
        self.clock.now=0;self.add(4);self.clock.now=-1;self.add(5)
        self.assertEqual(self.window.snapshot()['clips'],0)


if __name__=='__main__':unittest.main()
