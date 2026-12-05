"""Shared live speech never imports personal evidence or unplayed generated text."""
import json
import unittest

from contexte_appel import FilAppel


class SharedCall(unittest.TestCase):
    def test_separated_audio_cannot_claim_verified_identity(self):
        thread=FilAppel()
        self.assertTrue(thread.user('split','separated_track_1','Camille','Une piste provisoire.',True,source='separated_audio'))
        row=thread.context()[0]
        self.assertFalse(row['verified']);self.assertEqual(row['source'],'separated_audio')
        self.assertFalse(thread.user('bad','owner','Camille','Une source inconnue.',True,source='invented_authority'))

    def test_guest_and_returning_owner_share_attributed_live_inputs(self):
        thread = FilAppel()
        thread.user('1', 'owner', 'Camille', 'Nous vérifions le renouvellement du forfait.', True)
        thread.user('2', 'guest', 'TGPT', 'Je propose de vérifier la dernière facture.')
        thread.user('3', 'owner', 'Camille', 'Qu’avait-il proposé ?', True)
        rows = thread.context(exclude_turn='3')
        self.assertEqual([r['speaker_id'] for r in rows], ['owner', 'guest'])
        self.assertEqual([r['verified'] for r in rows], [True, False])
        self.assertEqual({r['source'] for r in rows}, {'live_call'})

    def test_generated_private_reply_stays_absent_until_known_playback_ack(self):
        thread = FilAppel()
        thread.user('1', 'owner', 'Camille', 'Je reprends mon dossier.', True)
        token = thread.propose('1', 'Une réponse privée qui pourrait être interrompue.')
        self.assertNotIn('réponse privée', json.dumps(thread.context(), ensure_ascii=False))
        self.assertFalse(thread.delivered('an-unregistered-token'))
        self.assertTrue(thread.delivered(token))
        self.assertFalse(thread.delivered(token))
        rows = thread.context()
        self.assertEqual(rows[-1]['delivery'], 'played')
        self.assertEqual(rows[-1]['label'], 'Luma')

    def test_turn_replay_cannot_duplicate_or_relabel_an_input(self):
        thread = FilAppel()
        self.assertTrue(thread.user('1', 'guest', 'TGPT', 'Je prends le relais.'))
        self.assertFalse(thread.user('1', 'owner', 'Camille', 'Un remplacement incorrect.', True))
        self.assertEqual(len(thread.context()), 1)
        self.assertEqual(thread.context()[0]['speaker_id'], 'guest')

    def test_interrupt_retains_heard_input_and_played_sentence_only(self):
        thread = FilAppel()
        thread.user('1', 'guest', 'TGPT', 'Ma question a bien été entendue.')
        played = thread.propose('1', 'La première phrase a été lue.')
        pending = thread.propose('1', 'La suite est annulée avant lecture.')
        thread.delivered(played)
        self.assertEqual(thread.discard('1'), 1)
        self.assertFalse(thread.delivered(pending))
        self.assertIsNone(thread.propose('1', 'Une réponse périmée tardive.'))
        text = str(thread.context())
        self.assertIn('question a bien', text)
        self.assertIn('première phrase', text)
        self.assertNotIn('suite est annulée', text)

    def test_final_input_arriving_after_cancel_is_not_erased(self):
        thread = FilAppel()
        thread.discard('1')
        self.assertTrue(thread.user('1', 'guest', 'TGPT', 'Une parole finale reconnue.'))
        self.assertEqual(len(thread.context()), 1)
        self.assertIsNone(thread.propose('1', 'Une génération annulée.'))

    def test_delayed_playback_ack_keeps_causal_order(self):
        thread = FilAppel()
        thread.user('1', 'owner', 'Camille', 'Une première question.', True)
        token = thread.propose('1', 'Une phrase entendue avant le relais.')
        thread.user('2', 'guest', 'TGPT', 'Je prends maintenant le relais.')
        thread.delivered(token)
        self.assertEqual([r['role'] for r in thread.context()], ['user', 'assistant', 'user'])

    def test_pending_audio_and_event_storage_are_bounded(self):
        thread = FilAppel(max_events=3, max_chars=36, max_pending=2,
                          utterance_limit=20, max_segments=3)
        first = thread.propose('0', 'Une phrase trop ancienne.')
        thread.propose('1', 'Deuxième phrase.')
        thread.propose('2', 'Troisième phrase.')
        self.assertFalse(thread.delivered(first))
        for i in range(3, 12):
            thread.user(str(i), 'guest', 'TGPT', 'Une longue parole entendue.')
            thread.delivered(thread.propose(str(i), 'Une réponse complète.'))
        stats = thread.snapshot()
        self.assertLessEqual(stats['events'], 3)
        self.assertLessEqual(stats['characters'], 36)
        self.assertLessEqual(stats['pending_segments'], 2)
        self.assertLessEqual(stats['segment_records'], 3)
        self.assertTrue(all(len(r['text']) <= 20 for r in thread.context()))

    def test_seen_turns_remain_idempotent_after_event_trimming(self):
        thread = FilAppel(max_events=1)
        thread.user('1', 'owner', 'Camille', 'Première parole.', True)
        thread.user('2', 'guest', 'TGPT', 'Deuxième parole.')
        self.assertFalse(thread.user('1', 'owner', 'Camille', 'Première parole.', True))
        self.assertEqual(thread.context()[0]['turn_id'], '2')

    def test_registration_exhaustion_is_nonfatal_and_bounded(self):
        thread = FilAppel(max_turns=2)
        thread.user('1', 'owner', 'Camille', 'Bonjour.', True)
        thread.discard('2')
        self.assertFalse(thread.user('3', 'guest', 'TGPT', 'Une autre parole.'))
        self.assertIsNone(thread.propose('3', 'Une autre réponse.'))
        self.assertEqual(thread.snapshot()['tracked_turns'], 2)

    def test_clear_starts_an_empty_call_and_revokes_old_tokens(self):
        thread = FilAppel()
        thread.user('old', 'owner', 'Camille', 'Le contexte de l’ancien appel.', True)
        token = thread.propose('old', 'Une ancienne réponse.')
        thread.clear()
        self.assertFalse(thread.delivered(token))
        self.assertEqual(thread.context(), [])
        self.assertEqual(thread.snapshot()['tracked_turns'], 0)

    def test_context_is_a_copy_and_metrics_have_no_speech_or_identity(self):
        thread = FilAppel()
        thread.user('1', 'owner', 'Camille', 'Un contenu personnel prononcé.', True)
        thread.context()[0]['text'] = 'Altéré ailleurs.'
        self.assertNotIn('Altéré', str(thread.context()))
        stats = json.dumps(thread.snapshot())
        self.assertNotIn('Camille', stats)
        self.assertNotIn('personnel', stats)

    def test_duplicate_sentence_registration_has_one_playback_token(self):
        thread = FilAppel()
        token = thread.propose('1', 'Je vous écoute.')
        self.assertEqual(thread.propose('1', 'Je vous écoute.'), token)
        thread.delivered(token)
        self.assertEqual(thread.propose('1', 'Je vous écoute.'), token)
        self.assertEqual(len(thread.context()), 1)


