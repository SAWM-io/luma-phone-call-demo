"""Adaptive cost hints never bypass mixture checks or private identity proof."""
import unittest

from conversation_monitor import ConversationMonitor,handoff_cue


class Monitor(unittest.TestCase):
    def setUp(self):self.monitor=ConversationMonitor()

    def clean(self,sid='speaker_a',obs='one',**overrides):
        values={'overlap_status':'clean','candidate_sid':sid,'voice_decision':'same',
                'confident':True,'voiced_ms':1000,'observation_id':obs}
        values.update(overrides)
        return self.monitor.observe('call_a',**values)

    def single(self):
        self.clean(obs='one');return self.clean(obs='two')

    def assert_private_closed(self,plan):
        self.assertFalse(plan['private_authorized'])
        self.assertTrue(plan['detect_raw']);self.assertTrue(plan['raw_mixture_guard'])
        self.assertTrue(plan['final_compare_all']);self.assertTrue(plan['sentinel_provisional'])

    def test_initial_discovery_keeps_raw_detection_and_all_competitors(self):
        plan=self.monitor.plan('call_a')
        self.assertEqual(plan['mode'],'discovering')
        self.assertTrue(plan['compare_all']);self.assertFalse(plan['compare_active_only'])
        self.assertFalse(plan['separate']);self.assertEqual(plan['participant_count'],0)
        self.assert_private_closed(plan)

    def test_two_independent_clean_observations_enable_only_provisional_sentinel(self):
        first=self.clean(obs='one');self.assertNotEqual(first['mode'],'single')
        duplicate=self.clean(obs='one');self.assertEqual(duplicate['stable_observations'],1)
        plan=self.clean(obs='two')
        self.assertEqual(plan['mode'],'single');self.assertEqual(plan['participant_count'],1)
        self.assertTrue(plan['compare_active_only']);self.assertFalse(plan['compare_all'])
        self.assertFalse(plan['separate']);self.assert_private_closed(plan)

    def test_missing_observation_id_cannot_fake_independent_evidence(self):
        for _ in range(5):plan=self.clean(obs=None)
        self.assertNotEqual(plan['mode'],'single');self.assertEqual(plan['stable_observations'],1)

    def test_native_verified_clean_full_take_shortcuts_monitor_but_not_private_gate(self):
        plan=self.clean(obs='native',native_verified=True)
        self.assertEqual(plan['mode'],'single');self.assertEqual(plan['stable_observations'],1)
        self.assert_private_closed(plan)
        self.monitor.reset()
        short=self.clean(obs='short',native_verified=True,voiced_ms=300)
        self.assertNotEqual(short['mode'],'single');self.assert_private_closed(short)

    def test_raw_clean_stage_does_not_destroy_an_existing_single_sentinel(self):
        self.single()
        plan=self.monitor.observe_raw('call_a','clean')
        self.assertEqual(plan['mode'],'single');self.assertTrue(plan['compare_active_only'])
        self.assert_private_closed(plan)

    def test_positive_overlap_escalates_before_any_embedding_and_retains_guard(self):
        self.single()
        plan=self.monitor.observe('call_a',overlap_status='overlap',candidate_sid='owner',
            voice_decision='same',confident=True,voiced_ms=3000,native_verified=True)
        self.assertEqual(plan['mode'],'multiple');self.assertTrue(plan['separate'])
        self.assertTrue(plan['compare_all']);self.assertFalse(plan['compare_active_only'])
        self.assertEqual(plan['participant_count'],2);self.assert_private_closed(plan)

    def test_unknown_ambiguous_or_unavailable_prefix_suspends_single_certainty(self):
        for status,decision,duration in [('uncertain','same',1000),('unavailable','same',1000),
                                         ('clean','ambiguous',1000),('clean','unknown',200),('clean','same',600)]:
            self.monitor.reset();self.single()
            plan=self.clean(obs='unknown',overlap_status=status,voice_decision=decision,voiced_ms=duration)
            self.assertEqual(plan['mode'],'switching');self.assertTrue(plan['compare_all'])
            self.assertFalse(plan['compare_active_only']);self.assertFalse(plan['separate'])
            self.assert_private_closed(plan)

    def test_new_voice_requires_fresh_clean_stability_and_counts_participants(self):
        self.single()
        first=self.clean('speaker_b','b1',voice_decision='different')
        self.assertEqual(first['mode'],'switching');self.assertFalse(first['separate'])
        second=self.clean('speaker_b','b2')
        self.assertEqual(second['mode'],'single');self.assertEqual(second['active_sid'],'speaker_b')
        self.assertEqual(second['participant_count'],2);self.assert_private_closed(second)

    def test_announced_handoff_invalidates_same_voice_without_needless_separation(self):
        self.single()
        handoff=self.clean(obs='handoff',heard='Je te passe Julie.',native_verified=True)
        self.assertEqual(handoff['mode'],'switching');self.assertEqual(handoff['reason'],'announced_handoff')
        self.assertTrue(handoff['compare_all']);self.assertFalse(handoff['separate'])
        self.assert_private_closed(handoff)

    def test_reported_or_noncurrent_handoff_does_not_switch_a_stable_call(self):
        self.single()
        plan=self.clean(obs='reported',heard='He said: I will hand you over to someone else.')
        self.assertEqual(plan['mode'],'single')
        plan=self.clean(obs='not_current',heard='Je te passe Julie.',heard_is_current=False)
        self.assertEqual(plan['mode'],'single')

    def test_multiple_can_settle_to_one_current_voice_without_forgetting_other_presence(self):
        self.monitor.observe_raw('call_a','overlap')
        self.clean(obs='after1');plan=self.clean(obs='after2')
        self.assertEqual(plan['mode'],'single');self.assertFalse(plan['separate'])
        self.assertEqual(plan['participant_count'],2);self.assert_private_closed(plan)

    def test_call_reset_and_active_change_cannot_carry_single_certainty(self):
        self.single()
        switched=self.monitor.plan('call_a','speaker_b')
        self.assertEqual(switched['mode'],'switching');self.assertTrue(switched['compare_all'])
        new=self.monitor.plan('call_b')
        self.assertEqual(new['mode'],'discovering');self.assertEqual(new['participant_count'],0)
        self.assertIsNone(new['active_sid']);self.assert_private_closed(new)
        self.monitor.reset();self.assertEqual(self.monitor.snapshot()['mode'],'discovering')

    def test_invalid_inputs_and_reused_observation_identity_fail_closed(self):
        self.clean(obs='same-id')
        conflict=self.clean('speaker_b','same-id',voice_decision='different',native_verified=True)
        self.assertNotEqual(conflict['mode'],'single');self.assertEqual(conflict['reason'],'observation_conflict')
        for bad in ([],None,42):
            self.single();plan=self.monitor.observe_raw('call_a',bad)
            self.assertFalse(plan['compare_active_only']);self.assert_private_closed(plan)
        plan=self.monitor.observe('call_a',active_sid=[],overlap_status='clean',
            candidate_sid='speaker_a',confident=True,native_verified=True,voiced_ms=1000)
        self.assertNotEqual(plan['mode'],'single');self.assert_private_closed(plan)

    def test_state_is_bounded_and_stores_no_audio_transcript_or_permanent_proof(self):
        for i in range(100):self.clean('speaker_'+str(i),str(i),native_verified=True)
        self.assertLessEqual(len(self.monitor._seen),64)
        self.assertLessEqual(len(self.monitor._participants),8)
        self.assertEqual(self.monitor.snapshot()['participant_count'],8)
        for field in ('pcm','audio','transcript','voice_template','verified_owner'):
            self.assertNotIn(field,self.monitor.__dict__)


