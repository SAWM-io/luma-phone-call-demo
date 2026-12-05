"""Late labels require exact native audio proof, never neighbouring speech or a name guess."""
import asyncio
import base64
import os
from pathlib import Path
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from serveur import create_app
from contexte_appel import FilAppel
from modele import ErreurGeneration
from temps_reel import CALL_CONTEXT
from test_serveur import Memory, Flash, NoContinuity


class DelayedMemory(Memory):
    def __init__(self):
        super().__init__()
        self.profile='owner'
        self.gated=True
        self.ignore_cancel=False
        self.entered=threading.Event()
        self.release_voice=threading.Event()
        self.completed=threading.Event()

    async def identify(self, audio):
        self.compares.append(len(audio))
        decision=self.accept
        if self.gated:
            self.entered.set()
            try:
                while not self.release_voice.is_set():await asyncio.sleep(.002)
            except asyncio.CancelledError:
                if not self.ignore_cancel:raise
                while not self.release_voice.is_set():await asyncio.sleep(.002)
        self.completed.set()
        return decision


class CaptureFlash(Flash):
    def __init__(self):
        super().__init__();self.live=[]
    async def expression(self,*args,**kwargs):
        self.live.append(list(CALL_CONTEXT.get()))
        return await super().expression(*args,**kwargs)


class SilentVoice:
    async def prechauffer(self):pass
    async def close(self):pass
    def status(self):return {'ok':True,'provider':'test','streaming':False}