class Continuation(unittest.TestCase):
    def setUp(self):
        self.thread = FilAppel()
        self.thread.user('1', 'owner', 'Camille', 'Nous cherchons la date de renouvellement du forfait Free.', True)
        token = self.thread.propose('1', 'Vous pouvez vérifier le renouvellement sur votre facture.')
        self.thread.delivered(token)

    def test_current_topic_and_ordinary_acknowledgements_continue(self):
        for text in ['Oui, je vous écoute.', 'Je reprends le fil.',
                     'On parlait de la date de renouvellement.', 'Et cette date ?',
                     'Quelle est la prochaine étape ?', 'Qu’avait-il proposé ?',
                     "Qu’est-ce que l’autre personne a dit ?"]:
            self.assertTrue(self.thread.continues(text), text)

    def test_registered_current_input_does_not_count_as_previous_context(self):
        thread = FilAppel()
        thread.user('1', 'guest', 'TGPT', 'Je reprends le fil.')
        self.assertFalse(thread.continues('Je reprends le fil.'))
        self.thread.user('2', 'owner', 'Camille', 'Je reprends le fil.', True)
        self.assertTrue(self.thread.continues('Je reprends le fil.'))

    def test_historical_and_calendar_requests_are_not_rerouted_as_live_followups(self):
        for text in ['Tu te souviens du forfait Free ?', 'Rappelle-moi la date de renouvellement.',
                     'On parlait du forfait lors du dernier appel.', 'Et la facture de la semaine dernière ?',
                     'Fais un flashback au 2026-04-15.', 'Quelle date était prévue le 15 mars ?',
                     'Reprenons notre échange en 2024.', 'Retrouve nos anciens dialogues.']:
            self.assertFalse(self.thread.continues(text), text)

    def test_explicit_retrieval_beats_high_topic_overlap(self):
        for text in ['Peux-tu me rappeler le renouvellement du forfait Free et la facture ?',
                     'Remember le renouvellement du forfait Free et la facture.',
                     'Nos anciens dialogues sur le renouvellement du forfait Free et la facture.',
                     'Notre dernier échange sur le renouvellement du forfait Free et la facture.']:
            self.assertFalse(self.thread.continues(text), text)

    def test_followup_words_do_not_hijack_an_unrelated_topic(self):
        for text in ['Je reprends le fil de la chirurgie cardiaque.', 'Et le Luxembourg ?',
                     'Autre sujet : le prix du forfait.', 'Comment fonctionne un moteur quantique ?']:
            self.assertFalse(self.thread.continues(text), text)

    def test_pending_generation_cannot_establish_a_live_topic(self):
        thread = FilAppel()
        thread.propose('1', 'Le renouvellement du forfait est en avril.')
        self.assertFalse(thread.continues('Et cette date de renouvellement ?'))


if __name__ == '__main__':
    unittest.main()
