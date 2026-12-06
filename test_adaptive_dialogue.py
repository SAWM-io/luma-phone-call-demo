"""Adaptive dialogue regressions using synthetic speech and isolated fake services.

An uncertain take closes authority for that take. It must not delete trusted
reference evidence or the detached owner context needed after a fresh match.
"""
import asyncio
import unittest
from unittest.mock import patch

from contexte_appel import FilAppel, historical_request
from temps_reel import MemoryRouter
import test_overlap_dialogue as fixture


class AdaptiveDialogue(unittest.TestCase):
    setUp=fixture.OverlapDialogue.setUp
    post=fixture.OverlapDialogue.post
    new_call=fixture.OverlapDialogue.new_call
    turn=fixture.OverlapDialogue.turn

    def owner(self,text):
        self.provider.mode='clean';self.model.words[1000]=text
        response=self.turn(fixture.audio(1000))
        self.assertEqual(response['identity'],'owner')
        self.client.portal.call(asyncio.sleep,.02)
        return response

    def test_one_uncertain_take_keeps_shared_words_and_closes_private_authority(self):
        public='Le rendez-vous public est mardi à dix heures.'
        self.owner(public);self.provider.mode='uncertain';self.model.words[4000]='Oui, poursuivons ce rendez-vous.'
        before=(len(self.mem.reads),len(self.mem.compares),len(self.mem.adds),len(self.mem.writes))
        result=self.turn(fixture.audio(4000,600));generated=self.model.calls[-1]
        self.assertEqual(result['speaker_state'],'uncertain');self.assertEqual(result['memory_write'],'temporary')
        self.assertTrue(generated['opts']['guest']);self.assertEqual(generated['memories'],[])
        self.assertIsNone(generated['speaker']['verified_name'])
        self.assertTrue(any(row['text']==public for row in generated['shared']))
        self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(generated))
        self.assertEqual((len(self.mem.reads),len(self.mem.compares),len(self.mem.adds),len(self.mem.writes)),before)

    def test_one_uncertain_take_does_not_destroy_cached_owner_context_after_fresh_match(self):
        self.mem.excerpt='CACHED_OWNER_EPISODE: le budget convenu était de 51 euros.'
        self.owner('Nous examinons le budget du projet pour le Luxembourg.')
        reads=len(self.mem.reads);compares=len(self.mem.compares)
        self.provider.mode='uncertain';self.model.words[4000]='Oui, je vous écoute.'
        uncertain=self.turn(fixture.audio(4000,600))
        self.assertEqual(uncertain['speaker_state'],'uncertain')
        self.assertEqual(self.model.calls[-1]['memories'],[])
        self.provider.mode='clean';self.model.words[1000]='Oui.'
        returned=self.turn(fixture.audio(1000,1400))
        self.client.portal.call(asyncio.sleep,.02)
        self.assertEqual(returned['identity'],'owner')
        self.assertEqual(len(self.mem.compares),compares,'The preserved trusted voice reference should match locally.')
        self.assertEqual(len(self.mem.reads),reads,'One uncertain take must not force another native read after a fresh owner match.')
        self.assertIn('CACHED_OWNER_EPISODE',str(self.model.calls[-1]['memories']))

    def test_long_uncertain_zero_overlap_speech_is_shared_only_and_preserves_sealed_owner_cache(self):
        self.mem.excerpt='SEALED_OWNER_EPISODE: le dossier privé prévoit un budget de 51 euros.'
        public='Le rendez-vous public est mardi à dix heures.'
        self.owner(public)
        before=(len(self.mem.reads),len(self.mem.compares),len(self.mem.adds),len(self.mem.writes),len(self.voices.samples))
        self.model.calls.clear();self.model.transcribed.clear()
        heard='Je voudrais revenir sur la proposition concernant le rendez-vous de mardi.'
        self.model.words[1000]=heard
        async def uncertain_mono(data,separate=False):
            return {'status':'uncertain','overlap_ms':0,'speech_ms':len(data)/32,'compute_ms':1}
        with patch.object(self.provider,'analyser',side_effect=uncertain_mono):
            result=self.turn(fixture.audio(1000,3600))
        self.assertEqual(self.model.transcribed,[1000]);self.assertEqual(result['heard'],heard)
        generated=self.model.calls[-1]
        self.assertEqual(result['speaker_state'],'uncertain');self.assertEqual(result['memory_write'],'temporary')
        self.assertTrue(generated['opts']['guest']);self.assertEqual(generated['memories'],[])
        self.assertIsNone(generated['speaker']['verified_name'])
        self.assertTrue(any(row['text']==public for row in generated['shared']))
        self.assertNotIn('SEALED_OWNER_EPISODE',str(generated))
        self.assertEqual((len(self.mem.reads),len(self.mem.compares),len(self.mem.adds),len(self.mem.writes),len(self.voices.samples)),before)
        self.provider.mode='clean';self.model.words[1000]='Oui.'
        restored=self.turn(fixture.audio(1000,1400))
        self.client.portal.call(asyncio.sleep,.02)
        self.assertEqual(restored['identity'],'owner')
        self.assertIn('SEALED_OWNER_EPISODE',str(self.model.calls[-1]['memories']))
        self.assertEqual(len(self.mem.reads),before[0])

    def test_explicit_dated_history_request_is_not_treated_as_current_shared_followup(self):
        public='Nous avions un budget fixé pour le Luxembourg depuis plusieurs jours, avec des critères précis.'
        query='Quel budget avions-nous fixé pour le Luxembourg il y a deux jours ?'
        self.mem.excerpt='CURRENT_OWNER_EPISODE: nous comparons les options actuelles.'
        self.owner(public)
        self.mem.excerpt='REQUESTED_OLDER_EPISODE: le montant fixé deux jours avant était de 43 euros.'
        self.model.words[1000]=query
        reads=len(self.mem.reads)
        self.turn(fixture.audio(1000,1400))
        self.assertGreater(len(self.mem.reads),reads,'The dated historical request must refresh owner recall.')
        self.assertIn('REQUESTED_OLDER_EPISODE',str(self.model.calls[-1]['memories']))
        self.assertTrue(any(row['text']==public for row in self.model.calls[-1]['shared']))

    def test_shared_followup_guard_distinguishes_dated_history_from_ordinary_resume(self):
        fil=FilAppel()
        fil.user('public','owner','Camille',
                 'Nous avions un budget fixé pour le Luxembourg depuis plusieurs jours, avec des critères précis.',True)
        past='Quel budget avions-nous fixé pour le Luxembourg il y a deux jours ?'
        self.assertTrue(MemoryRouter.explicit(past))
        self.assertFalse(fil.continues(past),'A dated request cannot bypass historical recall.')
        self.assertTrue(fil.continues('On reprend le budget du Luxembourg ?'))

    def test_relative_past_markers_take_precedence_over_matching_shared_topic_words(self):
        fil=FilAppel()
        dates=('il y a deux jours','il y a 2 semaines','il y a quelques mois',
               'il y a environ trois années','il y a plusieurs jours',
               'two days ago','2 weeks ago','a month ago','days ago',
               'last week','previous months','the past few weeks','earlier this month')
        for index,date in enumerate(dates):
            # Even exact lexical overlap cannot convert dated history into a
            # same-call continuation. Such words may be quoted publicly too.
            text='Le budget Luxembourg : '+date
            fil.user('dated_'+str(index),'owner','Camille',text,True)
            with self.subTest(date=date):
                self.assertFalse(fil.continues(text));self.assertTrue(historical_request(text))

    def test_future_and_ordinary_continuations_are_not_new_past_markers(self):
        fil=FilAppel()
        fil.user('plans','owner','Camille',
                 'On reprend le budget Luxembourg dans deux jours, next week, pour planifier la réunion.',True)
        for text in ('On reprend le budget du Luxembourg ?',
                     'Le budget Luxembourg dans deux jours.',
                     'Le budget Luxembourg next week.'):
            with self.subTest(text=text):
                self.assertTrue(fil.continues(text));self.assertFalse(historical_request(text))
        self.assertFalse(historical_request('Le rendez-vous est prévu le 10 décembre 2026.'))

    def test_same_dossier_reference_uses_actual_topic_even_when_requesting_new_attributes(self):
        fil=FilAppel();fil.user('topic','owner','Camille','Nous examinons le dossier Luxembourg et son budget.',True)
        for text in ('Pour ce même dossier Luxembourg, redonne-moi le montant et la condition associée.',
                     'Pour ce projet Luxembourg, précise la condition et le montant.',
                     'For the same case Luxembourg, give me the amount and its associated condition.',
                     'For this same project Luxembourg, give me the amount again.'):
            with self.subTest(text=text):self.assertTrue(fil.continues(text))
        for text in ('Pour ce même dossier Nairobi, redonne-moi le montant et la condition associée.',
                     'Pour ce même dossier nairobi, redonne-moi le budget et la condition.',
                     'Pour ce même dossier Luxembourg, comparons le montant de Nairobi.',
                     'Pour ce même dossier Luxembourg il y a deux jours, redonne-moi le montant.',
                     'For the same case Luxembourg last week, give me the amount.',
                     'Autre sujet : pour ce même dossier Luxembourg, redonne-moi le montant.',
                     'Pour ce même dossier Luxembourg le 10 décembre 2026, redonne-moi le montant.'):
            with self.subTest(text=text):self.assertFalse(fil.continues(text))

    def test_eight_same_dossier_followups_reuse_historical_amount_and_condition_without_new_reads(self):
        self.mem.excerpt='Le dossier Luxembourg prévoyait 85 000 euros sous condition de 5 % d’apport.'
        self.owner('Pour le Luxembourg, quel budget avions-nous convenu il y a deux jours ?')
        reads=len(self.mem.reads)
        for number in range(8):
            self.model.words[1000]='Pour ce même dossier Luxembourg, redonne-moi le montant et la condition associée.'
            self.turn(fixture.audio(1000,1400))
            self.client.portal.call(asyncio.sleep,.01)
            with self.subTest(followup=number):
                self.assertEqual(len(self.mem.reads),reads)
                self.assertIn('85 000',str(self.model.calls[-1]['memories']))
                self.assertIn('5 %',str(self.model.calls[-1]['memories']))


if __name__=='__main__':unittest.main()