class Handoffs(unittest.TestCase):
    def test_current_french_and_english_announcements(self):
        for text in ['Je te passe Julie.','Je vais te présenter quelqu’un.',
                     'Je vous repasse le téléphone.','Je rends la main à Luqman.',
                     "I'll hand you over to my colleague.","I'm going to introduce you to someone else.",
                     'Someone else will speak to you now.','My colleague is going to take over.',
                     'I will let someone else talk now.']:
            with self.subTest(text=text):self.assertTrue(handoff_cue(text))

    def test_negated_quoted_reported_conditional_and_object_transfers_are_not_handoffs(self):
        for text in ['Je ne te passe pas Julie.','Je vais pas te présenter quelqu’un.',
                     'Je te passe pas quelqu’un.','Je te passe le contrat.',
                     'Je vais vous présenter une nouvelle offre.',
                     'Il a dit : je te passe Julie.','Je lui ai dit je te passe Julie.',
                     'Elle a dit « je te passe Julie » hier.',
                     'He said I will hand you over.','I was quoting "I will hand you over".',
                     "'I'll hand you over to my colleague.'",'Can I hand you over?',
                     'If I hand you over, what happens?',"I won't hand you over.",
                     'Someone else spoke yesterday.']:
            with self.subTest(text=text):self.assertFalse(handoff_cue(text))


if __name__=='__main__':unittest.main()
