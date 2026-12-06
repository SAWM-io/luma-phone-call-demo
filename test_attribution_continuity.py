"""Provisional conversation labels never become personal identity evidence."""
import copy
import unittest

from contexte_appel import FilAppel


class AttributionContinuity(unittest.TestCase):
    def setUp(self):
        self.fil=FilAppel();self.heard=[];self.corrections=[]
        self.fil.on_event=self.heard.append;self.fil.on_attribution=self.corrections.append

    def unknown(self,tid='weak',text='Oui, on continue sur le dossier Luxembourg.'):
        self.fil.bind_audio(tid,'synthetic_exact_audio_'+tid)
        self.assertTrue(self.fil.user(tid,'unknown','Voix non attribuée',text))
        return self.fil.context()[-1]

    def test_candidate_groups_shared_quotes_but_actual_identity_remains_unknown(self):
        original=self.unknown()
        self.assertTrue(self.fil.associate_user('weak','owner','Luqman'))
        row=self.fil.context()[0]
        self.assertEqual((row['speaker_id'],row['label'],row['verified']),('unknown','Voix non attribuée',False))
        self.assertEqual((row['candidate_speaker_id'],row['candidate_label'],row['attribution']),
                         ('owner','Luqman','continuity_pending'))
        self.assertEqual(row['attribution_revision'],1)
        self.assertEqual((row['sequence'],row['text'],row['source'],row['delivery']),
                         (original['sequence'],original['text'],'live_call','heard'))
        self.assertEqual(len(self.heard),1);self.assertEqual(self.corrections,[row])
        thread=self.fil.threads()[0]
        self.assertEqual((thread['speaker_id'],thread['label'],thread['scope']),('owner','Luqman','call/shared'))
        self.assertTrue(thread['provisional']);self.assertTrue(thread['has_provisional_attributions'])
        self.assertFalse(thread['identity_authorization'])
        self.assertEqual(thread['quotes'][0]['actual_speaker_id'],'unknown')
        self.assertFalse(thread['quotes'][0]['verified'])

    def test_association_is_idempotent_and_replacement_requires_explicit_clear(self):
        self.unknown();self.assertTrue(self.fil.associate_user('weak','owner','Luqman'))
        self.assertFalse(self.fil.associate_user('weak','owner','Luqman'))
        self.assertFalse(self.fil.associate_user('weak','speaker_other','Alice'))
        self.assertEqual(len(self.corrections),1)
        self.assertTrue(self.fil.clear_association('weak'));self.assertFalse(self.fil.clear_association('weak'))
        row=self.fil.context()[0]
        self.assertEqual(row['attribution_revision'],2);self.assertEqual(row['speaker_id'],'unknown')
        self.assertFalse(row['verified']);self.assertNotIn('candidate_speaker_id',row)
        self.assertNotIn('attribution',row);self.assertEqual(self.fil.threads()[0]['speaker_id'],'unknown')
        self.assertTrue(self.fil.associate_user('weak','speaker_other','Alice'))
        self.assertEqual(self.fil.context()[0]['attribution_revision'],3)
        self.assertEqual(len(self.heard),1)

    def test_exact_native_relabel_promotes_only_target_and_revokes_pending_fields(self):
        self.unknown();self.fil.associate_user('weak','owner','Luqman')
        self.fil.user('guest_now','speaker_alice','Alice','Je prends la parole maintenant.')
        self.assertTrue(self.fil.relabel_user('weak','owner','Luqman',verified=True))
        owner,guest=self.fil.context()
        self.assertEqual((owner['speaker_id'],owner['verified'],owner['attribution_revision']),('owner',True,2))
        self.assertNotIn('candidate_speaker_id',owner);self.assertNotIn('attribution',owner)
        self.assertEqual((guest['speaker_id'],guest['verified']),('speaker_alice',False))
        self.assertEqual(self.corrections[-1],owner)
        self.assertEqual(len(self.heard),2)
        self.assertFalse(self.fil.relabel_user('weak','owner','Luqman',verified=True))
        self.assertEqual(self.fil._turns['weak']['audio_digest'],'synthetic_exact_audio_weak')

    def test_real_guest_match_can_correct_wrong_owner_hypothesis_without_verification(self):
        self.unknown();self.fil.associate_user('weak','owner','Luqman')
        self.assertTrue(self.fil.relabel_guest_user('weak','speaker_alice','Alice'))
        row=self.fil.context()[0]
        self.assertEqual((row['speaker_id'],row['label'],row['verified']),('speaker_alice','Alice',False))
        self.assertEqual(row['recognition'],'local_guest');self.assertEqual(row['attribution_revision'],2)
        self.assertNotIn('candidate_speaker_id',row)
        self.assertFalse(self.fil.threads()[0]['identity_authorization'])

    def test_named_verified_separated_assistant_and_missing_rows_cannot_get_hypothesis(self):
        self.fil.user('named','speaker_alice','Alice','Un prénom déclaré.')
        self.fil.user('verified','owner','Luqman','Une voix connue.',True)
        self.fil.user('separated','unknown','Voix non attribuée','Une piste séparée.',source='separated_audio')
        self.fil.delivered(self.fil.propose('assistant','Une phrase effectivement lue.'))
        for tid in ('named','verified','separated','assistant','missing'):
            with self.subTest(tid=tid):self.assertFalse(self.fil.associate_user(tid,'owner','Luqman'))
        self.assertFalse(self.fil.relabel_user('separated','owner','Luqman',True))
        self.assertFalse(self.fil.relabel_guest_user('separated','speaker_alice','Alice'))
        self.assertEqual(self.corrections,[])

    def test_later_strong_owner_does_not_confirm_prior_weak_words(self):
        self.unknown();self.fil.associate_user('weak','owner','Luqman')
        before=copy.deepcopy(self.fil.context()[0])
        self.fil.user('later_strong','owner','Luqman','Je reprends la parole distinctement.',True)
        self.assertEqual(self.fil.context()[0],before);self.assertEqual(len(self.corrections),1)
        thread=self.fil.threads()[0]
        self.assertTrue(thread['provisional']);self.assertTrue(thread['has_provisional_attributions'])
        self.assertFalse(thread['quotes'][0]['verified']);self.assertTrue(thread['quotes'][1]['verified'])

    def test_retained_thread_can_receive_late_correction_after_recent_context_trim(self):
        self.fil=FilAppel(max_events=1);self.fil.on_attribution=self.corrections.append
        self.unknown();self.fil.user('current','speaker_alice','Alice','Une question plus récente.')
        self.assertTrue(self.fil.associate_user('weak','owner','Luqman'))
        self.assertTrue(self.fil.relabel_user('weak','owner','Luqman',True))
        self.assertEqual(self.fil.context()[0]['turn_id'],'current')
        old=next(thread for thread in self.fil.threads() if thread['speaker_id']=='owner')['quotes'][0]
        self.assertTrue(old['verified']);self.assertEqual(old['attribution_revision'],2)
        self.assertEqual(self.corrections[-1]['turn_id'],'weak')

    def test_name_correction_revises_real_and_candidate_guest_rows_separately(self):
        self.fil.user('guest','speaker_live_alice','Alice','Je propose une étape.')
        self.unknown();self.fil.associate_user('weak','speaker_live_alice','Alice')
        self.corrections.clear()
        self.assertEqual(set(self.fil.name_speaker('speaker_live_alice','Alicia')),{'guest','weak'})
        real,pending=self.fil.context()
        self.assertEqual((real['label'],real['attribution_revision']),('Alicia',1))
        self.assertEqual((pending['candidate_label'],pending['attribution_revision']),('Alicia',2))
        self.assertEqual(pending['speaker_id'],'unknown');self.assertFalse(pending['verified'])
        self.assertEqual(len(self.corrections),2)
        self.assertEqual(self.fil.name_speaker('speaker_live_alice','Alicia'),[])
        self.assertEqual(len(self.corrections),2)

    def test_snapshot_restore_keeps_optional_metadata_without_correction_replay(self):
        self.unknown();self.fil.associate_user('weak','owner','Luqman')
        source=self.fil.context()[0];restored=FilAppel();callbacks=[];restored.on_attribution=callbacks.append
        self.assertTrue(restored.user(source['turn_id'],source['speaker_id'],source['label'],source['text'],
            source['verified'],source['source'],**{key:source[key] for key in
            ('candidate_speaker_id','candidate_label','attribution','attribution_revision')}))
        self.assertEqual(restored.context()[0],source);self.assertEqual(callbacks,[])
        self.assertTrue(restored.clear_association('weak'))
        self.assertEqual(callbacks[0]['attribution_revision'],2)

    def test_invalid_restore_metadata_cannot_change_actual_verified_or_separated_identity(self):
        for source,verified in (('live_call',True),('separated_audio',False)):
            fil=FilAppel();fil.user('source','unknown','Voix non attribuée','Un énoncé.',verified,source,
                candidate_speaker_id='owner',candidate_label='Luqman',attribution='continuity_pending')
            row=fil.context()[0];self.assertNotIn('candidate_speaker_id',row)
            self.assertEqual(row['speaker_id'],'unknown');self.assertEqual(row['verified'],verified)

    def test_correction_callback_is_copy_and_cannot_replay_heard_or_unplayed_speech(self):
        self.unknown();token=self.fil.propose('answer','Une réponse pas encore lue.')
        def faulty(row):row['text']='Une modification externe.';raise RuntimeError('offline callback')
        self.fil.on_attribution=faulty
        self.assertTrue(self.fil.associate_user('weak','owner','Luqman'))
        self.assertTrue(self.fil.relabel_user('weak','owner','Luqman',True))
        self.assertEqual(len(self.heard),1);self.assertEqual(len(self.fil.context()),1)
        self.assertNotIn('modification',self.fil.context()[0]['text'])
        self.assertTrue(self.fil.delivered(token));self.assertEqual(len(self.fil.context()),2)

    def test_state_remains_bounded_and_clear_revokes_pending_callbacks(self):
        self.fil=FilAppel(max_events=3,max_turns=32);self.fil.on_attribution=self.corrections.append
        for index in range(24):
            self.fil.user(str(index),'unknown','Voix non attribuée','Parole numéro '+str(index))
            self.fil.associate_user(str(index),'speaker_live_'+str(index),'Guest '+str(index))
        self.assertLessEqual(len(self.fil.context()),3);self.assertLessEqual(len(self.fil.threads()),9)
        self.assertLessEqual(len(self.fil._threads['unknown']),24)
        self.fil.clear();self.assertIsNone(self.fil.on_attribution)
        self.assertFalse(self.fil.clear_association('23'));self.assertEqual(self.fil.threads(),[])


if __name__=='__main__':unittest.main()
