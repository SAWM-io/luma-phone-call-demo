"""Retained conversational labels never create private-memory authorization."""
import json
import unittest

from speaker_focus import SpeakerFocus


class Focus(unittest.TestCase):
    def setUp(self):self.focus=SpeakerFocus()
    def owner(self):return self.focus.confirm('owner','Luqman',verified=True,exact=True)
    def guest(self):return self.focus.confirm('speaker_chatgpt','ChatGPT',verified=True,exact=True)
    def assert_no_authority(self,state):
        self.assertIs(state['private_authorized'],False)
        self.assertIs(state['identity_authorization'],False)
        self.assertIs(state['calibrated_probability'],False)

    def test_exact_clean_confirmation_keeps_owner_label_without_granting_rights(self):
        state=self.owner()
        self.assertEqual((state['speaker_id'],state['label'],state['kind']),('owner','Luqman','owner'))
        self.assertTrue(state['confirmed_for_call']);self.assertTrue(state['association_allowed'])
        self.assertFalse(state['confirmation_pending']);self.assert_no_authority(state)

    def test_short_missing_english_weak_and_ambiguous_clean_observations_keep_focus(self):
        self.owner()
        for observation in ({},{'focus_score':.65},{'candidate_sid':'speaker_other','candidate_score':.75,'focus_score':.72},
                {'candidate_sid':'speaker_other','candidate_score':.82,'focus_score':.76}):
            for _ in range(20):
                state=self.focus.observe(**observation)
                self.assertEqual((state['speaker_id'],state['label']),('owner','Luqman'))
                self.assertTrue(state['confirmation_pending']);self.assertTrue(state['association_allowed'])
                self.assert_no_authority(state)

    def test_named_guest_weak_focus_is_stable_without_becoming_owner(self):
        self.guest();state=self.focus.observe(focus_score=.61)
        self.assertEqual((state['speaker_id'],state['label'],state['kind']),('speaker_chatgpt','ChatGPT','guest'))
        self.assertTrue(state['confirmed_for_call']);self.assertTrue(state['association_allowed'])
        self.assert_no_authority(state)

    def test_raw_uncertain_or_unavailable_keeps_name_but_pauses_all_association(self):
        for status in ('uncertain','unavailable','error',None):
            with self.subTest(status=status):
                self.focus.clear();self.owner()
                paused=self.focus.observe(raw_status=status,candidate_sid='speaker_other',candidate_score=.99,focus_score=.01)
                self.assertEqual((paused['speaker_id'],paused['label']),('owner','Luqman'))
                self.assertTrue(paused['confirmed_for_call']);self.assertTrue(paused['confirmation_pending'])
                self.assertFalse(paused['association_allowed']);self.assert_no_authority(paused)
                self.assertFalse(self.focus.observe()['association_allowed'])
                resumed=self.owner();self.assertTrue(resumed['association_allowed'])
                self.assertFalse(resumed['confirmation_pending'])

    def test_handoff_contradiction_and_overlap_clear_current_header_focus(self):
        for observation,reason in (({'handoff':True},'handoff'),
                ({'contradiction':True},'contradictory_identity'),({'raw_status':'overlap'},'raw_overlap')):
            with self.subTest(reason=reason):
                self.focus.clear();self.owner();state=self.focus.observe(**observation)
                self.assertEqual(state['reason'],reason)
                self.assertIsNone(state['speaker_id']);self.assertIsNone(state['label'])
                self.assertFalse(state['association_allowed']);self.assertFalse(state['confirmed_for_call'])
                self.assertTrue(state['confirmation_pending']);self.assert_no_authority(state)
                self.assertIsNone(self.focus.observe(candidate_sid='owner',candidate_score=.99)['speaker_id'])

    def test_strong_challenger_is_a_barrier_not_automatic_identity_switch(self):
        self.owner();state=self.focus.observe(candidate_sid='speaker_other',candidate_score=.91,focus_score=.80)
        self.assertEqual(state['reason'],'strong_challenger');self.assertIsNone(state['speaker_id'])
        self.assertFalse(state['association_allowed']);self.assert_no_authority(state)
        confirmed=self.guest();self.assertEqual(confirmed['speaker_id'],'speaker_chatgpt')

    def test_challenger_needs_both_absolute_score_and_separation_margin(self):
        for challenger,current in ((.79,.65),(.88,.80),(.95,None)):
            with self.subTest(challenger=challenger,current=current):
                self.focus.clear();self.owner()
                state=self.focus.observe(candidate_sid='speaker_other',candidate_score=challenger,focus_score=current)
                self.assertEqual(state['speaker_id'],'owner');self.assertTrue(state['association_allowed'])
        self.focus.clear();self.owner()
        self.assertEqual(self.focus.observe(candidate_sid='speaker_other',candidate_score=.80,focus_score=.69)['reason'],
                         'strong_challenger')

    def test_strong_anti_focus_blocks_even_without_known_challenger(self):
        for confirm in (self.owner,self.guest):
            self.focus.clear();confirm()
            state=self.focus.observe(focus_score=.20)
            self.assertEqual(state['reason'],'strong_different');self.assertIsNone(state['speaker_id'])
            self.assert_no_authority(state)

    def test_unverified_prefix_raw_failure_or_declared_name_cannot_establish_focus(self):
        for opts in ({},{'verified':True},{'exact':True},{'verified':True,'exact':True,'raw_status':'uncertain'},
                     {'verified':True,'exact':False,'raw_status':'clean'}):
            self.assertIsNone(self.focus.confirm('owner','Luqman',**opts)['speaker_id'])
        for sid,name in (('unknown','Alice'),('speaker_candidate_owner','Luqman'),('speaker_guest',None),('speaker_guest','')):
            self.assertIsNone(self.focus.confirm(sid,name,verified=True,exact=True)['speaker_id'])
        candidate=self.focus.observe(candidate_sid='owner',candidate_score=1,focus_score=1)
        self.assertIsNone(candidate['speaker_id']);self.assert_no_authority(candidate)

    def test_confirmation_entry_point_cannot_bypass_a_raw_failure_barrier(self):
        self.owner()
        paused=self.focus.confirm('owner','Luqman',verified=True,exact=True,raw_status='uncertain')
        self.assertEqual(paused['speaker_id'],'owner');self.assertFalse(paused['association_allowed'])
        blocked=self.focus.confirm('owner','Luqman',verified=True,exact=True,raw_status='overlap')
        self.assertIsNone(blocked['speaker_id']);self.assertFalse(blocked['association_allowed'])
        self.assert_no_authority(blocked)

    def test_bad_scores_are_not_change_evidence_or_authority(self):
        self.owner()
        for score in (float('nan'),float('inf'),True,'0.99',2,-2):
            state=self.focus.observe(candidate_sid='speaker_other',candidate_score=score,focus_score=score)
            self.assertEqual(state['speaker_id'],'owner');self.assert_no_authority(state)

    def test_only_bounded_guest_names_are_kept_and_reset_discards_all_focus(self):
        for number in range(30):
            state=self.focus.confirm('speaker_'+str(number),'Guest '+str(number),verified=True,exact=True)
            self.assertLessEqual(state['guest_count'],8)
        self.assertEqual(state['guest_count'],8)
        self.focus.clear();state=self.focus.snapshot()
        self.assertEqual(state['guest_count'],0);self.assertIsNone(state['speaker_id'])
        self.assertFalse(state['confirmed_for_call']);self.assertFalse(state['association_allowed'])
        self.assertEqual(state['reason'],'new_call');self.assert_no_authority(state)

    def test_public_snapshot_is_detached_and_has_no_audio_memory_or_profile(self):
        self.owner();state=self.focus.snapshot();state['label']='CHANGED'
        current=self.focus.snapshot();self.assertEqual(current['label'],'Luqman')
        self.assertFalse({'audio','pcm','vector','references','profile','memories','history'}&set(current))
        self.assertTrue(json.dumps(current));self.assert_no_authority(current)


if __name__=='__main__':unittest.main()
