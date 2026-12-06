"""Clean-owner continuous capture proof and invalidation, with isolated fake APIs.

No physical microphone, model API, Cloud Basira, or persisted biometric is used.
Only a current clean complete take may authorize the owner's private response.
"""
import asyncio
import base64
import unittest
from unittest.mock import patch

import test_overlap_dialogue as fixture
from test_live_speakers import LiveTranscription


class CleanOwnerCapture(unittest.TestCase):
    post=fixture.OverlapDialogue.post
    new_call=fixture.OverlapDialogue.new_call
    turn=fixture.OverlapDialogue.turn
    known_owner=fixture.OverlapDialogue.known_owner

    def setUp(self):
        fixture.OverlapDialogue.setUp(self)
        async def identify(data):
            self.mem.compares.append(len(data))
            return data[:2]==fixture.audio(1000,1)[:2]
        self.mem.identify=identify
        self.journal.save('owner','previous','private_history',
                          'PRIVATE_OWNER_HISTORY: le dossier Luxembourg est antérieur à cet appel.',
                          'Une réponse du dossier privé.')
        self.mem.excerpt='PRIVATE_OWNER_RECALL: le budget précédent du Luxembourg était de 51 euros.'
        self.answers=0

    def listen(self,tid,marker=1000,ms=8000):
        data=fixture.audio(marker,ms)
        response=self.post('listen',call_id=self.cid,turn_id=tid,audio=base64.b64encode(data).decode())
        response.raise_for_status();return response.json()

    def respond(self):
        self.answers+=1
        response=self.post('respond',call_id=self.cid,turn_id='captured_answer_'+str(self.answers))
        response.raise_for_status();return response.json()

    def clean_owner_proof(self,tid='owner_chunk'):
        self.known_owner();self.model.calls.clear();self.model.transcribed.clear()
        self.provider.mode='clean'
        self.model.words[1000]='Peux-tu retrouver ce que je t’avais dit du dossier Luxembourg et de son budget ?'
        result=self.listen(tid)
        self.client.portal.call(asyncio.sleep,.03)
        self.assertTrue(result['separated_transcripts'][0]['verified'],'This invalidation test must first establish a real current owner capture proof.')
        self.assertEqual(result['separated_transcripts'][0]['speaker_id'],'owner')
        return result

    def assert_shared_response(self,result):
        self.assertNotEqual(result['identity'],'owner')
        self.assertEqual(result['speaker_scope'],'call/shared')
        generated=self.model.calls[-1]
        self.assertTrue(generated['opts']['guest']);self.assertEqual(generated['history'],[])
        self.assertEqual(generated['memories'],[]);self.assertIsNone(generated['speaker']['verified_name'])
        self.assertNotIn('PRIVATE_OWNER_HISTORY',str(generated))
        self.assertNotIn('PRIVATE_OWNER_RECALL',str(generated))

    def test_verified_clean_owner_capture_starts_recall_without_llm_then_responds_privately(self):
        result=self.clean_owner_proof()
        self.assertEqual(self.model.calls,[],'Ingestion must not generate an answer.')
        row=result['separated_transcripts'][0]
        self.assertTrue(row['verified']);self.assertEqual(row['speaker_id'],'owner')
        self.assertEqual(row['recognition'],'live_audio')
        self.assertTrue(any('luxembourg' in query.casefold() for query in self.mem.reads))
        answer=self.respond();generated=self.model.calls[-1]
        self.assertEqual((answer['identity'],answer['speaker_scope']),('owner','person/private'))
        self.assertFalse(generated['opts'].get('guest',False))
        self.assertEqual(generated['speaker']['memory_scope'],'person/private')
        self.assertIn('PRIVATE_OWNER_HISTORY',str(generated['history']))
        self.assertIn('PRIVATE_OWNER_RECALL',str(generated['memories']))
        self.assertEqual(generated['text'],self.model.words[1000],'A response must use the actual captured speech, not a fictional user instruction.')
        stored=self.journal.run('SELECT heard FROM turns WHERE call_id=?',(self.cid,))
        self.assertFalse(any('Répondez aux dernières interventions' in row[0] for row in stored))

    def test_first_complete_eight_second_clean_take_can_verify_existing_profile_without_prefix(self):
        self.provider.mode='clean'
        self.model.words[1000]='Je veux reprendre notre ancien dossier Luxembourg et le budget prévu.'
        result=self.listen('first_complete_owner')
        self.client.portal.call(asyncio.sleep,.03)
        self.assertEqual(self.mem.compares,[len(fixture.audio(1000,8000))])
        self.assertEqual(self.mem.adds,[],'An existing profile is checked, never enrolled from capture.')
        self.assertEqual(self.model.calls,[])
        self.assertTrue(result['separated_transcripts'][0]['verified'])
        answer=self.respond();self.assertEqual(answer['identity'],'owner')
        self.assertEqual(answer['speaker_scope'],'person/private')

    def test_first_mixed_capture_never_authorizes_owner_or_calls_native_identification(self):
        self.provider.mode='overlap'
        result=self.listen('first_mixed',4000)
        self.assertEqual((self.mem.compares,self.mem.adds,self.mem.reads,self.model.calls),([],[],[],[]))
        self.assertEqual(len(result['separated_transcripts']),2)
        self.assertTrue(all(not row['verified'] for row in result['separated_transcripts']))
        self.assert_shared_response(self.respond())

    def test_new_uncertain_overlap_guest_or_declared_other_take_invalidates_private_response(self):
        cases=(('uncertain','uncertain',4000,8000),('overlap','overlap',4000,8000),
               ('guest','clean',2000,1800),('declared_other','clean',1000,8000))
        for index,(case,mode,marker,ms) in enumerate(cases):
            with self.subTest(case=case):
                if index:
                    self.post('hangup',call_id=self.cid,callback=False);self.new_call()
                    self.model.words[1000]='Je reprends mon dossier de renouvellement.'
                self.clean_owner_proof('good_'+str(index))
                self.provider.mode=mode
                if case=='declared_other':self.model.words[1000]='Je m’appelle Alice, ce n’est pas Camille.'
                self.listen('changed_'+str(index),marker,ms)
                self.model.calls.clear()
                self.assert_shared_response(self.respond())

    def test_replayed_cached_old_owner_capture_cannot_reactivate_a_newer_guest_take(self):
        original=self.clean_owner_proof('old_owner')
        self.listen('new_guest',2000,1800)
        replay=self.listen('old_owner')
        self.assertEqual(replay['separated_transcripts'][0]['text'],original['separated_transcripts'][0]['text'])
        self.model.calls.clear();self.assert_shared_response(self.respond())

    def test_new_websocket_turn_closes_capture_proof_until_its_clean_capture_completes(self):
        self.clean_owner_proof('before_socket')
        with patch('serveur.TranscriptionFlux',LiveTranscription):
            with self.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
                    headers={'Origin':'http://127.0.0.1:8791'}) as ws:
                ws.send_json({'call_id':self.cid,'turn_id':'new_socket_take'})
                self.client.portal.call(asyncio.sleep,.02)
                self.model.calls.clear();self.assert_shared_response(self.respond())
                ws.send_bytes(fixture.audio(1000,8000));ws.send_json({'type':'end'})
        self.provider.mode='clean';self.listen('new_socket_take')
        restored=self.respond()
        self.assertEqual((restored['identity'],restored['speaker_scope']),('owner','person/private'))


if __name__=='__main__':unittest.main()
