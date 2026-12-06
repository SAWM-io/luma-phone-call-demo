"""Playback-aware naming does not grant identity or alter conversation state."""
import unittest

from speaker_naming import QUESTIONS, SpeakerNaming


class Clock:
    def __init__(self):self.now=100.0
    def __call__(self):return self.now
    def advance(self,seconds):self.now+=seconds


class Naming(unittest.TestCase):
    def setUp(self):self.clock=Clock();self.naming=SpeakerNaming(clock=self.clock)
    def reserve(self,sid='speaker_alice',tid='turn1',**opts):
        return self.naming.reserve(sid,tid,ready=opts.pop('ready',True),**opts)

    def test_only_complete_actually_played_question_marks_asked(self):
        question=self.reserve(language='en');self.assertEqual(question,QUESTIONS['en'])
        self.assertFalse(self.naming.delivered('turn1','What should I call'))
        self.assertFalse(self.naming.delivered('unknown',question))
        self.assertFalse(self.naming.delivered('turn1','We can continue the budget discussion.'))
        self.assertTrue(self.naming.delivered('turn1','All right. '+question))
        self.assertFalse(self.naming.delivered('turn1',question))
        self.clock.advance(1000)
        self.assertIsNone(self.reserve(tid='turn2'))

    def test_unheard_retry_uses_fixed_deadline_and_only_two_attempts(self):
        self.assertEqual(self.reserve(),QUESTIONS['fr'])
        for delay in (1,5,5):
            self.clock.advance(delay)
            self.assertIsNone(self.reserve())
            self.assertIsNone(self.reserve(tid='next_too_soon'))
        self.clock.advance(1)
        self.assertIsNone(self.reserve(), 'Replayed first turn cannot become the retry.')
        self.assertEqual(self.reserve(tid='turn2',language='en'),QUESTIONS['en'])
        self.clock.advance(1000)
        self.assertIsNone(self.reserve(tid='turn3'))
        self.assertFalse(self.naming.delivered('turn1',QUESTIONS['fr']))
        self.assertTrue(self.naming.delivered('turn2',QUESTIONS['en']))

    def test_cancel_releases_pending_without_resetting_attempts_or_deadline(self):
        self.reserve();self.clock.advance(3)
        self.assertTrue(self.naming.cancel('turn1'));self.assertFalse(self.naming.cancel('turn1'))
        self.assertFalse(self.naming.delivered('turn1',QUESTIONS['fr']))
        self.assertIsNone(self.reserve(tid='turn2'))
        self.clock.advance(9)
        self.assertEqual(self.reserve(tid='turn2'),QUESTIONS['fr'])
        self.naming.cancel('turn2');self.clock.advance(1000)
        self.assertIsNone(self.reserve(tid='turn3'))

    def test_failed_or_unplayed_reply_is_not_mistaken_for_a_heard_question(self):
        self.reserve();self.assertFalse(self.naming.delivered('turn1',''))
        self.assertFalse(self.naming.delivered('turn1',QUESTIONS['fr'][:-1]))
        self.clock.advance(12)
        self.assertIsNotNone(self.reserve(tid='retry'))
        self.assertTrue(self.naming.delivered('retry',QUESTIONS['fr']))

    def test_each_voice_has_its_own_question_and_receipt(self):
        first=self.reserve();second=self.reserve('speaker_bob','turn2',language='en')
        self.assertFalse(self.naming.delivered('turn2',first))
        self.assertTrue(self.naming.delivered('turn1',first))
        self.clock.advance(12)
        self.assertIsNone(self.reserve('speaker_alice','turn3'))
        self.assertEqual(self.reserve('speaker_bob','turn3',language='en'),second)
        self.assertFalse(self.naming.delivered('turn2',second))
        self.assertTrue(self.naming.delivered('turn3',second))

    def test_one_turn_cannot_reserve_the_same_question_for_two_voices(self):
        self.reserve()
        self.assertIsNone(self.reserve('speaker_bob','turn1'))
        self.assertIsNotNone(self.reserve('speaker_bob','turn2'))

    def test_declared_name_or_preexisting_name_stops_further_questions(self):
        self.assertIsNone(self.reserve(name='Alice'))
        self.clock.advance(1000)
        self.assertIsNone(self.reserve(tid='turn2'))
        self.reserve('speaker_bob','turn3')
        self.assertTrue(self.naming.declared('speaker_bob'))
        self.assertFalse(self.naming.delivered('turn3',QUESTIONS['fr']))
        self.assertIsNone(self.reserve('speaker_bob','turn4'))

    def test_owner_unknown_candidate_unready_and_suppressed_do_not_reserve(self):
        for sid in (None,'owner','unknown','uncertain','pending','candidate_owner','speaker_',
                    'speaker_unknown','speaker_pending','speaker_candidate_owner','speaker_owner'):
            with self.subTest(sid=sid):self.assertIsNone(self.reserve(sid))
        self.assertIsNone(self.reserve(ready=False))
        self.assertIsNone(self.reserve(ready=1))
        self.assertIsNone(self.reserve(suppressed=True))
        self.assertIsNotNone(self.reserve())

    def test_storage_and_attempt_history_are_bounded_without_evicting_asked_voices(self):
        for number in range(8):
            question=self.reserve('speaker_'+str(number),'turn_'+str(number))
            self.assertIsNotNone(question)
            self.assertTrue(self.naming.delivered('turn_'+str(number),question))
        for number in range(8,40):self.assertIsNone(self.reserve('speaker_'+str(number),'turn_'+str(number)))
        self.clock.advance(1000)
        self.assertIsNone(self.reserve('speaker_0','return_first'))
        self.assertEqual(len(self.naming._voices),8)
        self.assertLessEqual(len(self.naming._turns),16)

    def test_clear_starts_a_new_call_without_inheriting_names_or_receipts(self):
        first=self.reserve();self.naming.delivered('turn1',first)
        self.naming.clear()
        self.assertFalse(self.naming.delivered('turn1',first))
        self.assertIsNotNone(self.reserve())

    def test_invalid_inputs_and_bad_clock_do_not_consume_a_reservation(self):
        for turn in ('','x'*161,'nul\x00turn',None):self.assertIsNone(self.reserve(tid=turn))
        self.clock.now=float('nan');self.assertIsNone(self.reserve())
        self.clock.now=100.;self.assertIsNotNone(self.reserve())
        with self.assertRaises(ValueError):SpeakerNaming(max_voices=9)
        with self.assertRaises(ValueError):SpeakerNaming(max_voices=True)
        with self.assertRaises(ValueError):SpeakerNaming(clock=None)


if __name__=='__main__':unittest.main()
