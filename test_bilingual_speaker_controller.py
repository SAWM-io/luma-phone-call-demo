"""English call-local names with synthetic audio, memory and voice providers.

These are controller routing tests, not biometric or native ASR qualifications.
No microphone, model API, Cloud Basira or persisted voice signature is used.
"""
import base64
import inspect
import unittest

import test_memoire_appel_serveur as controller
import test_overlap_dialogue as fixture
from speaker_naming import QUESTIONS


class BilingualSpeakerController(unittest.TestCase):
    setUp=controller.CallMemoryController.setUp
    open_app=controller.CallMemoryController.open_app
    post=controller.CallMemoryController.post
    settle=controller.CallMemoryController.settle
    respond=controller.CallMemoryController.respond

    def new_call(self):
        # A registered owner exists, but none of these guest clips is owner proof.
        self.mem.accept=False
        response=self.post('start',language='en');response.raise_for_status()
        self.cid=response.json()['call_id']
        self.post('answer',call_id=self.cid,consent=False).raise_for_status()

    def state(self):
        endpoint=next(route.endpoint for route in self.client.app.routes if route.path=='/api/start')
        return inspect.getclosurevars(endpoint).nonlocals['call']

    def listen(self,tid,words,*,marker=2000,ms=1400):
        self.model.words[marker]=words
        response=self.post('listen',call_id=self.cid,turn_id=tid,
            audio=base64.b64encode(fixture.audio(marker,ms)).decode())
        response.raise_for_status();return response.json()

    def ready_guest(self):
        first=self.listen('topic_one','For the Luxembourg quote, I would like to discuss the installation budget.',ms=1200)
        second=self.listen('topic_two','The Luxembourg installation also needs a delivery date.',ms=1400)
        sid=first['separated_transcripts'][0]['speaker_id']
        self.assertNotEqual(sid,'unknown')
        self.assertEqual(second['separated_transcripts'][0]['speaker_id'],sid)
        progress=next(row for row in self.state().voice_bank.view() if row['speaker_id']==sid)
        self.assertTrue(progress['ready']);self.assertGreaterEqual(progress['observations'],2)
        self.assertEqual(self.state().worlds.active,sid)
        self.assertIsNone(self.state().worlds.guests[sid].name)
        return sid

    def ask_name(self,sid):
        result=self.respond('ask_name')
        self.assertEqual(result['say'],QUESTIONS['en'])
        self.assertEqual(self.state().name_target,sid)
        voice=self.state().naming._voices[sid]
        self.assertFalse(voice.asked,'Reservation alone is not a playback receipt.')
        self.post('delivered',call_id=self.cid,segment_id=result['segment_id']).raise_for_status()
        self.assertTrue(voice.asked)
        return result

    def assert_private_closed(self):
        self.settle()
        self.assertEqual((self.mem.reads,self.mem.writes,self.mem.adds),([],[],[]))
        self.assertEqual(self.mem.compares,[],'Short guest clips must not trigger native owner verification.')
        c=self.state()
        self.assertEqual(c.profile,'');self.assertFalse(c.verified_turn)
        self.assertEqual(c.owner_capture_proof,{})
        self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(self.shared.rows))

    def test_explicit_english_name_binds_the_ready_voice_and_shared_reply(self):
        sid=self.ready_guest()
        result=self.listen('alice_name','My name is Alice.',ms=1600)
        row=result['separated_transcripts'][0]
        self.assertEqual((row['speaker_id'],row['name'],row['verified']),(sid,'Alice',False))
        self.assertEqual(self.state().worlds.guests[sid].name,'Alice')
        self.assertEqual(next(row['name'] for row in self.state().voice_bank.view()
                              if row['speaker_id']==sid),'Alice')
        reply=self.respond('answer_alice')
        self.assertNotIn(QUESTIONS['en'],reply['say'])
        call=self.model.calls[-1]
        self.assertEqual((call['speaker']['speaker_id'],call['speaker']['declared_name']),(sid,'Alice'))
        self.assertEqual(call['speaker']['recognition'],'local_guest')
        self.assertEqual(call['speaker']['memory_scope'],'call/shared')
        self.assertEqual((call['history'],call['memories']),([],[]))
        heard=[row['text'] for row in call['shared'] if row['role']=='user']
        self.assertTrue(any('Luxembourg' in text for text in heard))
        self.assertIn('My name is Alice.',heard)
        self.assertEqual(self.state().identity,'guest')
        self.assert_private_closed()

    def test_ready_anonymous_voice_is_asked_once_after_topic_then_continues(self):
        sid=self.ready_guest()
        self.assertTrue(self.state().fil.context(),'The topic already exists before the name question.')
        first=self.ask_name(sid)
        self.assertEqual(self.model.calls,[],'The bounded name question needs no model request.')
        self.post('delivered',call_id=self.cid,segment_id=first['segment_id']).raise_for_status()
        result=self.listen('topic_three','The delivery date for the Luxembourg installation is Tuesday.',ms=1600)
        self.assertEqual(result['separated_transcripts'][0]['speaker_id'],sid)
        answer=self.respond('continue_topic')
        self.assertNotIn(QUESTIONS['en'],answer['say'])
        self.assertEqual(len(self.model.calls),1)
        self.assertTrue(any('Tuesday' in row['text'] for row in self.model.calls[-1]['shared']))
        self.assertTrue(self.state().naming._voices[sid].asked)
        self.assertEqual(self.state().worlds.active,sid)
        self.assert_private_closed()

    def test_short_bare_name_answers_the_delivered_question_without_owner_proof(self):
        sid=self.ready_guest();self.ask_name(sid)
        before=len(self.voices.samples)
        result=self.listen('short_john','John.',ms=500)
        self.assertEqual(len(self.voices.samples),before,'A half-second name is not a usable embedding.')
        self.assertEqual(self.state().worlds.guests[sid].name,'John')
        row=result['separated_transcripts'][0]
        self.assertEqual((row['speaker_id'],row['name'],row['verified']),(sid,'John',False))
        self.assertIsNone(self.state().name_target);self.assertFalse(self.state().asked_name)
        self.respond('answer_john')
        speaker=self.model.calls[-1]['speaker']
        self.assertEqual((speaker['speaker_id'],speaker['declared_name']),(sid,'John'))
        self.assertIsNone(speaker['verified_name'])
        self.assertEqual(speaker['memory_scope'],'call/shared')
        self.assert_private_closed()

    def test_clearly_different_voice_does_not_name_the_previous_target(self):
        sid=self.ready_guest();self.ask_name(sid)
        result=self.listen('foreign_john','John.',marker=3000,ms=1000)
        self.assertIsNone(self.state().worlds.guests[sid].name)
        row=result['separated_transcripts'][0]
        self.assertNotEqual(row['speaker_id'],sid)
        self.assertFalse(row['verified'])
        self.assertFalse(any(row.get('speaker_id')==sid and row.get('label')=='John'
                             for row in self.state().fil.context()))
        self.assert_private_closed()

    def test_reserved_but_unheard_question_cannot_bind_a_bare_short_name(self):
        sid=self.ready_guest();question=self.respond('unheard_name_question')
        self.assertEqual(question['say'],QUESTIONS['en'])
        self.assertFalse(self.state().naming._voices[sid].asked)
        result=self.listen('unprompted_short_name','John.',ms=500)
        self.assertIsNone(self.state().worlds.guests[sid].name)
        self.assertFalse(any(world.name=='John' for world in self.state().worlds.guests.values()),
                         'An unheard question cannot make a bare word an identity declaration.')
        self.assertFalse(result['separated_transcripts'][0]['verified'])
        self.assert_private_closed()

    def test_cancelled_question_and_late_ack_cannot_bind_a_bare_short_name(self):
        sid=self.ready_guest();question=self.respond('cancelled_name_question')
        self.post('interrupt',call_id=self.cid,turn_id='cancelled_name_question').raise_for_status()
        self.post('delivered',call_id=self.cid,segment_id=question['segment_id']).raise_for_status()
        self.assertFalse(self.state().naming._voices[sid].asked)
        result=self.listen('short_name_after_cancel','John.',ms=500)
        self.assertIsNone(self.state().worlds.guests[sid].name)
        self.assertFalse(any(world.name=='John' for world in self.state().worlds.guests.values()))
        self.assertFalse(result['separated_transcripts'][0]['verified'])
        self.assert_private_closed()

    def test_expected_owner_name_is_only_a_guest_name_without_voice_proof(self):
        sid=self.ready_guest();self.ask_name(sid);expected=self.state().contact
        result=self.listen('short_owner_name',expected+'.',ms=500)
        self.assertEqual(self.state().worlds.guests[sid].name,expected)
        self.assertEqual(result['identity'],'guest')
        self.assertFalse(result['separated_transcripts'][0]['verified'])
        self.respond('answer_expected_name')
        speaker=self.model.calls[-1]['speaker']
        self.assertEqual(speaker['declared_name'],expected)
        self.assertIsNone(speaker['verified_name'])
        self.assertEqual(speaker['memory_scope'],'call/shared')
        self.assert_private_closed()

    def test_uncertain_capture_does_not_present_the_previous_quoted_guest_as_current(self):
        sid=self.ready_guest()
        self.listen('alice_before_uncertain','My name is Alice.',ms=1600)
        self.assertEqual(self.state().worlds.guests[sid].name,'Alice')
        self.provider.mode='uncertain'
        uncertain=self.listen('unattributed_audio','I am listening.',ms=1000)
        self.assertEqual(uncertain['separated_transcripts'],[])
        self.assertIsNone(self.state().worlds.active)
        reply=self.respond('reply_after_uncertain')
        generated=self.model.calls[-1]
        speaker=generated['speaker']
        self.assertIsNone(reply['speaker_id'])
        self.assertIsNone(reply['speaker_name'])
        self.assertEqual(reply['recognition'],'unassigned')
        self.assertEqual(speaker['speaker_id'],'unknown')
        self.assertIsNone(speaker['declared_name'])
        self.assertIsNone(speaker['verified_name'])
        self.assertIsNone(generated['opts'].get('name'))
        self.assertEqual(generated['memories'],[])
        self.assertTrue(any(row['speaker_id']==sid and row['label']=='Alice'
                            for row in generated['shared']),
                        'Past attributed words remain quoted context, without naming the current unknown speaker.')
        self.assert_private_closed()


if __name__=='__main__':unittest.main()