class ProgressiveSpeakers(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'LUMA_VOICE_DEADLINE':'.1','SAWM_APPEL_CONTACT':''})
        env.start();self.addCleanup(env.stop)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.mem=DelayedMemory();self.flash=CaptureFlash()
        app=create_app(self.root,self.mem,self.flash,continuity=NoContinuity(),voice=SilentVoice())
        self.client=TestClient(app,base_url='http://127.0.0.1:8791')
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        # Always release a blocked synthetic comparison before lifespan cleanup.
        self.addCleanup(self.mem.release_voice.set)
        self.cid=self.post('start').json()['call_id']
        self.post('answer',call_id=self.cid,consent=False).raise_for_status()

    def post(self,path,**body):
        return self.client.post('/api/'+path,json=body,headers={'X-Appel-Local':'1'})

    def turn(self,text,tid='late',ms=3600):
        self.flash.words=text
        pcm=struct.pack('<h',1000)*(16*ms)
        r=self.post('dialogue',call_id=self.cid,turn_id=tid,audio=base64.b64encode(pcm).decode())
        r.raise_for_status();return r.json()

    def inspect(self):return self.client.get('/api/supervision').json()

    def finish_native(self):
        self.mem.release_voice.set()
        self.assertTrue(self.mem.completed.wait(1),'synthetic native comparison did not finish')
        for _ in range(100):
            result=self.inspect()
            if not result['voice_tracking'].get('native_pending'):return result
            time.sleep(.005)
        self.fail('native receipt remained pending')

    def test_exact_late_receipt_relabels_old_speech_without_changing_current_scope(self):
        r=self.turn('Je poursuis cet échange sur un atelier.')
        self.assertNotEqual(r['identity'],'owner')
        self.assertEqual(r['memory_write'],'temporary')
        before=self.inspect()['call']
        result=self.finish_native()
        self.assertEqual(result['call']['identity'],before['identity'])
        self.assertEqual(result['call']['speaker_id'],before['speaker_id'])
        self.assertEqual(result['speaker_updates'],[{
            'turn_id':'late','speaker_id':'owner','name':'Camille',
            'verified':True,'source':'native_full_utterance'}])
        self.assertEqual(self.mem.writes,[])
        self.assertEqual(self.mem.reads,[])
        self.turn('Je suis Alice, je continue cet atelier.',tid='guest',ms=1800)
        earlier=next(x for x in self.flash.live[-1] if x['turn_id']=='late')
        self.assertEqual(earlier['speaker_id'],'owner')
        self.assertEqual(earlier['label'],'Camille')
        self.assertTrue(earlier['verified'])
        self.assertEqual(earlier['text'],'Je poursuis cet échange sur un atelier.')
        self.assertFalse(self.flash.sent[-1][2])
        self.assertEqual(self.mem.writes,[])

    def test_declared_guest_is_not_relabelled_by_a_late_owner_match(self):
        r=self.turn('Je m’appelle Alice, je prends le relais.')
        self.assertEqual(r['identity'],'guest');self.assertEqual(r['speaker_name'],'Alice')
        result=self.finish_native()
        self.assertEqual(result['speaker_updates'],[])
        self.assertEqual(result['call']['identity'],'guest')
        self.turn('Je poursuis cet atelier.',tid='followup',ms=1800)
        earlier=next(x for x in self.flash.live[-1] if x['turn_id']=='late')
        self.assertEqual(earlier['label'],'Alice');self.assertFalse(earlier['verified'])
        self.assertEqual(self.mem.writes,[])

    def test_early_native_receipt_waits_for_the_final_identity_declaration(self):
        # A positive 3-second streaming receipt arrives while HTTP is waiting
        # for the final words. Those words then explicitly declare another name.
        final_text='Je m’appelle Alice, je prends le relais.'
        final_released=threading.Event()
        self.addCleanup(final_released.set)
        results=[];failures=[];worker=None
        async def hold_fallback(_):
            while not final_released.is_set():await asyncio.sleep(.002)
            return final_text
        class PendingSTT:
            def __init__(self,callback):pass
            async def start(self):pass
            async def feed(self,data):await asyncio.sleep(0)
            async def finish(self):
                final_released.set()
                return final_text
            async def close(self):pass
        pcm=struct.pack('<h',1000)*48000
        def finish_http():
            try:
                results.append(self.post('dialogue',call_id=self.cid,turn_id='early',
                                         audio=base64.b64encode(pcm).decode()))
            except BaseException as exc:failures.append(exc)
        with patch('serveur.TranscriptionFlux',PendingSTT),patch.object(self.flash,'transcribe',side_effect=hold_fallback):
            try:
                with self.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
                         headers={'Origin':'http://127.0.0.1:8791'}) as ws:
                    ws.send_json({'call_id':self.cid,'turn_id':'early'})
                    ws.send_bytes(pcm[:48000]);ws.send_bytes(pcm[48000:])
                    self.assertTrue(self.mem.entered.wait(1),'streaming native comparison did not start')
                    worker=threading.Thread(target=finish_http);worker.start()
                    for _ in range(100):
                        if self.inspect()['call']['phase']=='transcription':break
                        time.sleep(.005)
                    else:self.fail('HTTP never reached its final-transcript wait')
                    interim=self.finish_native()
                    self.assertEqual(interim['call']['phase'],'transcription')
                    self.assertEqual(interim['call']['identity'],'pending')
                    self.assertEqual(interim['call_context']['user_events'],0)
                    self.assertEqual(interim['speaker_updates'],[])
                    self.assertTrue(any(x['type']=='speaker.native_receipt' for x in interim['events']))
                    self.assertFalse(self.flash.sent or self.mem.reads or self.mem.writes)
                    ws.send_json({'type':'end'})
                    try:
                        while True:ws.receive_json()
                    except WebSocketDisconnect:pass
                worker.join(2)
                self.assertFalse(worker.is_alive(),'HTTP did not finish after final transcription')
                self.assertEqual(failures,[])
                self.assertEqual(len(results),1);results[0].raise_for_status()
                result=results[0].json()
                self.assertEqual(result['identity'],'guest');self.assertEqual(result['speaker_name'],'Alice')
                self.assertEqual(self.inspect()['speaker_updates'],[])
                self.assertEqual(self.mem.compares,[96000])
                self.assertEqual(result['memory_write'],'temporary')
                self.assertFalse(self.mem.reads or self.mem.writes)
            finally:
                final_released.set();self.mem.release_voice.set()
                if worker is not None:worker.join(2)
        self.turn('Je continue sur cet atelier.',tid='early_followup',ms=1800)
        earlier=next(x for x in self.flash.live[-1] if x['turn_id']=='early')
        self.assertEqual(earlier['label'],'Alice');self.assertFalse(earlier['verified'])
        self.assertFalse(self.flash.sent[-1][2])
        self.assertFalse(self.mem.reads or self.mem.writes)

    def test_native_prefix_does_not_identify_a_longer_final_utterance(self):
        # Native verification accepts at most the first 12 seconds. The final
        # 13-second transcription cannot receive a whole-utterance label from it.
        r=self.turn('Je poursuis cet échange sur un atelier.',ms=13000)
        self.assertNotEqual(r['identity'],'owner')
        result=self.finish_native()
        self.assertEqual(self.mem.compares,[384000])
        self.assertEqual(result['speaker_updates'],[])
        self.assertEqual(result['call']['identity'],r['identity'])
        self.assertEqual(self.mem.writes,[])

    def test_failed_generation_binds_original_audio_before_an_uncached_retry(self):
        # A failed model response leaves the original heard row in shared
        # context, but no cached response. Its turn ID must stay bound to it.
        self.mem.accept=False
        original=struct.pack('<h',1000)*57600
        changed=struct.pack('<h',2000)*57600
        self.flash.words='Je poursuis cet échange sur un atelier.'
        with patch.object(self.flash,'expression',side_effect=ErreurGeneration('Panne synthétique')):
            failed=self.post('dialogue',call_id=self.cid,turn_id='retry',
                             audio=base64.b64encode(original).decode())
        self.assertEqual(failed.status_code,503)
        before=self.inspect()
        self.assertEqual(before['call_context']['user_events'],1)
        self.assertEqual(self.mem.compares,[len(original)])
        self.mem.accept=True
        with patch.object(self.flash,'transcribe',wraps=self.flash.transcribe) as stt,\
                patch.object(self.flash,'expression',wraps=self.flash.expression) as llm:
            rejected=self.post('dialogue',call_id=self.cid,turn_id='retry',
                               audio=base64.b64encode(changed).decode())
            self.assertEqual(rejected.status_code,409)
            stt.assert_not_called();llm.assert_not_called()
        after=self.finish_native()
        self.assertEqual(after['call_context']['user_events'],1)
        self.assertEqual(after['speaker_updates'],[])
        self.assertEqual(after['call']['identity'],before['call']['identity'])
        self.assertEqual(after['call']['speaker_id'],before['call']['speaker_id'])
        self.assertEqual(self.mem.compares,[len(original)])
        self.assertFalse(self.mem.reads or self.mem.writes)
        self.mem.accept=False
        retry=self.post('dialogue',call_id=self.cid,turn_id='retry',
                        audio=base64.b64encode(original).decode())
        retry.raise_for_status()
        self.assertEqual(self.inspect()['call_context']['user_events'],1)
        self.turn('Je continue sur cet atelier.',tid='after_retry',ms=1800)
        earlier=[x for x in self.flash.live[-1] if x['turn_id']=='retry']
        self.assertEqual(len(earlier),1)
        self.assertEqual(earlier[0]['text'],'Je poursuis cet échange sur un atelier.')
        self.assertFalse(earlier[0]['verified'])
        self.assertFalse(self.mem.reads or self.mem.writes)

    def test_audio_binding_survives_shared_event_trimming_and_refuses_capacity(self):
        shared=FilAppel(max_events=1,max_turns=2)
        self.assertTrue(shared.bind_audio('first','original-digest'))
        self.assertTrue(shared.user('first','unknown','Voix non attribuée','Première parole.'))
        self.assertTrue(shared.bind_audio('second','second-digest'))
        self.assertTrue(shared.user('second','unknown','Voix non attribuée','Nouvelle parole.'))
        self.assertEqual([x['turn_id'] for x in shared.context()],['second'])
        self.assertFalse(shared.bind_audio('first','replacement-digest'))
        self.assertTrue(shared.bind_audio('first','original-digest'))
        self.assertFalse(shared.bind_audio('third','new-digest'))
        self.assertFalse(shared.bind_audio('first','replacement-digest'))

    def test_late_old_call_receipt_cannot_relabel_a_new_calls_same_turn_id(self):
        self.mem.ignore_cancel=True
        self.turn('Ancienne parole synthétique à ne pas attribuer au nouvel appel.')
        self.post('hangup',call_id=self.cid,callback=False).raise_for_status()
        self.assertEqual(self.inspect()['call_context']['events'],0)
        old=self.cid
        self.mem.accept=False;self.mem.gated=False
        self.cid=self.post('start').json()['call_id'];self.assertNotEqual(self.cid,old)
        self.post('answer',call_id=self.cid,consent=False).raise_for_status()
        self.turn('Une nouvelle voix pour un nouvel appel.',tid='late')
        self.mem.release_voice.set()
        self.client.portal.call(asyncio.sleep,.02)
        result=self.inspect()
        self.assertEqual(result['speaker_updates'],[])
        self.assertNotEqual(result['call']['identity'],'owner')
        self.assertEqual(self.mem.writes,[])


if __name__=='__main__':unittest.main()
