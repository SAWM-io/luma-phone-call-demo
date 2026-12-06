"""Controller-level overlap safety using isolated synthetic PCM and fake backends.

No model download, physical microphone, TTS, Cloud Basira or paid generation.
Provider quality itself is tested separately; these tests cannot establish real
speech separation accuracy.
"""
import asyncio
import base64
import json
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from expression import Replique
from serveur import Journal, create_app
from temps_reel import CALL_CONTEXT, SPEAKER
from test_serveur import Memory, NoContinuity
from test_interlocuteurs import Voices


def audio(marker, ms=3600):
    return struct.pack('<h', marker) * (16 * ms)


class SilentVoice:
    async def prechauffer(self):pass
    async def close(self):pass


class FakeOverlap:
    def __init__(self, events):
        self.events=events;self.mode='overlap';self.ready=True;self.fail=False
        self.calls=[];self.override_tracks=None;self.track_markers=(1000,2000)
        self.gate=None;self.ignore_cancel=False;self.started=threading.Event()
        self.closed=False
    def available(self):return self.ready
    async def close(self):self.closed=True
    async def analyser(self, pcm, separate=False):
        self.events.append('analyse');self.calls.append((pcm,separate));self.started.set()
        if self.gate:
            try:
                while not self.gate.is_set():await asyncio.sleep(.005)
            except asyncio.CancelledError:
                if not self.ignore_cancel:raise
                while not self.gate.is_set():await asyncio.sleep(.005)
        if self.fail:raise RuntimeError('PRIVATE_BACKEND_ERROR_MUST_NOT_LEAK')
        tracks=self.override_tracks
        if tracks is None:tracks=[struct.pack('<h',n)*(len(pcm)//2) for n in self.track_markers]
        return {'status':self.mode,'speech_ms':len(pcm)/32,'overlap_ms':len(pcm)/64,
                'compute_ms':1,'tracks':tracks if self.mode=='overlap' and separate else []}


class AuditVoices(Voices):
    def __init__(self, events):self.events=events;self.samples=[]
    async def embed(self, pcm):
        marker=abs(struct.unpack('<h',pcm[:2])[0]);self.samples.append(marker)
        self.events.append('embed:'+str(marker))
        # A second distinct separated stream can resemble the owner, but it
        # must never receive the owner's authority or duplicate identity label.
        if marker==1100:pcm=audio(1000,len(pcm)//32)
        return await super().embed(pcm)


class AuditModel:
    def __init__(self, events):
        self.events=events;self.transcribed=[];self.calls=[];self.fail_marker=None;self.barrier=False
        self.words={1000:'Je reprends mon dossier de renouvellement.',
                    2000:'Je propose une autre étape de travail.',1100:'Une deuxième intervention distincte.'}
    async def readiness(self):return {'ok':True}
    async def transcribe(self, pcm):
        marker=abs(struct.unpack('<h',pcm[:2])[0])
        self.events.append('stt:'+str(marker));self.transcribed.append(marker)
        if self.barrier:
            while len(self.transcribed)<2:await asyncio.sleep(.001)
        if marker==self.fail_marker:raise RuntimeError('STT_UNAVAILABLE')
        return self.words[marker]
    async def expression(self, history, text, memories, reprise, **opts):
        self.calls.append({'history':list(history),'text':text,'memories':list(memories),'opts':opts,
                           'speaker':dict(SPEAKER.get()),'shared':[dict(r) for r in CALL_CONTEXT.get()]})
        return Replique('Je reprends vos propositions dans le fil de cet appel.','pose')


class OverlapDialogue(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='luma-overlap-controller-');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.events=[]
        self.mem=Memory();self.mem.profile='owner'
        self.mem.excerpt='PRIVATE_OWNER_FIXTURE : information historique privée.'
        self.model=AuditModel(self.events);self.voices=AuditVoices(self.events);self.provider=FakeOverlap(self.events)
        self.journal=Journal(self.root)
        self.client=TestClient(create_app(self.root,self.mem,self.model,continuity=self.voices,
                                          voice=SilentVoice(),overlap=self.provider),base_url='http://127.0.0.1:8791')
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.serial=0;self.new_call()
    def post(self,path,**body):
        return self.client.post('/api/'+path,json=body,headers={'X-Appel-Local':'1'})
    def new_call(self):
        self.cid=self.post('start').json()['call_id']
        self.post('answer',call_id=self.cid,consent=True).raise_for_status()
    def turn(self,pcm=None,stream=False,tid=None):
        self.serial+=1;self.last_tid=tid or str(self.serial)
        result=self.post('dialogue/stream' if stream else 'dialogue',call_id=self.cid,
                         turn_id=self.last_tid,audio=base64.b64encode(pcm or audio(4000)).decode())
        result.raise_for_status()
        if stream:
            self.sse=[json.loads(line[6:]) for line in result.text.splitlines() if line.startswith('data: ')]
            return next(row for row in self.sse if row['type']=='result')
        return result.json()
    def known_owner(self):
        self.provider.mode='clean'
        self.assertEqual(self.turn(audio(1000))['identity'],'owner')
        self.client.portal.call(asyncio.sleep,.02)
    def named_guest(self):
        self.provider.mode='clean';self.model.words[2000]='Je m’appelle ChatGPT, je prends le relais.'
        r=self.turn(audio(2000,1400));self.assertEqual(r['identity'],'guest')
        self.model.words[2000]='Je propose une autre étape de travail.'
        self.client.portal.call(asyncio.sleep,.02)
        return r

    def test_clean_raw_is_inspected_before_normal_asr_embedding_or_native_verification(self):
        self.provider.mode='clean'
        pcm=audio(1000,1600)+b'\0\0'*(1000*16)+audio(1000,1600)
        r=self.turn(pcm)
        self.assertEqual(self.provider.calls[0],(pcm,True))
        self.assertEqual(self.events[0],'analyse')
        self.assertEqual(r['identity'],'owner');self.assertTrue(self.mem.compares)

    def test_two_transcripts_are_concurrent_shared_only_and_do_not_train_or_access_memory(self):
        self.known_owner();guest=self.named_guest();self.provider.mode='overlap'
        before=(len(self.mem.compares),len(self.mem.reads),len(self.mem.writes),len(self.mem.adds))
        worlds=self.client.get('/api/supervision').json()['call']['speakers']
        self.model.transcribed.clear();self.model.calls.clear();self.model.barrier=True
        with patch('serveur.MondesAppel.bind_reference',side_effect=AssertionError('mixed audio cannot teach references')):
            r=self.turn(stream=True)
        self.assertEqual(self.model.transcribed,[1000,2000]);self.assertEqual(len(self.model.calls),1)
        self.assertNotIn(4000,self.voices.samples)
        self.assertEqual((len(self.mem.compares),len(self.mem.reads),len(self.mem.writes),len(self.mem.adds)),before)
        self.assertEqual(r['memory_write'],'temporary');self.assertEqual(r['speaker_state'],'uncertain')
        self.assertEqual(r['overlap']['track_count'],2)
        rows=r['separated_transcripts'];self.assertEqual(len(rows),2)
        self.assertEqual([x['name'] for x in rows],['Camille','ChatGPT'])
        self.assertTrue(all(not x['verified'] and x['recognition']=='separated_audio' for x in rows))
        self.assertTrue(all(x['speaker_id'] not in {'owner',guest['speaker_id']} for x in rows))
        self.assertTrue(any(x['type']=='separated_transcripts' and len(x['items'])==2 for x in self.sse))
        call=self.model.calls[0]
        self.assertEqual((call['history'],call['memories']),([],[]));self.assertTrue(call['opts']['guest'])
        self.assertIsNone(call['speaker']['verified_name']);self.assertEqual(call['speaker']['memory_scope'],'call/shared')
        shared=[x for x in call['shared'] if x['turn_id'] in {row['turn_id'] for row in rows}]
        self.assertEqual(len(shared),2)
        self.assertTrue(all(x['source']=='separated_audio' and not x['verified'] for x in shared))
        self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(call))
        for tid in [self.last_tid,*[x['turn_id'] for x in rows]]:
            self.assertEqual(self.journal.run('SELECT heard FROM turns WHERE call_id=? AND turn_id=?',(self.cid,tid)),[])
        after=self.client.get('/api/supervision').json()['call']['speakers']
        self.assertEqual([(x['speaker_id'],x.get('turns')) for x in worlds],[(x['speaker_id'],x.get('turns')) for x in after])
        self.assertTrue(r['segment_id'])
        self.assertTrue(self.post('delivered',call_id=self.cid,segment_id=r['segment_id']).json()['ok'])

    def test_mixed_first_call_cannot_enroll_a_profile(self):
        self.post('hangup',call_id=self.cid,callback=False);self.mem.profile='';self.new_call()
        r=self.turn();self.assertEqual(r['memory_write'],'temporary')
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes),([],[],[],[]))
        self.assertEqual(self.mem.profile,'')

    def test_uncertain_unavailable_and_provider_error_do_not_run_final_stt_or_native(self):
        for mode,failed in [('uncertain',False),('unavailable',False),('overlap',True)]:
            with self.subTest(mode=mode,failed=failed):
                self.provider.mode=mode;self.provider.fail=failed
                r=self.turn()
                self.assertEqual(r['memory_write'],'temporary')
                self.assertEqual(r['separated_transcripts'],[])
                self.assertNotIn('PRIVATE_BACKEND_ERROR_MUST_NOT_LEAK',json.dumps(r))
        self.assertEqual(self.model.transcribed,[]);self.assertEqual(self.model.calls,[])
        self.assertEqual(self.voices.samples,[])
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes),([],[],[],[]))

    def test_over_twelve_seconds_is_rejected_without_truncating_or_analysing(self):
        r=self.turn(audio(4000,13000))
        self.assertEqual(self.provider.calls,[])
        self.assertEqual(r['overlap']['duration_ms'],13000)
        self.assertEqual(r['overlap']['status'],'uncertain')
        self.assertEqual((self.model.transcribed,self.voices.samples,self.mem.compares,self.mem.adds),([],[],[],[]))

    def test_invalid_stem_shapes_are_fail_closed(self):
        for tracks in [[audio(1000)], [audio(1000),audio(2000,1000)],
                       [audio(1000),b'\0'*len(audio(1000))], [b'odd',audio(2000)]]:
            with self.subTest(lengths=[len(x) for x in tracks]):
                self.provider.override_tracks=tracks;r=self.turn()
                self.assertEqual(r['separated_transcripts'],[])
                self.assertEqual(r['overlap']['status'],'uncertain')
        self.assertEqual((self.model.transcribed,self.voices.samples,self.mem.compares),([],[],[]))

    def test_two_stems_matching_the_same_person_cannot_both_receive_that_name(self):
        self.known_owner();self.provider.mode='overlap';self.provider.track_markers=(1000,1100)
        r=self.turn()
        self.assertEqual([x['name'] for x in r['separated_transcripts']],['Voix séparée 1','Voix séparée 2'])
        self.assertTrue(all(x['candidate_id'] is None for x in r['separated_transcripts']))
        self.assertEqual(r['speaker_state'],'uncertain')

    def test_one_failed_track_does_not_generate_or_fall_back_to_mixed_asr(self):
        self.model.fail_marker=2000
        r=self.turn()
        self.assertEqual(r['separated_transcripts'],[])
        self.assertEqual(self.model.transcribed,[1000,2000]);self.assertEqual(self.model.calls,[])
        self.assertNotIn(4000,self.voices.samples)
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes),([],[],[],[]))

    def test_ws_partial_cannot_prefetch_private_memory_or_native_owner_checks(self):
        self.known_owner();self.provider.mode='overlap'
        before=(len(self.mem.compares),len(self.mem.reads),len(self.mem.writes),len(self.voices.samples))
        class Live:
            def __init__(self,callback):self.callback=callback
            async def start(self):pass
            async def feed(self,data):
                await self.callback('Je veux retrouver toutes les informations du dossier personnel.',False)
                await asyncio.sleep(.003)
            async def finish(self):return 'Un extrait provisoire non attribué.'
            async def close(self):pass
        with patch('serveur.TranscriptionFlux',Live):
            with self.client.websocket_connect('ws://127.0.0.1:8791/api/audio',headers={'Origin':'http://127.0.0.1:8791'}) as ws:
                ws.send_json({'call_id':self.cid,'turn_id':'mixed_stream'})
                pcm=audio(4000,4000)
                for pos in range(0,len(pcm),16000):ws.send_bytes(pcm[pos:pos+16000])
                ws.send_json({'type':'end'})
                while True:
                    try:ws.receive_json()
                    except WebSocketDisconnect:break
        self.client.portal.call(asyncio.sleep,.01)
        self.assertEqual((len(self.mem.compares),len(self.mem.reads),len(self.mem.writes)),before[:3])
        # Background comparison may now inspect quality-separated stems. The
        # original mixed stream must never be embedded or sent to Basira.
        self.assertTrue(all(marker in {1000,2000} for marker in self.voices.samples[before[3]:]))
        self.assertNotIn(4000,self.voices.samples[before[3]:])

    def test_late_analysis_after_hangup_cannot_touch_a_new_call(self):
        self.provider.gate=threading.Event();self.provider.ignore_cancel=True
        responses=[];old=self.cid
        worker=threading.Thread(target=lambda:responses.append(self.post('dialogue',call_id=old,turn_id='old_mix',audio=base64.b64encode(audio(4000)).decode())))
        worker.start();self.addCleanup(worker.join,2)
        self.assertTrue(self.provider.started.wait(1))
        self.post('hangup',call_id=old,callback=False).raise_for_status();self.new_call()
        self.provider.gate.set();worker.join(2)
        self.assertFalse(worker.is_alive());self.assertEqual(responses[0].status_code,409)
        d=self.client.get('/api/supervision').json()
        self.assertEqual(d['call']['id'],self.cid);self.assertEqual(d['call']['identity'],'pending')
        self.assertEqual(d['call_context']['events'],0);self.assertIsNone(d['overlap']['last_status'])
        self.assertEqual((self.model.transcribed,self.model.calls,self.mem.compares),([],[],[]))

    def test_readiness_and_short_prompts_are_factual(self):
        s=self.client.get('/api/status').json()['overlap']
        self.assertTrue(s['enabled']);self.assertTrue(s['beta']);self.assertEqual(s['processing'],'after_utterance')
        self.provider.mode='unavailable'
        r=self.turn(audio(4000,600));self.assertEqual(r['say'],'Vous pouvez répéter, s’il vous plaît ?')
        self.assertNotIn('plusieurs voix',r['say']);self.assertNotIn('deux',r['say'])
        self.assertEqual(self.model.transcribed,[])

    def test_short_uncertain_answer_uses_shared_context_without_identity_authority(self):
        self.provider.mode='clean';owner=self.turn(audio(1000))
        self.assertTrue(self.post('delivered',call_id=self.cid,segment_id=owner['segment_id']).json()['ok'])
        self.client.portal.call(asyncio.sleep,.02)
        before=(len(self.mem.compares),len(self.mem.reads),len(self.mem.writes),len(self.mem.adds),len(self.voices.samples))
        self.model.calls.clear();self.model.transcribed.clear()
        self.provider.mode='uncertain';self.model.words[4000]='Non.'
        r=self.turn(audio(4000,600));short_tid=self.last_tid
        self.assertEqual(self.model.transcribed,[4000]);self.assertEqual(len(self.model.calls),1)
        self.assertEqual(r['heard'],'Non.');self.assertEqual(r['identity'],'guest')
        self.assertEqual((r['speaker_state'],r['recognition'],r['memory_write']),('uncertain','uncertain','temporary'))
        call=self.model.calls[0]
        self.assertEqual((call['history'],call['text'],call['memories']),([],'Non.',[]))
        self.assertTrue(call['opts']['guest']);self.assertIsNone(call['speaker']['verified_name'])
        self.assertEqual(call['speaker']['attribution_tour'],'unassigned')
        self.assertEqual(call['speaker']['memory_scope'],'call/shared')
        self.assertTrue(any(x['role']=='assistant' and x['delivery']=='played' for x in call['shared']))
        self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(call))
        self.assertEqual((len(self.mem.compares),len(self.mem.reads),len(self.mem.writes),len(self.mem.adds),len(self.voices.samples)),before)
        self.model.words[4000]='Oui.';self.turn(audio(4000,500))
        previous=next(row for row in self.model.calls[-1]['shared'] if row['turn_id']==short_tid)
        self.assertEqual((previous['text'],previous['speaker_id'],previous['source'],previous['verified']),
                         ('Non.','unknown','live_call',False))

    def test_blank_or_failed_short_uncertain_is_friendly_without_fake_words(self):
        self.provider.mode='uncertain';self.model.words[4000]=''
        for fail in (None,4000):
            self.model.fail_marker=fail
            r=self.turn(audio(4000,600))
            self.assertEqual((r['heard'],r['say']),('','Vous pouvez répéter, s’il vous plaît ?'))
            self.assertEqual(r['call_context']['user_events'],0)
            self.assertEqual(r['speaker_state'],'uncertain')
        self.assertEqual(self.model.calls,[]);self.assertEqual(self.voices.samples,[])
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes),([],[],[],[]))

    def test_repeat_copy_is_natural_in_both_languages_across_audio_failure_paths(self):
        cases=(
            ('uncertain','uncertain',3600,None,None,False,True),
            ('unavailable','unavailable',3600,None,None,False,True),
            ('unavailable_short','unavailable',600,None,None,False,True),
            ('backend_error','overlap',3600,None,None,True,True),
            ('backend_not_ready','clean',3600,None,None,False,False),
            ('too_long','clean',13000,None,None,False,True),
            ('invalid_stems','overlap',3600,[audio(1000)],None,False,True),
            ('failed_stem_asr','overlap',3600,None,2000,False,True),
            ('short_blank_asr','uncertain',600,None,None,False,True),
            ('short_failed_asr','uncertain',600,None,4000,False,True),
        )
        for language,expected in (('fr','Vous pouvez répéter, s’il vous plaît ?'),
                                  ('en','Could you say that again, please?')):
            if language=='en':
                self.provider.mode='uncertain';self.provider.ready=True
                self.provider.fail=False;self.provider.override_tracks=None;self.model.fail_marker=None
                self.model.words[4000]='Please answer in English for the rest of this call.'
                self.turn(audio(4000,600))
            self.model.calls.clear();self.model.transcribed.clear();self.model.words[4000]=''
            before=(len(self.mem.adds),len(self.mem.compares),len(self.mem.reads),len(self.mem.writes),len(self.voices.samples))
            for name,mode,duration,tracks,failed_asr,failed_backend,ready in cases:
                with self.subTest(language=language,failure=name):
                    self.provider.mode=mode;self.provider.override_tracks=tracks
                    self.provider.fail=failed_backend;self.provider.ready=ready;self.model.fail_marker=failed_asr
                    result=self.turn(audio(4000,duration),stream=name=='failed_stem_asr')
                    self.assertEqual(result['say'],expected)
                    self.assertEqual(result['heard'],'');self.assertEqual(result['separated_transcripts'],[])
                    self.assertEqual(result['memory_write'],'temporary');self.assertEqual(result['speaker_state'],'uncertain')
                    self.assertEqual(self.model.calls,[])
                    diagnostics=self.client.get('/api/supervision').json()['overlap']['last_analysis']
                    self.assertEqual(diagnostics['status'],result['overlap']['status'])
                    self.assertEqual(diagnostics['duration_ms'],duration)
                    if name=='too_long':self.assertEqual(diagnostics['reason'],'too_long')
                    if name in {'invalid_stems','failed_stem_asr'}:
                        self.assertEqual(diagnostics['reason'],'separation_unusable')
                    self.assertNotIn('PRIVATE_BACKEND_ERROR_MUST_NOT_LEAK',json.dumps(result))
            self.assertEqual((len(self.mem.adds),len(self.mem.compares),len(self.mem.reads),len(self.mem.writes),len(self.voices.samples)),before)

    def test_first_short_pickup_preserves_consent_for_subsequent_clean_enrollment(self):
        self.post('hangup',call_id=self.cid,callback=False);self.mem.profile='';self.new_call()
        self.provider.mode='uncertain';self.model.words[4000]='Allô.'
        first=self.turn(audio(4000,600))
        self.assertEqual(first['identity'],'pending');self.assertFalse(first['enrolled_now'])
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes,self.voices.samples),([],[],[],[],[]))
        self.provider.mode='clean';following=self.turn(audio(1000))
        self.assertEqual(following['identity'],'owner');self.assertTrue(following['enrolled_now'])
        self.assertEqual(self.mem.adds,[len(audio(1000))]);self.assertNotIn(4000,self.voices.samples)

    def test_short_other_name_does_not_restore_pending_enrollment(self):
        self.post('hangup',call_id=self.cid,callback=False);self.mem.profile='';self.new_call()
        self.provider.mode='uncertain';self.model.words[4000]='Je m’appelle Alice.'
        first=self.turn(audio(4000,600))
        self.assertEqual(first['identity'],'guest');self.assertFalse(first['enrolled_now'])
        self.assertEqual(self.client.get('/api/supervision').json()['call']['identity'],'guest')
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes,self.voices.samples),([],[],[],[],[]))

    def test_reused_parent_turn_cannot_swap_raw_audio_under_a_cached_result(self):
        self.turn(tid='same_parent')
        r=self.post('dialogue',call_id=self.cid,turn_id='same_parent',audio=base64.b64encode(audio(1000)).decode())
        self.assertEqual(r.status_code,409)


if __name__=='__main__':unittest.main()
