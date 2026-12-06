"""Adaptive WS cost hints with fake audio services and no physical microphone.

Every detection still precedes embedding. Preview recall is speculative and must
never become identity authority or survive a mixed/handoff take.
"""
import asyncio
import base64
import inspect
import unittest
from unittest.mock import patch

import test_memoire_appel_serveur as controller
import test_overlap_dialogue as fixture
from interlocuteurs import Monde


class PartialASR:
    text='Quelle alimentation électrique utilise le compresseur industriel ?'
    def __init__(self,callback):self.callback=callback
    async def start(self):pass
    async def feed(self,data):await self.callback(self.text,False)
    async def finish(self):return self.text
    async def close(self):pass


class AdaptiveSentinel(unittest.TestCase):
    setUp=controller.CallMemoryController.setUp
    open_app=controller.CallMemoryController.open_app
    post=controller.CallMemoryController.post
    new_call=controller.CallMemoryController.new_call
    turn=controller.CallMemoryController.turn
    known_owner=controller.CallMemoryController.known_owner

    def state(self):
        route=next(route for route in self.client.app.routes if route.path=='/api/start')
        return inspect.getclosurevars(route.endpoint).nonlocals['call']

    def ready_owner(self):
        self.known_owner()
        def clear_cache():
            c=self.state();c.personal_cache.clear();c.recall_context=None;c.recall_context_at=0
            c.resume_read=None;c.personal_error_at=0
        self.client.portal.call(clear_cache)
        self.assertEqual(self.state().monitor.snapshot()['mode'],'single')
        self.model.calls.clear();self.model.transcribed.clear();self.provider.calls.clear();self.events.clear()
        self.mem.started.clear();self.mem.finished.clear()

    def websocket(self):
        return self.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
            headers={'Origin':'http://127.0.0.1:8791'})

    def progress(self,ws):
        while True:
            item=ws.receive_json()
            if item.get('type')=='speaker_progress':return item['items']

    def test_one_second_same_owner_detects_without_separator_learning_or_native_check_and_prefetches(self):
        self.ready_owner();tid='single_sentinel'
        before=(len(self.mem.compares),len(self.mem.adds),len(self.mem.writes))
        bank=self.client.portal.call(lambda:self.state().voice_bank.view())
        self.mem.pause=True;self.mem.release.clear();self.addCleanup(self.mem.release.set)
        with patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid});raw=fixture.audio(1000,1000)
                ws.send_bytes(raw);progress=self.progress(ws)
                self.assertEqual(self.provider.calls,[(raw,False)])
                self.assertEqual(self.events[:2],['analyse','embed:1000'])
                self.assertEqual((self.model.transcribed,self.model.calls),([],[]))
                self.assertEqual((len(self.mem.compares),len(self.mem.adds),len(self.mem.writes)),before)
                self.assertEqual(self.client.portal.call(lambda:self.state().voice_bank.view()),bank)
                self.assertEqual(progress[0]['candidate_id'],'owner');self.assertFalse(progress[0]['ready'])
                self.assertTrue(self.mem.started.wait(1),'Clean voice and live words should start recall before final ASR.')
                self.assertFalse(self.mem.finished.is_set())
                self.assertTrue(self.state().safe_owner_preview[tid]['clean'])
                self.assertFalse(self.state().monitor.snapshot()['private_authorized'])
                self.mem.release.set();self.assertTrue(self.mem.finished.wait(1));ws.send_json({'type':'end'})

    def test_overlap_escalates_detection_then_separation_and_later_clean_tail_cannot_restore_private_preview(self):
        self.ready_owner();tid='single_then_mixed';owner=fixture.audio(1000,1000)
        mixed=fixture.audio(4000,1000);tail=fixture.audio(1000,1000)
        before=(len(self.mem.compares),len(self.mem.adds),len(self.mem.writes))
        with patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid});ws.send_bytes(owner);self.progress(ws)
                self.assertIn(tid,self.state().safe_owner_preview)
                self.provider.mode='overlap';ws.send_bytes(mixed);self.progress(ws)
                self.assertEqual([separate for _,separate in self.provider.calls],[False,False,True])
                state=self.state();self.assertTrue(state.live_sessions[tid]['had_overlap'])
                self.assertEqual(state.monitor.snapshot()['mode'],'multiple')
                self.assertNotIn(tid,state.safe_owner_preview)
                self.assertNotIn(4000,self.voices.samples)
                self.assertEqual((self.model.transcribed,self.model.calls),([],[]))
                self.provider.mode='clean';ws.send_bytes(tail);self.progress(ws)
                self.assertNotIn(tid,self.state().safe_owner_preview,
                                 'A clean tail cannot erase positive overlap earlier in this same take.')
                ws.send_json({'type':'end'})
        full=owner+mixed+tail
        self.model.words[1000]='Nous poursuivons les propositions dans cet appel.'
        result=self.post('listen',call_id=self.cid,turn_id=tid,audio=base64.b64encode(full).decode())
        result.raise_for_status();rows=result.json()['separated_transcripts']
        self.assertTrue(rows);self.assertTrue(all(not row['verified'] for row in rows))
        self.assertEqual(self.state().owner_capture_proof,{})
        self.assertEqual((len(self.mem.compares),len(self.mem.adds),len(self.mem.writes)),before)
        self.assertEqual(self.model.calls,[])

    def test_current_owner_handoff_enters_switching_before_a_different_voice_and_next_scan_ranks_all(self):
        self.ready_owner();self.model.words[1000]='Je te passe Julie pour continuer notre échange.'
        result=self.turn(fixture.audio(1000,1400))
        self.assertEqual(result['identity'],'owner')
        plan=self.state().monitor.plan(self.cid,'owner')
        self.assertEqual(plan['mode'],'switching');self.assertTrue(plan['compare_all'])
        self.assertFalse(plan['private_authorized']);self.assertEqual(self.state().worlds.guests,{})
        self.assertEqual(self.state().safe_owner_preview,{})
        self.provider.calls.clear();self.model.calls.clear();self.model.transcribed.clear()
        with patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':'after_handoff'})
                ws.send_bytes(fixture.audio(1000,1000));self.progress(ws)
                self.assertEqual([separate for _,separate in self.provider.calls],[True])
                self.assertEqual(self.state().monitor.snapshot()['mode'],'switching')
                self.assertEqual((self.model.transcribed,self.model.calls),([],[]))
                ws.send_json({'type':'end'})

    def test_live_handoff_partial_cannot_recreate_owner_preview_from_its_same_frame_scan(self):
        self.ready_owner();tid='live_announced_handoff';reads=len(self.mem.reads)
        with patch('serveur.TranscriptionFlux',PartialASR),patch.object(PartialASR,'text','Je te passe Julie maintenant.'):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid});ws.send_bytes(fixture.audio(1000,1000))
                self.progress(ws);state=self.state()
                self.assertEqual(state.monitor.snapshot()['mode'],'switching')
                self.assertTrue(state.monitor.snapshot()['compare_all'])
                self.assertNotIn(tid,state.safe_owner_preview)
                self.assertEqual(len(self.mem.reads),reads)
                self.assertEqual((self.model.transcribed,self.model.calls),([],[]))
                ws.send_json({'type':'end'})

    def test_sudden_sequential_guest_voice_blocks_owner_capture_even_after_an_owner_tail(self):
        self.ready_owner();tid='sequential_voice_change'
        def add_guest():
            vector=(0.,1.,0.)+(0.,)*253
            self.state().worlds.guests['speaker_known']=Monde('speaker_known',name='Guest',anchor=vector,anchors=[vector])
        self.client.portal.call(add_guest)
        chunks=[fixture.audio(1000,1000),fixture.audio(2000,1000),fixture.audio(1000,1000)]
        with patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid})
                for chunk in chunks:ws.send_bytes(chunk);self.progress(ws)
                self.assertTrue(self.state().live_sessions[tid]['had_voice_change'])
                self.assertNotIn(tid,self.state().safe_owner_preview)
                ws.send_json({'type':'end'})
        result=self.post('listen',call_id=self.cid,turn_id=tid,audio=base64.b64encode(b''.join(chunks)).decode())
        result.raise_for_status()
        self.assertTrue(all(not row['verified'] for row in result.json()['separated_transcripts']))
        self.assertEqual(self.state().owner_capture_proof,{})

    def test_first_single_owner_windows_do_not_create_a_competing_guest_before_full_proof(self):
        self.provider.mode='clean';self.mem.accept=True;tid='initial_single_owner'
        raw=fixture.audio(1000,3000)
        with patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid})
                for start in range(0,len(raw),32000):
                    ws.send_bytes(raw[start:start+32000]);self.progress(ws)
                self.assertEqual(self.state().worlds.guests,{})
                ws.send_json({'type':'end'})
        result=self.post('listen',call_id=self.cid,turn_id=tid,audio=base64.b64encode(raw).decode())
        result.raise_for_status();self.client.portal.call(asyncio.sleep,.03)
        self.assertTrue(result.json()['separated_transcripts'][0]['verified'])
        self.assertEqual(self.mem.compares,[len(raw)])
        self.assertEqual(self.state().worlds.guests,{})
        self.assertEqual(self.state().monitor.snapshot()['mode'],'single')

    def test_audio_capture_continues_when_an_earlier_take_finishes_owner_verification(self):
        self.ready_owner();tid='capture_during_verification'
        with patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid})
                ws.send_bytes(fixture.audio(1000,1000));self.progress(ws)
                self.client.portal.call(lambda:setattr(self.state(),'epoch',self.state().epoch+1))
                ws.send_bytes(fixture.audio(1000,1000));self.progress(ws)
                self.assertEqual(self.state().live_sessions[tid]['samples'],32000)
                self.assertEqual(self.model.calls,[])
                ws.send_json({'type':'end'})


if __name__=='__main__':unittest.main()
