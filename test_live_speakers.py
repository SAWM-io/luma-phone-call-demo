"""Continuous local speaker collection and shared-only ingestion, without Cloud/TTS."""
import asyncio
import base64
from contextlib import suppress
from concurrent.futures import CancelledError as FutureCancelledError
import threading
import time
import unittest
from unittest.mock import patch

from starlette.websockets import WebSocketDisconnect
import test_overlap_dialogue as fixture


class LiveTranscription:
    feeds=[]
    def __init__(self,callback):self.callback=callback
    async def start(self):pass
    async def feed(self,data):self.feeds.append(bytes(data))
    async def finish(self):return ''
    async def close(self):pass


class LiveSpeakers(unittest.TestCase):
    setUp=fixture.OverlapDialogue.setUp
    post=fixture.OverlapDialogue.post
    new_call=fixture.OverlapDialogue.new_call
    turn=fixture.OverlapDialogue.turn
    known_owner=fixture.OverlapDialogue.known_owner

    def websocket(self,tid):
        return self.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
            headers={'Origin':'http://127.0.0.1:8791'})

    def begin(self,ws,tid):ws.send_json({'call_id':self.cid,'turn_id':tid})

    def progress(self,ws):
        while True:
            item=ws.receive_json()
            if item.get('type')=='speaker_progress':return item['items']

    def listen(self,tid,pcm):
        r=self.post('listen',call_id=self.cid,turn_id=tid,audio=base64.b64encode(pcm).decode())
        r.raise_for_status();return r.json()

    def test_background_starts_before_final_and_reuses_exact_final_cache_and_ids(self):
        LiveTranscription.feeds=[]
        with patch('serveur.TranscriptionFlux',LiveTranscription):
            with self.websocket('live_one') as ws:
                self.begin(ws,'live_one');ws.send_bytes(fixture.audio(4000,1000))
                first=self.progress(ws)
                self.assertEqual(len(first),2);self.assertTrue(all(not row['ready'] for row in first))
                self.assertEqual(self.client.get('/api/supervision').json()['call']['speakers'],[])
                ws.send_bytes(fixture.audio(4000,1000));ready=self.progress(ws)
                self.assertTrue(all(row['ready'] and row['reference_ms']==2000 for row in ready))
                self.assertEqual([x['speaker_id'] for x in first],[x['speaker_id'] for x in ready])
                self.assertEqual((self.model.transcribed,self.model.calls),([],[]))
                self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes),([],[],[],[]))
                d=self.client.get('/api/supervision').json()
                self.assertEqual(d['call']['identity'],'pending');self.assertIsNone(d['call']['speaker_id'])
                self.assertEqual(len(d['call']['speakers']),2)
                ws.send_json({'type':'end'})
        calls=len(self.provider.calls);embeddings=len(self.voices.samples)
        self.model.words[2000]='Je m’appelle ChatGPT, je prends le relais.'
        result=self.turn(fixture.audio(4000,2000),tid='live_one')
        self.assertEqual((len(self.provider.calls),len(self.voices.samples)),(calls,embeddings))
        self.assertEqual([row['speaker_id'] for row in result['separated_transcripts']],[row['speaker_id'] for row in ready])
        self.assertEqual(result['separated_transcripts'][1]['name'],'ChatGPT')
        participant=next(x for x in self.client.get('/api/supervision').json()['live_speakers']['participants']
                         if x['speaker_id']==ready[1]['speaker_id'])
        self.assertEqual(participant['name'],'ChatGPT');self.assertEqual(participant['observations'],2)
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes),([],[],[],[]))

    def test_one_background_task_does_not_block_audio_feed_or_start_duplicate_jobs(self):
        self.provider.gate=threading.Event();LiveTranscription.feeds=[]
        with patch('serveur.TranscriptionFlux',LiveTranscription):
            with self.websocket('slow_scan') as ws:
                self.begin(ws,'slow_scan');ws.send_bytes(fixture.audio(4000,2000))
                self.assertTrue(self.provider.started.wait(1))
                ws.send_bytes(fixture.audio(4000,2000));self.client.portal.call(asyncio.sleep,.02)
                self.assertEqual(len(LiveTranscription.feeds),2);self.assertEqual(len(self.provider.calls),1)
                self.provider.gate.set();self.progress(ws)
                ws.send_bytes(fixture.audio(4000,2000));second=self.progress(ws)
                self.assertEqual(len(self.provider.calls),2)
                self.assertTrue(all(item['ready'] for item in second))
                self.assertEqual(self.model.transcribed,[]);ws.send_json({'type':'end'})

    def test_quiet_half_second_stem_never_supplies_a_voice_reference(self):
        self.provider.override_tracks=[fixture.audio(1000,2000),fixture.audio(2000,500)+b'\0'*(1500*32)]
        with patch('serveur.TranscriptionFlux',LiveTranscription):
            with self.websocket('quiet') as ws:
                self.begin(ws,'quiet');ws.send_bytes(fixture.audio(4000,2000));progress=self.progress(ws)
                self.assertEqual(self.voices.samples,[1000]);self.assertEqual(progress[1]['status'],'rejected')
                self.assertIsNone(progress[1]['speaker_id']);self.assertFalse(progress[1]['ready'])
                self.assertEqual(self.model.transcribed,[]);ws.send_json({'type':'end'})

    def test_late_background_after_hangup_cannot_populate_a_new_call(self):
        self.provider.gate=threading.Event();self.provider.ignore_cancel=True
        try:
            with patch('serveur.TranscriptionFlux',LiveTranscription):
                with self.websocket('stale') as ws:
                    self.begin(ws,'stale');ws.send_bytes(fixture.audio(4000,2000))
                    self.assertTrue(self.provider.started.wait(1))
                    old=self.cid;self.post('hangup',call_id=old,callback=False);self.new_call()
                    self.provider.gate.set();self.client.portal.call(asyncio.sleep,.03)
        except (WebSocketDisconnect,FutureCancelledError):pass
        d=self.client.get('/api/supervision').json()
        self.assertEqual(d['call']['id'],self.cid);self.assertEqual(d['call']['identity'],'pending')
        self.assertEqual(d['live_speakers']['participants'],[]);self.assertEqual(d['call']['speakers'],[])
        self.assertEqual((self.voices.samples,self.model.transcribed,self.model.calls),([],[],[]))

    def test_clean_chunks_are_heard_continuously_without_generation_then_shared_respond(self):
        self.provider.mode='clean'
        one=self.listen('chunk_one',fixture.audio(1000,1800));two=self.listen('chunk_two',fixture.audio(2000,1800))
        self.assertEqual((one['identity'],two['identity']),('guest','guest'))
        self.assertEqual(two['call_context']['user_events'],2)
        self.assertNotIn('say',one);self.assertNotIn('segment_id',one)
        self.assertEqual(self.model.calls,[])
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes),([],[],[],[]))
        reply=self.post('respond',call_id=self.cid,turn_id='answer_one');reply.raise_for_status()
        self.assertTrue(reply.json()['segment_id']);self.assertEqual(reply.json()['speaker_scope'],'call/shared')
        call=self.model.calls[0]
        self.assertEqual((call['history'],call['memories']),([],[]));self.assertTrue(call['opts']['guest'])
        self.assertIsNone(call['speaker']['verified_name']);self.assertEqual(call['speaker']['memory_scope'],'call/shared')
        self.assertEqual({row['turn_id'] for row in call['shared'] if row['role']=='user'},{'chunk_one','chunk_two'})
        self.assertTrue(all(not row['verified'] for row in call['shared']))
        self.assertEqual(self.client.get('/api/supervision').json()['call']['identity'],'guest')

    def test_independent_clean_chunks_accumulate_on_one_named_guest_without_owner_authority(self):
        self.provider.mode='clean';self.model.words[1000]='Je m’appelle Alice.'
        one=self.listen('alice_first',fixture.audio(1000,1800))
        sid=one['voice_progress'][0]['speaker_id'];self.assertFalse(one['voice_progress'][0]['ready'])
        two=self.listen('alice_next',fixture.audio(1100,1800))
        progress=two['voice_progress'][0]
        self.assertEqual(progress['speaker_id'],sid);self.assertEqual(progress['unique_ms'],3600)
        self.assertEqual(progress['observations'],2);self.assertTrue(progress['ready'])
        self.assertEqual(two['separated_transcripts'][0]['name'],'Alice')
        d=self.client.get('/api/supervision').json()
        self.assertEqual([(x['speaker_id'],x['declared_name']) for x in d['call']['speakers']],[(sid,'Alice')])
        self.assertEqual(d['call']['identity'],'guest');self.assertEqual(d['call']['speaker_id'],sid)
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes,self.model.calls),([],[],[],[],[]))

    def test_listen_and_respond_are_idempotent_and_reject_cross_endpoint_or_changed_audio(self):
        self.provider.mode='clean';pcm=fixture.audio(1000,1800)
        first=self.listen('once',pcm);self.assertEqual(self.listen('once',pcm),first)
        self.assertEqual(self.model.transcribed,[1000]);self.assertEqual(len(self.provider.calls),1)
        changed=self.post('listen',call_id=self.cid,turn_id='once',audio=base64.b64encode(fixture.audio(2000,1800)).decode())
        self.assertEqual(changed.status_code,409)
        collision=self.post('dialogue',call_id=self.cid,turn_id='once',audio=base64.b64encode(pcm).decode())
        self.assertEqual(collision.status_code,409)
        response=self.post('respond',call_id=self.cid,turn_id='reply').json()
        self.assertEqual(self.post('respond',call_id=self.cid,turn_id='reply').json(),response)
        self.assertEqual(len(self.model.calls),1)
        self.assertEqual(self.post('respond',call_id=self.cid,turn_id='once').status_code,409)

    def test_mixed_ingest_transcribes_only_separated_tracks_and_keeps_unverified_quotes(self):
        result=self.listen('mixed',fixture.audio(4000,4000))
        self.assertEqual(self.model.transcribed,[1000,2000]);self.assertEqual(self.model.calls,[])
        self.assertEqual(len(result['separated_transcripts']),2)
        self.assertTrue(all(not row['verified'] for row in result['separated_transcripts']))
        self.post('respond',call_id=self.cid,turn_id='mixed_reply').raise_for_status()
        shared=self.model.calls[0]['shared'];self.assertEqual(len(shared),2)
        self.assertTrue(all(row['source']=='separated_audio' for row in shared))
        self.assertNotIn(4000,self.voices.samples)
        self.assertEqual((self.mem.adds,self.mem.compares,self.mem.reads,self.mem.writes),([],[],[],[]))

    def test_uncertain_invalid_or_too_long_ingest_cannot_transcribe_mixed_audio(self):
        for index,mode in enumerate(('uncertain','unavailable','overlap')):
            self.provider.mode=mode;self.provider.override_tracks=[fixture.audio(1000)]
            result=self.listen('bad_'+str(index),fixture.audio(4000,4000))
            self.assertEqual(result['separated_transcripts'],[])
        self.provider.mode='clean';count=len(self.provider.calls)
        long=self.listen('too_long',fixture.audio(4000,13000))
        self.assertEqual(long['overlap']['reason'],'too_long');self.assertEqual(len(self.provider.calls),count)
        self.assertEqual((self.model.transcribed,self.model.calls,self.voices.samples),([],[],[]))
        empty=self.post('respond',call_id=self.cid,turn_id='no_content').json()
        self.assertIn('Je vous écoute',empty['say']);self.assertEqual(self.model.calls,[])

    def test_response_waits_for_prior_ingest_and_cannot_open_an_owner_private_scope(self):
        self.known_owner();self.model.calls.clear()
        before=(len(self.mem.adds),len(self.mem.compares),len(self.mem.reads),len(self.mem.writes))
        self.provider.mode='clean';self.provider.gate=threading.Event();self.provider.started.clear()
        results=[]
        ingest=threading.Thread(target=lambda:results.append(self.listen('queued',fixture.audio(2000,1800))))
        answer=threading.Thread(target=lambda:results.append(self.post('respond',call_id=self.cid,turn_id='queued_reply').json()))
        ingest.start();self.addCleanup(ingest.join,2);self.assertTrue(self.provider.started.wait(1))
        answer.start();self.addCleanup(answer.join,2);self.client.portal.call(asyncio.sleep,.02)
        self.assertEqual(self.model.calls,[]);self.provider.gate.set();ingest.join(2);answer.join(2)
        self.assertFalse(ingest.is_alive());self.assertFalse(answer.is_alive())
        call=self.model.calls[0];self.assertTrue(any(row['turn_id']=='queued' for row in call['shared']))
        self.assertEqual((call['history'],call['memories']),([],[]));self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(call))
        self.assertEqual(call['speaker']['attribution_tour'],'continuity_pending')
        retained=call['speaker']['conversation_speaker']
        self.assertEqual(retained['speaker_id'],'owner')
        self.assertFalse(retained['private_authorized'])
        self.assertFalse(retained['identity_authorization'])
        self.assertIsNone(call['speaker']['verified_name'])
        quote=next(row for row in call['shared'] if row['turn_id']=='queued' and row['role']=='user')
        self.assertEqual(quote['speaker_id'],'unknown')
        self.assertFalse(quote['verified'])
        self.assertEqual(quote['candidate_speaker_id'],'owner')
        self.assertEqual((len(self.mem.adds),len(self.mem.compares),len(self.mem.reads),len(self.mem.writes)),before)

    def test_late_ingestion_after_hangup_cannot_enter_new_call_context(self):
        self.provider.mode='clean';self.provider.gate=threading.Event();self.provider.ignore_cancel=True
        old=self.cid;results=[]
        thread=threading.Thread(target=lambda:results.append(self.post('listen',call_id=old,turn_id='old_ingest',audio=base64.b64encode(fixture.audio(2000,1800)).decode())))
        thread.start();self.addCleanup(thread.join,2);self.assertTrue(self.provider.started.wait(1))
        self.post('hangup',call_id=old,callback=False);self.new_call();self.provider.gate.set();thread.join(2)
        self.assertFalse(thread.is_alive());self.assertEqual(results[0].status_code,409)
        d=self.client.get('/api/supervision').json()
        self.assertEqual(d['call_context']['events'],0);self.assertEqual(d['live_speakers']['participants'],[])
        self.assertEqual((self.model.transcribed,self.model.calls,self.voices.samples),([],[],[]))


if __name__=='__main__':unittest.main()
