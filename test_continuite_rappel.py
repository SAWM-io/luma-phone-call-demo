"""Explicit callback continuity keeps heard context, never voice authorization."""
import asyncio
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import test_memoire_appel_serveur as controller
import test_overlap_dialogue as fixture
from serveur import Call,create_app,shared_continuation,restore_shared_thread
from temps_reel import CALL_LANGUAGE


class CallbackContinuity(unittest.TestCase):
    setUp=controller.CallMemoryController.setUp
    open_app=controller.CallMemoryController.open_app
    post=controller.CallMemoryController.post
    new_call=controller.CallMemoryController.new_call
    turn=controller.CallMemoryController.turn
    known_owner=controller.CallMemoryController.known_owner
    listen=controller.CallMemoryController.listen
    respond=controller.CallMemoryController.respond
    settle=controller.CallMemoryController.settle

    def callback(self):
        response=self.post('hangup',call_id=self.cid,callback=True)
        response.raise_for_status();self.assertTrue(response.json()['callback'])
        started=self.post('start');started.raise_for_status();details=started.json()
        self.cid=details['call_id']
        self.post('answer',call_id=self.cid,consent=True).raise_for_status()
        return details

    def test_explicit_callback_preserves_quotes_but_renews_call_and_native_scope(self):
        self.listen('reused_turn');reply=self.respond('reply')
        self.post('delivered',call_id=self.cid,segment_id=reply['segment_id']).raise_for_status()
        original=self.cid;before=len(self.shared.rows);sequence=max(row['sequence'] for _,row in self.shared.rows)
        details=self.callback()
        self.assertNotEqual(self.cid,original);self.assertEqual(details['conversation_id'],original)
        self.assertTrue(details['shared_continuation'])
        report=self.client.get('/api/supervision').json()
        self.assertEqual(report['call_context']['user_events'],1);self.assertEqual(report['call_context']['played_events'],1)
        self.assertEqual(report['call_context']['pending_segments'],0)
        self.assertTrue(report['call_memory']['known']);self.assertEqual(report['call_memory']['queued'],before)
        self.assertEqual(report['call']['identity'],'pending');self.assertEqual(report['call']['speakers'],[])
        self.assertEqual(report['live_speakers']['participants'],[])
        self.assertEqual(len(self.shared.rows),before)
        # A frontend turn counter restarted at the same value still records a new input.
        self.listen('reused_turn');self.assertEqual(len(self.shared.rows),before+1)
        self.assertEqual(self.shared.rows[-1][0],original)
        self.assertGreater(self.shared.rows[-1][1]['sequence'],sequence)
        self.assertNotEqual(self.shared.rows[0][1]['turn_id'],self.shared.rows[-1][1]['turn_id'])
        self.settle();self.assertTrue(self.shared.reads)
        self.assertEqual({row[0] for row in self.shared.reads},{original})
        forgotten=self.post('forget').json()
        self.assertEqual(forgotten['call_memory']['requested'],1);self.assertEqual(self.shared.forgotten,[original])

    def test_unplayed_and_old_played_tokens_never_authorize_new_callback_speech(self):
        self.listen('heard')
        played=self.respond('played');pending=self.respond('not_played')
        self.post('delivered',call_id=self.cid,segment_id=played['segment_id']).raise_for_status()
        self.callback();before=len(self.shared.rows)
        for token in (played['segment_id'],pending['segment_id']):
            result=self.post('delivered',call_id=self.cid,segment_id=token)
            result.raise_for_status();self.assertFalse(result.json()['ok'])
        report=self.client.get('/api/supervision').json()
        self.assertEqual(report['call_context']['played_events'],1)
        self.assertEqual(report['call_context']['pending_segments'],0)
        self.assertEqual(len(self.shared.rows),before)

    def test_shared_quotes_remain_immediate_when_callback_native_reload_is_slow(self):
        self.listen('heard');self.shared.release.clear()
        self.callback();self.assertTrue(self.shared.read_started.wait(1))
        self.respond('resume_without_waiting')
        call=self.model.calls[-1]
        self.assertFalse(self.shared.release.is_set());self.assertTrue(call['threads'])
        self.assertEqual(call['evidence'],[]);self.assertEqual((call['history'],call['memories']),([],[]))
        self.shared.release.set();self.settle();self.respond('native_now_ready')
        self.assertEqual(self.model.calls[-1]['evidence'][0]['origin'],'basira_call')

    def test_callback_after_owner_does_not_authorize_guest_or_short_owner_voice(self):
        async def native_identify(pcm):
            self.mem.compares.append(len(pcm));return struct.unpack('<h',pcm[:2])[0]==1000
        with patch.object(self.mem,'identify',side_effect=native_identify):
            self.known_owner();self.settle()
            old_reads=len(self.mem.reads);old_checks=len(self.mem.compares)
            self.callback();self.respond('shared_recap')
            self.assertEqual((self.model.calls[-1]['history'],self.model.calls[-1]['memories']),([],[]))
            self.assertIsNone(self.model.calls[-1]['speaker']['verified_name'])
            self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(self.model.calls[-1]))
            self.model.words[3000]='Je reprends la suite de cette conversation.'
            unknown=self.turn(fixture.audio(3000,1400))
            self.assertNotEqual(unknown['identity'],'owner')
            self.assertEqual(len(self.mem.reads),old_reads);self.assertEqual(len(self.mem.compares),old_checks)
            short=self.turn(fixture.audio(1000,1200))
            self.assertNotEqual(short['identity'],'owner');self.assertEqual(len(self.mem.reads),old_reads)
            # The first accumulated native take includes the earlier unknown
            # voice and correctly fails. A fresh complete owner take must pass.
            mixed=self.turn(fixture.audio(1000,3600))
            self.assertNotEqual(mixed['identity'],'owner');self.assertEqual(len(self.mem.reads),old_reads)
            owner=self.turn(fixture.audio(1000,3600))
            self.assertEqual(owner['identity'],'owner');self.assertGreater(len(self.mem.compares),old_checks)

    def test_language_preference_survives_only_explicit_callback(self):
        self.model.words[2000]="Je préfère qu'on parle anglais."
        self.listen('english');self.callback()
        report=self.client.get('/api/supervision').json()
        self.assertEqual((report['call']['language'],report['call']['language_source']),('en','live_utterance'))
        languages=[];original=self.model.expression
        async def capture(*args,**kwargs):
            languages.append(CALL_LANGUAGE.get());return await original(*args,**kwargs)
        with patch.object(self.model,'expression',side_effect=capture):self.respond('keep_english')
        self.assertEqual(languages,['en'])
        self.post('hangup',call_id=self.cid,callback=False);self.new_call()
        self.assertEqual(self.client.get('/api/supervision').json()['call']['language'],'fr')

    def test_normal_new_call_does_not_resume_from_enrolled_flag_or_arbitrary_input(self):
        self.listen('old');original=self.cid
        self.assertFalse(self.post('hangup',call_id='unrelated',callback=True).json()['callback'])
        started=self.post('start',conversation_id=original,callback=True).json();self.cid=started['call_id']
        self.assertTrue(started['reprise']);self.assertFalse(started['shared_continuation'])
        self.assertEqual(started['conversation_id'],self.cid)
        self.assertEqual(self.client.get('/api/supervision').json()['call_threads'],[])

    def test_invalid_hangup_cannot_cancel_pending_callback_but_valid_permanent_hangup_can(self):
        self.listen('old');original=self.cid
        self.post('hangup',call_id=original,callback=True)
        self.assertFalse(self.post('hangup',call_id='unrelated',callback=False).json()['callback'])
        self.new_call();report=self.client.get('/api/supervision').json()
        self.assertTrue(report['call']['shared_continuation']);self.assertEqual(report['call']['conversation_id'],original)
        self.post('hangup',call_id=self.cid,callback=True)
        self.post('hangup',call_id=self.cid,callback=False)
        self.new_call();self.assertEqual(self.client.get('/api/supervision').json()['call_threads'],[])

    def test_forget_clears_the_only_pending_callback(self):
        self.listen('old');self.post('hangup',call_id=self.cid,callback=True)
        self.post('forget').raise_for_status();self.new_call()
        report=self.client.get('/api/supervision').json()
        self.assertFalse(report['call']['shared_continuation']);self.assertEqual(report['call_threads'],[])

    def test_fresh_application_cannot_resume_previous_process_callback_from_registry(self):
        self.listen('old');self.post('hangup',call_id=self.cid,callback=True)
        app=create_app(self.root,self.mem,controller.ThreadModel([]),continuity=fixture.NoContinuity(),
                       voice=fixture.SilentVoice(),overlap=fixture.FakeOverlap([]),call_memory=controller.SharedMemory())
        with TestClient(app,base_url='http://127.0.0.1:8791') as client:
            started=client.post('/api/start',json={},headers={'X-Appel-Local':'1'}).json()
            self.assertFalse(started['shared_continuation'])
            self.assertEqual(client.get('/api/supervision').json()['call_threads'],[])

    def test_continuation_snapshot_contains_finalized_bounded_quotes_only(self):
        call=Call();call.profile='PRIVATE_PROFILE_SENTINEL';call.current=[{'content':'PRIVATE_HISTORY_SENTINEL'}]
        call.sample.extend(b'PRIVATE_PCM_SENTINEL')
        for index in range(300):
            call.fil.user(str(index),'speaker_live_'+str(index%9),'Invité','Une parole entendue. '*100)
        pending=call.fil.propose('pending','UNE_REPONSE_GENERÉE_NON_JOUÉE')
        record=shared_continuation(call);restored=restore_shared_thread(record)
        self.assertLessEqual(len(record.rows),264)
        self.assertLessEqual(sum(len(row['text']) for row in record.rows),84000)
        data=json.dumps(record.__dict__,ensure_ascii=False)
        for sentinel in ('PRIVATE_PROFILE_SENTINEL','PRIVATE_HISTORY_SENTINEL','PRIVATE_PCM_SENTINEL','UNE_REPONSE_GENERÉE_NON_JOUÉE'):
            self.assertNotIn(sentinel,data)
        self.assertNotIn(pending,data);self.assertFalse(restored.delivered(pending))
        self.assertEqual(restored.snapshot()['pending_segments'],0)


if __name__=='__main__':unittest.main()
