"""Controller-level shared dossier routing with simulated native results only."""
from copy import deepcopy
import unittest

from expression import Replique
from temps_reel import CALL_DOSSIERS, CALL_LANGUAGE
import test_memoire_appel_serveur as base
import test_overlap_dialogue as audio_fixture


def native(event,text,*,speaker='speaker_alice',label='Alice',**extra):
    return {'event':event,'speaker_id':speaker,'label':label,'text':text,'source':'live_call',
            'role':'user','delivery':'heard','provisional':True,'origin':'basira_call',
            'evidence_id':'ev_'+event.encode().hex()[:32].ljust(32,'a'),
            'identity_authorization':False,**extra}


class DossierModel(base.ThreadModel):
    def __init__(self,events):super().__init__(events);self.poison=False
    async def expression(self,*args,**kwargs):
        response=await super().expression(*args,**kwargs)
        self.calls[-1]['dossiers']=deepcopy(CALL_DOSSIERS.get())
        self.calls[-1]['language']=CALL_LANGUAGE.get()
        return Replique('Je relis votre facture Free FA-100 et tout son montant.','pose') if self.poison else response


class TopicRoutingController(unittest.TestCase):
    setUp=base.CallMemoryController.setUp
    post=base.CallMemoryController.post
    new_call=base.CallMemoryController.new_call
    turn=base.CallMemoryController.turn
    known_owner=base.CallMemoryController.known_owner
    listen=base.CallMemoryController.listen
    respond=base.CallMemoryController.respond
    settle=base.CallMemoryController.settle

    def open_app(self,shared=True):
        self.model=DossierModel(self.events);self.native_rows=[]
        original=self.shared.recall
        async def recall(call_id,query,limit=8):
            await original(call_id,query,limit)
            return deepcopy(self.native_rows)
        self.shared.recall=recall
        return base.CallMemoryController.open_app(self,shared)

    def heard(self,tid,text,marker=2000):
        self.model.words[marker]=text
        return self.listen(tid,marker)

    def test_selected_invoice_identifier_and_luxembourg_do_not_mix_cached_evidence(self):
        self.native_rows=[native('free100','La facture Free FA-100 est de 25 euros.'),
            native('free200','La facture Free FA-200 est de 45 euros.'),
            native('luxold','Il y a deux jours, le budget Luxembourg était de 85 000 euros.')]
        self.heard('first_invoice','Quel montant pour la facture Free FA-100 ?')
        self.respond('read_first');self.settle()
        first_topic=self.model.calls[-1]['dossiers']['plan']['topic_ids']
        self.heard('other_invoice','Quel montant pour la facture Free FA-200 ?')
        self.respond('read_second')
        second=self.model.calls[-1]
        self.assertNotEqual(second['dossiers']['plan']['topic_ids'],first_topic)
        self.assertEqual([row['event'] for row in second['evidence']],['free200'])
        self.heard('lux_query','Quel était le budget Luxembourg il y a deux jours ?')
        self.respond('read_lux')
        lux=self.model.calls[-1]
        self.assertEqual(lux['dossiers']['plan']['focus'],'history')
        self.assertEqual([row['event'] for row in lux['evidence']],['luxold'])
        self.assertNotIn('FA-100',str(lux['dossiers']['topics']))
        self.assertEqual((self.mem.compares,self.mem.reads),([],[]))

    def test_closed_free_topic_is_not_current_lux_topic_and_explicit_old_invoice_remains_retrievable(self):
        self.native_rows=[native('invoice','La facture Free FA-100 était de 25 euros.'),
                          native('lux','Le budget Luxembourg est de 45 000 euros.')]
        self.heard('free','Nous examinons la facture Free FA-100.')
        self.respond('free_answer');self.settle()
        before=(len(self.model.calls),len(self.shared.reads),len(self.mem.reads))
        self.heard('close_free','Non c’est tout bon merci.')
        self.respond('closed_reply');self.settle()
        self.assertEqual((len(self.model.calls),len(self.shared.reads),len(self.mem.reads)),before)
        self.heard('lux','Quel est le budget du projet Luxembourg ?')
        self.respond('lux_answer')
        selected=self.model.calls[-1]
        self.assertEqual([row['event'] for row in selected['evidence']],['lux'])
        self.assertEqual(selected['dossiers']['topics'][0]['status'],'ongoing')
        self.heard('old_free','Peux-tu consulter mon ancienne facture Free FA-100 ?')
        self.respond('old_free_answer')
        older=self.model.calls[-1]
        self.assertTrue(older['dossiers']['plan']['include_closed'])
        self.assertEqual(older['dossiers']['topics'][0]['status'],'closed')
        self.assertEqual([row['event'] for row in older['evidence']],['invoice'])

    def test_explicit_past_selects_the_original_other_person_quote(self):
        self.native_rows=[native('alice_old','Il y a deux jours, Alice proposait 85 000 euros pour le Luxembourg.'),
                          native('bob_now','Aujourd’hui, le budget actuel Luxembourg est de 45 000 euros.',speaker='speaker_bob',label='Bob')]
        self.heard('alice','Je m’appelle Alice. Pour Luxembourg, je proposais 85 000 euros il y a deux jours.')
        self.respond('alice_reply');self.settle()
        self.heard('bob','Je m’appelle Bob. Pour Luxembourg, je propose maintenant 45 000 euros.',4000)
        self.heard('question_alice','Quelle proposition Alice avait-elle faite pour le Luxembourg il y a deux jours ?',4000)
        self.respond('historical_alice')
        current=self.model.calls[-1]
        self.assertEqual(current['dossiers']['plan']['focus'],'history')
        self.assertEqual([(r['speaker_id'],r['label']) for r in current['evidence']],[('speaker_alice','Alice')])
        self.assertTrue(all(r['identity_authorization'] is False for r in current['evidence']))
        self.assertEqual((current['history'],current['memories']),([],[]))
        self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(current))

    def test_language_only_switch_keeps_luxembourg_context_without_another_recall(self):
        phrase='Est-ce que tu peux me répondre en anglais ?'
        self.heard('lux_before_language','Pour le Luxembourg, le devis est de 45 000 euros.')
        self.respond('lux_before_language_answer');self.settle()
        topic=self.model.calls[-1]['dossiers']['plan']['topic_ids']
        before=(len(self.shared.reads),len(self.mem.reads),len(self.mem.compares))
        self.heard('english_control',phrase)
        self.respond('english_control_answer');self.settle()
        call=self.model.calls[-1];plan=call['dossiers']['plan']
        self.assertEqual(call['language'],'en')
        self.assertEqual((plan['intent'],plan['read'],plan['topic_ids']),('language',False,topic))
        self.assertEqual((len(self.shared.reads),len(self.mem.reads),len(self.mem.compares)),before)
        self.assertIn('45 000',str(call['dossiers']['topics']))
        self.assertIn(phrase,str(call['dossiers']['topics']))
        self.assertEqual((call['history'],call['memories']),([],[]))
        self.heard('mixed_followup','Parle anglais et reprends le devis Luxembourg.')
        self.respond('mixed_followup_answer')
        mixed=self.model.calls[-1]
        self.assertEqual(mixed['language'],'en')
        self.assertEqual(mixed['dossiers']['plan']['topic_ids'],topic)
        self.assertNotEqual(mixed['dossiers']['plan']['intent'],'language')
        self.assertTrue(mixed['dossiers']['plan']['read'])

    def test_exact_native_query_can_supply_synonyms_without_overriding_named_topic_conflicts(self):
        self.native_rows=[native('semantic','Le relevé indique quarante-cinq euros à régler sous quinze jours.',query_match=True),
                          native('wrong_place','Le dossier Nairobi demande 900 euros.',query_match=True),
                          native('wrong_invoice','La facture Free FA-200 est de 99 euros.',query_match=True)]
        self.heard('semantic_query','Quel montant pour ma facture Free FA-100 ?')
        self.respond('start_semantic');self.settle();self.respond('same_semantic')
        chosen=self.model.calls[-1]['evidence']
        self.assertEqual([r['event'] for r in chosen],['semantic']);self.assertTrue(chosen[0]['query_match'])
        self.heard('different_query','Quel budget pour le projet Luxembourg ?')
        self.respond('changed_semantic')
        self.assertEqual(self.model.calls[-1]['evidence'],[],
                         'A Cloud-supplied query_match flag from another cache key must not override topic routing.')

    def test_completion_and_farewell_bypass_a_poisonous_model_and_all_new_recalls(self):
        for index,(route,phrase) in enumerate((('dialogue','Non c’est tout bon merci'),
                ('dialogue','Parfait merci bonne journée'),('capture','Non c’est tout bon merci'),
                ('capture','Parfait merci bonne journée'))):
            with self.subTest(route=route,phrase=phrase):
                if index:self.post('hangup',call_id=self.cid,callback=False);self.new_call()
                self.model.poison=False;self.model.words[1000]='Nous vérifions la facture Free FA-100.'
                self.known_owner();self.settle();self.model.poison=True
                before=(len(self.model.calls),len(self.shared.reads),len(self.mem.reads),len(self.mem.compares))
                self.model.words[1000]=phrase
                if route=='dialogue':answer=self.turn(audio_fixture.audio(1000,1400))
                else:
                    self.listen('closure_'+str(index),1000,1400)
                    answer=self.respond('closure_response_'+str(index))
                self.settle()
                self.assertEqual((len(self.model.calls),len(self.shared.reads),len(self.mem.reads),len(self.mem.compares)),before)
                self.assertNotIn('facture',answer['say'].casefold());self.assertNotIn('FA-100',answer['say'])
                self.assertTrue(answer['say'].startswith('Très bien'))
                if 'journée' in phrase:self.assertIn('bonne journée',answer['say'])
        self.model.poison=False


if __name__=='__main__':unittest.main()
