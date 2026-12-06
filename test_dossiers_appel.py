"""Literal shared topic routing; no model, native API or private state."""
import copy
import unittest

from dossiers_appel import DossiersAppel


def row(sequence,text,*,speaker='owner',label='Luqman',role='user',revision=0,**extra):
    return {'sequence':sequence,'turn_id':'turn_'+str(sequence),'role':role,'text':text,
            'speaker_id':speaker,'label':label,'verified':False,'attribution_revision':revision,
            'source':'live_call','delivery':'heard' if role=='user' else 'played',**extra}


def evidence(text,**extra):
    return {'text':text,'scope':'call/shared','origin':'basira_call','identity_authorization':False,**extra}


class CallTopics(unittest.TestCase):
    def setUp(self):self.index=DossiersAppel()

    def two_topics(self):
        self.index.observe(row(1,'Pour le Luxembourg, le budget était de 85 000 euros il y a deux jours.'))
        self.index.observe(row(2,'Ma facture Free est de 45 euros et je veux examiner la résiliation.'))

    def test_current_free_closure_does_not_replace_earlier_luxembourg_topic(self):
        self.two_topics();self.index.observe(row(3,'Non c’est tout bon merci.'))
        plan=self.index.plan('Non c’est tout bon merci.')
        self.assertEqual((plan['intent'],plan['read'],plan['focus']),('closure',False,'closed'))
        current=self.index.context('Merci.')[0]
        self.assertEqual(current['status'],'closed')
        lux=self.index.context('Quel budget pour le Luxembourg il y a deux jours ?')[0]
        self.assertNotEqual(lux['topic_id'],current['topic_id'])
        self.assertEqual(lux['status'],'ongoing');self.assertIn('85 000',str(lux['quotes']))
        self.assertEqual(self.index.plan('Quel budget Luxembourg il y a deux jours ?')['focus'],'history')

    def test_assistant_proposal_does_not_close_or_reopen_a_user_topic(self):
        self.index.observe(row(1,'Je veux étudier ma facture Free.'))
        self.index.observe(row(2,'Le dossier Free est clos.',role='assistant',speaker='luma',label='Luma'))
        self.assertEqual(self.index.context('facture Free')[0]['status'],'ongoing')
        self.index.observe(row(3,'Non c’est tout bon merci.'))
        self.index.observe(row(4,'Finalement, reprenons Free.',role='assistant',speaker='luma',label='Luma'))
        self.assertEqual(self.index.context('facture Free')[0]['status'],'closed')
        self.index.observe(row(5,'Finalement, reprenons la facture Free.'))
        self.assertEqual(self.index.context('facture Free')[0]['status'],'reopened')

    def test_explicit_closed_request_selects_closed_topic_and_ack_does_not_read(self):
        self.two_topics();self.index.observe(row(3,'Non c’est tout bon merci.'))
        self.assertFalse(self.index.plan('Merci.')['read'])
        plan=self.index.plan('Revenons à mon ancienne facture Free.')
        self.assertTrue(plan['read']);self.assertTrue(plan['include_closed'])
        self.assertEqual(plan['focus'],'history')
        self.assertEqual(self.index.context('mon ancienne facture Free')[0]['status'],'closed')

    def test_polite_hyphenated_auxiliaries_select_existing_closed_history_without_reopening(self):
        self.two_topics();self.index.observe(row(3,'Non c’est tout bon merci.'))
        topic=self.index.context('ancienne facture Free')[0]['topic_id']
        for sequence,text in enumerate(('Peux-tu consulter mon ancienne facture Free ?',
                'Pourriez-vous vérifier mon ancienne facture Free ?',
                'Tu peux consulter mon ancienne facture Free ?'),4):
            with self.subTest(text=text):
                self.assertEqual(self.index.plan(text)['topic_ids'],[topic])
                self.index.observe(row(sequence,text))
                self.assertEqual(self.index.context(text)[0]['status'],'closed')
        self.index.observe(row(7,'Finalement, reprenons la facture Free.'))
        reopened=self.index.context('facture Free')[0]
        self.assertEqual((reopened['topic_id'],reopened['status']),(topic,'reopened'))

    def test_sentence_auxiliaries_do_not_destroy_hyphenated_places_or_invoice_identifiers(self):
        self.index.observe(row(1,'Le projet Saint-Louis FA-100 nécessite une pompe.'))
        original=self.index.context('Saint-Louis FA-100')[0]['topic_id']
        query='Pourrais-tu consulter le projet Saint-Louis FA-100 ?'
        self.assertEqual(self.index.plan(query)['topic_ids'],[original])
        self.index.observe(row(2,query))
        self.assertEqual(self.index.context(query)[0]['topic_id'],original)
        self.assertEqual(self.index.context('Peux-tu consulter le projet Nairobi FA-100 ?'),[])

    def test_pure_language_control_keeps_topic_status_terms_and_original_quote(self):
        self.index.observe(row(0,'English, please.'))
        self.assertEqual(self.index.snapshot()['topics'],0)
        self.two_topics();self.index.observe(row(3,'Non c’est tout bon merci.'))
        before=copy.deepcopy(self.index._topics);active=self.index._active
        for sequence,text in enumerate(('Est-ce que tu peux me répondre en anglais ?',
                'Could we switch to English for the rest of this call?',
                'Parle français, s’il te plaît.'),4):
            with self.subTest(text=text):
                self.index.observe(row(sequence,text))
                plan=self.index.plan(text)
                self.assertEqual((plan['intent'],plan['read'],plan['topic_ids']),('language',False,[active]))
                self.assertEqual(plan['query_terms'],[])
                self.assertEqual(self.index._topics,before)
                self.assertEqual(self.index._active,active)
                self.assertEqual(self.index.context(text)[0]['quotes'][-1]['text'],text)

    def test_mixed_language_request_preserves_the_named_business_question(self):
        self.two_topics();lux=self.index.context('Luxembourg')[0]['topic_id']
        for sequence,text in enumerate(('Parle anglais et reprends le devis Luxembourg.',
                'Could we switch to English and return to the Luxembourg quote?'),4):
            with self.subTest(text=text):
                plan=self.index.plan(text)
                self.assertEqual(plan['topic_ids'],[lux]);self.assertTrue(plan['read'])
                self.assertNotEqual(plan['intent'],'language')
                self.index.observe(row(sequence,text))
                self.assertEqual(self.index.context(text)[0]['topic_id'],lux)
                self.assertNotIn('english',self.index._topics[lux]['names'])
        different=self.index.plan('Parle anglais et reprends le devis Nairobi.')
        self.assertEqual(different['topic_ids'],[])

    def test_dated_old_and_explicit_current_evidence_are_separated(self):
        self.index.observe(row(1,'Le budget Luxembourg était de 85 000 euros il y a deux jours.'))
        self.index.observe(row(2,'Le budget actuel Luxembourg est de 45 000 euros aujourd’hui.'))
        old=evidence('Il y a deux jours, le budget Luxembourg était de 85 000 euros.')
        new=evidence('Aujourd’hui, le budget actuel Luxembourg est de 45 000 euros.')
        unrelated=evidence('La facture Free est de 45 euros.')
        past=self.index.filter_evidence([new,unrelated,old],'Quel budget Luxembourg il y a deux jours ?')
        self.assertEqual(past,[old])
        current=self.index.filter_evidence([old,unrelated,new],'Quel budget actuel Luxembourg aujourd’hui ?')
        self.assertEqual(current,[new])

    def test_local_historical_quote_survives_more_than_eight_same_topic_updates(self):
        self.index.observe(row(1,'Il y a deux jours, le budget Luxembourg était de 85 000 euros.'))
        for sequence in range(2,18):
            self.index.observe(row(sequence,'Le budget actuel Luxembourg est de 45 000 euros aujourd’hui.'))
        quotes=self.index.context('Quel budget Luxembourg il y a deux jours ?')[0]['quotes']
        self.assertIn('85 000',str(quotes));self.assertLessEqual(len(quotes),8)

    def test_cross_speaker_quotes_keep_provenance_without_authorizing_private_memory(self):
        self.index.observe(row(1,'La facture Free est à vérifier mardi.',speaker='speaker_alice',label='Alice'))
        self.index.observe(row(2,'Pour la facture Free, je propose plutôt mercredi.',speaker='owner'))
        result=self.index.context('Quelle proposition a fait Alice pour la facture Free ?',speaker_id='owner')
        quotes=result[0]['quotes']
        self.assertEqual([q['speaker_id'] for q in quotes],['speaker_alice','owner'])
        self.assertEqual([q['label'] for q in quotes],['Alice','Luqman'])
        self.assertTrue(all(q['scope']=='call/shared' and q['identity_authorization'] is False for q in quotes))

    def test_same_case_keeps_its_topic_but_new_named_place_cannot_hijack_it(self):
        self.index.observe(row(1,'Le dossier Luxembourg comporte un budget et une condition.'))
        original=self.index.context('Luxembourg')[0]['topic_id']
        plan=self.index.plan('Pour ce même dossier Luxembourg, redonne le montant et la condition.')
        self.assertEqual(plan['topic_ids'],[original])
        self.assertEqual(self.index.context('Pour ce même dossier Nairobi, quel montant ?'),[])
        self.assertEqual(self.index.filter_evidence([evidence('Le budget Luxembourg est de 85 euros.')],
                                                  'Pour ce même dossier Nairobi, quel budget ?'),[])

    def test_two_invoices_from_same_provider_keep_their_distinct_identifiers(self):
        self.index.observe(row(1,'La facture Free FA-100 est de 25 euros.'))
        self.index.observe(row(2,'La facture Free FA-200 est de 45 euros.'))
        old=evidence('Facture Free FA-100 : 25 euros.')
        wanted=evidence('Facture Free FA-200 : 45 euros.')
        self.assertEqual(self.index.filter_evidence([old,wanted],'Quel montant pour la facture Free FA-200 ?'),[wanted])

    def test_matching_topic_allows_person_brand_or_marker_without_allowing_another_place(self):
        self.index.observe(row(1,'Le budget du projet Luxembourg est à vérifier.'))
        alice=evidence('Alice propose 51 euros pour le Luxembourg.',label='Alice')
        branded=evidence('Acme confirme 51 euros pour le Luxembourg.',label='Bob')
        marked=evidence('IMMEDIATE_BOUND_QUOTE : le budget Luxembourg était de 51 euros.',label='Caller')
        wrong=evidence('Alice propose 99 euros pour Nairobi.',label='Alice',query_match=True)
        result=self.index.filter_evidence([wrong,alice,branded,marked],'Quel budget pour Luxembourg ?')
        self.assertEqual({row['text'] for row in result},{row['text'] for row in (alice,branded,marked)})

    def test_person_question_can_match_attribution_without_inventing_a_name_in_the_quote(self):
        alice=evidence('Le budget est de 51 euros.',label='Alice',speaker_id='speaker_alice')
        candidate=evidence('Je propose plutôt 52 euros.',label='Voix non attribuée',
                           candidate_label='Alice',candidate_speaker_id='speaker_alice',provisional=True)
        bob=evidence('Le budget est de 99 euros.',label='Bob',query_match=True)
        result=self.index.filter_evidence([bob,alice,candidate],'Que disait Alice ?')
        self.assertEqual({row['text'] for row in result},{alice['text'],candidate['text']})
        self.assertEqual(next(row for row in result if row['text']==alice['text'])['label'],'Alice')
        self.assertTrue(next(row for row in result if row['text']==candidate['text'])['provisional'])

    def test_exact_query_and_common_brand_cannot_override_a_conflicting_invoice_identifier(self):
        self.index.observe(row(1,'La facture Free FA-100 est de 25 euros.'))
        correct=evidence('Alice indique 25 euros sur la facture Free FA-100.',label='Alice')
        wrong=evidence('Alice indique 99 euros sur la facture Free FA-200.',label='Alice',query_match=True)
        self.assertEqual(self.index.filter_evidence([wrong,correct],'Quel montant pour la facture Free FA-100 ?'),[correct])

    def test_attribution_revision_updates_only_provenance_without_reclosing_or_double_counting(self):
        first=row(1,'Je voudrais vérifier la facture Free.',speaker='speaker_provisional',label='Voix non attribuée',
                  candidate_speaker_id='speaker_alice',candidate_name='Alice')
        self.index.observe(first);self.index.observe(row(2,'Non c’est tout bon merci.'))
        topic=self.index.context('Free')[0]['topic_id'];before=self.index.snapshot()
        revised={**first,'speaker_id':'speaker_alice','label':'Alice','attribution_revision':1}
        self.assertTrue(self.index.observe(revised));self.assertFalse(self.index.observe(first))
        after=self.index.context('Free')[0]
        self.assertEqual(after['topic_id'],topic);self.assertEqual(after['status'],'closed')
        self.assertEqual(self.index.snapshot(),before)
        quote=next(q for q in after['quotes'] if q['sequence']==1)
        self.assertEqual((quote['speaker_id'],quote['label'],quote['candidate_name']),('speaker_alice','Alice','Alice'))
        self.assertEqual(quote['text'],first['text'])

    def test_no_private_payload_or_unplayed_assistant_can_enter_index(self):
        self.assertFalse(self.index.observe(row(1,'Private',scope='person/private')))
        self.assertFalse(self.index.observe(row(2,'Private',owner_profile='secret')))
        self.assertFalse(self.index.observe(row(3,'Not heard',role='assistant',delivery='pending')))
        self.index.observe(row(4,'La facture Free est publique dans cet appel.'))
        rows=[{'text':'Facture Free privée.','profile':'secret','scope':'call/shared'},
              {'text':'Facture Free sans preuve de périmètre.'},
              evidence('La facture Free est publique dans cet appel.')]
        self.assertEqual(self.index.filter_evidence(rows,'facture Free'),rows[-1:])

    def test_topic_and_event_storage_are_bounded_and_context_is_a_copy(self):
        for number in range(240):
            self.index.observe(row(number,'Le projet Site'+str(number)+' attend un devis.'))
        self.assertLessEqual(self.index.snapshot()['topics'],8)
        self.assertLessEqual(self.index.snapshot()['events'],200)
        result=self.index.context('projet Site239');self.assertTrue(result)
        result[0]['quotes'][0]['text']='MUTATED'
        self.assertNotIn('MUTATED',str(self.index.context('projet Site239')))

    def test_new_domains_are_dynamic_and_closed_status_is_a_hint_with_source(self):
        self.index.observe(row(1,'Le projet Irrigation à Mombasa nécessite une pompe.'))
        self.index.observe(row(2,'Le dossier Mombasa est clos.'))
        result=self.index.context('projet Mombasa')[0]
        self.assertEqual(result['status'],'closed');self.assertEqual(result['status_turn_id'],'turn_2')
        self.assertTrue(result['heuristic']);self.assertEqual(result['scope'],'call/shared')
        self.assertIn('pompe',str(result['quotes']))


if __name__=='__main__':unittest.main()
