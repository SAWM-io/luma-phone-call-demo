"""Call-scoped native memory integration, using only isolated fake providers."""
import asyncio
import base64
from copy import deepcopy
import math
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import test_overlap_dialogue as fixture
from serveur import Journal, create_app
from temps_reel import CALL_THREADS, CALL_EVIDENCE


class SharedMemory:
    def __init__(self):
        self.started=False;self.closed=False;self.rows=[];self.reads=[];self.forgotten=[]
        self.release=threading.Event();self.read_started=threading.Event()
        self.release.set();self.ignore_cancel=False;self.purge_ok=True;self.start_failure=False
        self.active=0;self.maximum_active=0

    async def start(self):
        if self.start_failure:raise RuntimeError('PRIVATE_START_ERROR')
        self.started=True

    async def close(self,flush_timeout=1):self.closed=True

    def enqueue(self,call_id,row):
        self.rows.append((call_id,deepcopy(row)));return True

    def status(self,call_id):
        count=sum(identity==call_id for identity,_ in self.rows)
        return {'known':bool(count),'provider':'basira','queued':count,'accepted':0,
                'confirmed':0,'failed':0,'entity_ready':False}

    async def recall(self,call_id,query,limit=8):
        self.reads.append((call_id,query,limit));self.read_started.set()
        self.active+=1;self.maximum_active=max(self.maximum_active,self.active)
        try:
            try:
                while not self.release.is_set():await asyncio.sleep(.005)
            except asyncio.CancelledError:
                if not self.ignore_cancel:raise
                while not self.release.is_set():await asyncio.sleep(.005)
            return [{'event':'native-'+call_id,'speaker_id':'speaker_live_fixture','label':'Invité',
                     'text':'Une proposition réellement entendue dans cet appel.',
                     'source':'live_call','role':'user','delivery':'heard','provisional':True,
                     'origin':'basira_call','evidence_id':'ev_'+'a'*32,'identity_authorization':False}]
        finally:self.active-=1

    async def forget(self,call_id):
        self.forgotten.append(call_id);return self.purge_ok


class ThreadModel(fixture.AuditModel):
    async def expression(self,*args,**kwargs):
        result=await super().expression(*args,**kwargs)
        self.calls[-1]['threads']=deepcopy(list(CALL_THREADS.get()))
        self.calls[-1]['evidence']=deepcopy(list(CALL_EVIDENCE.get()))
        return result


class CallMemoryController(unittest.TestCase):
    post=fixture.OverlapDialogue.post
    new_call=fixture.OverlapDialogue.new_call
    turn=fixture.OverlapDialogue.turn
    known_owner=fixture.OverlapDialogue.known_owner

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='luma-call-memory-controller-')
        self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.events=[]
        self.mem=fixture.Memory();self.mem.profile='owner'
        self.mem.excerpt='PRIVATE_OWNER_FIXTURE : private historical fact.'
        self.model=ThreadModel(self.events);self.voices=fixture.AuditVoices(self.events)
        self.provider=fixture.FakeOverlap(self.events);self.provider.mode='clean'
        self.shared=SharedMemory();self.journal=Journal(self.root);self.serial=0
        self.open_app();self.new_call()

    def open_app(self,shared=True):
        self.client=TestClient(create_app(self.root,self.mem,self.model,continuity=self.voices,
            voice=fixture.SilentVoice(),overlap=self.provider,call_memory=self.shared if shared else None),
            base_url='http://127.0.0.1:8791')
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)

    def listen(self,tid,marker=2000,ms=1800):
        response=self.post('listen',call_id=self.cid,turn_id=tid,
                           audio=base64.b64encode(fixture.audio(marker,ms)).decode())
        response.raise_for_status();return response.json()

    def respond(self,tid):
        response=self.post('respond',call_id=self.cid,turn_id=tid)
        response.raise_for_status();return response.json()

    def settle(self):self.client.portal.call(asyncio.sleep,.025)

    def test_only_heard_input_and_acknowledged_assistant_are_enqueued_once(self):
        self.assertTrue(self.shared.started)
        self.listen('heard');self.listen('heard')
        self.assertEqual(len(self.shared.rows),1)
        identity,row=self.shared.rows[0]
        self.assertEqual(identity,self.cid);self.assertIs(row['shared'],True)
        self.assertEqual((row['role'],row['delivery'],row['source']),('user','heard','live_call'))
        self.assertFalse(row['verified'])
        reply=self.respond('reply');self.assertEqual(len(self.shared.rows),1)
        self.post('delivered',call_id=self.cid,segment_id='unknown').raise_for_status()
        self.assertEqual(len(self.shared.rows),1)
        self.post('delivered',call_id=self.cid,segment_id=reply['segment_id']).raise_for_status()
        self.post('delivered',call_id=self.cid,segment_id=reply['segment_id']).raise_for_status()
        self.assertEqual(len(self.shared.rows),2)
        self.assertEqual((self.shared.rows[-1][1]['role'],self.shared.rows[-1][1]['delivery']),('assistant','played'))
        self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(self.shared.rows))

    def test_local_threads_are_immediate_while_native_recall_is_pending(self):
        self.shared.release.clear()
        self.listen('one');self.respond('answer')
        self.assertTrue(self.shared.read_started.wait(1));self.assertFalse(self.shared.release.is_set())
        call=self.model.calls[-1]
        self.assertEqual(len(call['threads']),1);self.assertTrue(call['threads'][0]['provisional'])
        self.assertEqual(call['threads'][0]['quotes'][0]['turn_id'],'one');self.assertEqual(call['evidence'],[])
        self.assertEqual((call['history'],call['memories']),([],[]))
        self.shared.release.set();self.settle();self.respond('answer_next')
        self.assertEqual(len(self.shared.reads),1)
        self.assertEqual(self.model.calls[-1]['evidence'][0]['origin'],'basira_call')
        self.assertIs(self.model.calls[-1]['evidence'][0]['identity_authorization'],False)
        self.assertEqual((self.mem.compares,self.mem.reads,self.mem.writes),([],[],[]))

    def test_background_reads_are_deduplicated_and_capped_per_call(self):
        self.shared.release.clear();self.listen('first')
        self.respond('same1');self.respond('same2');self.settle()
        self.assertEqual(len(self.shared.reads),1)
        for index in range(8):
            self.model.words[2000]='Proposition distincte numéro '+str(index)
            self.listen('heard_'+str(index));self.respond('answer_'+str(index))
        self.settle();self.assertEqual(len(self.shared.reads),2)
        self.assertLessEqual(self.shared.maximum_active,2)
        self.shared.release.set()

    def test_late_native_reply_and_old_events_cannot_enter_the_next_call(self):
        self.shared.release.clear();self.shared.ignore_cancel=True
        self.listen('old');self.respond('old_answer');self.assertTrue(self.shared.read_started.wait(1))
        old=self.cid;self.post('hangup',call_id=old,callback=False);self.new_call()
        self.shared.release.set();self.settle()
        report=self.client.get('/api/supervision').json()
        self.assertEqual(report['call_threads'],[]);self.assertFalse(report['call_memory']['known'])
        self.listen('new');self.respond('new_answer')
        self.assertEqual(self.model.calls[-1]['evidence'],[])
        self.assertNotIn(old,str(self.model.calls[-1]['threads']))
        self.assertEqual(self.shared.rows[-1][0],self.cid)
        self.assertEqual(self.shared.forgotten,[])

    def test_supervision_reports_real_counters_without_claiming_connection(self):
        self.listen('heard')
        report=self.client.get('/api/supervision').json()
        self.assertTrue(report['call_memory']['enabled']);self.assertEqual(report['call_memory']['queued'],1)
        self.assertEqual(report['call_memory']['confirmed'],0);self.assertFalse(report['call_memory']['entity_ready'])
        self.assertNotIn('connected',report['call_memory'])
        self.assertFalse(report['call_memory']['expiry_deletes_remote'])
        self.assertEqual(len(report['call_threads']),1)
        self.assertEqual(self.client.get('/api/ligne').json()['version'],23)

    def test_forget_reports_partial_remote_failure_and_can_retry(self):
        self.listen('heard');old=self.cid;self.new_call();self.listen('new')
        self.shared.purge_ok=False
        result=self.post('forget').json()
        self.assertFalse(result['ok']);self.assertTrue(result['owner_forgotten'])
        self.assertEqual(result['call_memory'],{'enabled':True,'scope':'known_calls_current_process',
            'requested':2,'confirmed':0,'failed':2,'skipped':0})
        self.assertEqual(set(self.shared.forgotten),{old,self.cid})
        self.shared.purge_ok=True
        retry=self.post('forget').json();self.assertTrue(retry['ok'])
        self.assertEqual(retry['call_memory']['confirmed'],2)
        self.assertEqual(self.post('forget').json()['call_memory']['requested'],0)

    def test_late_name_relabels_prior_heard_quotes_without_owner_authorization(self):
        self.listen('unnamed',2000)
        self.model.words[2000]='Je m’appelle Alice et je continue.'
        self.listen('named',2000)
        report=self.client.get('/api/supervision').json()
        self.assertEqual(report['call_threads'][0]['label'],'Alice')
        self.assertTrue(all(row['label']=='Alice' for row in report['call_threads'][0]['quotes']))
        update=next(row for row in report['speaker_updates'] if row['turn_id']=='unnamed')
        self.assertFalse(update['verified']);self.assertEqual(update['source'],'stable_guest_name')
        self.assertEqual(report['call']['identity'],'guest');self.assertEqual(self.mem.reads,[])

    def test_prompt_quotes_are_bounded_and_do_not_mutate_shared_history(self):
        self.model.words[2000]='Proposition technique entendue. '*60
        self.listen('long');self.respond('bounded')
        quote=self.model.calls[-1]['threads'][0]['quotes'][0]
        self.assertLessEqual(len(quote['text']),600)
        self.assertGreater(len(self.client.get('/api/supervision').json()['call_threads'][0]['quotes'][0]['text']),600)

    def test_injected_owner_fake_never_implicitly_enables_cloud_from_environment(self):
        with patch.dict(os.environ,{'LUMA_CALL_MEMORY_ENABLED':'1'}):
            with tempfile.TemporaryDirectory(prefix='luma-offline-controller-') as directory:
                app=create_app(Path(directory),fixture.Memory(),ThreadModel([]),continuity=fixture.NoContinuity(),
                               voice=fixture.SilentVoice(),overlap=fixture.FakeOverlap([]))
                with TestClient(app,base_url='http://127.0.0.1:8791') as client:
                    self.assertFalse(client.get('/api/supervision').json()['call_memory']['enabled'])

    def test_native_initialization_failure_is_sanitized_and_local_call_still_works(self):
        failed=SharedMemory();failed.start_failure=True
        with tempfile.TemporaryDirectory(prefix='luma-call-memory-unavailable-') as directory:
            app=create_app(Path(directory),fixture.Memory(),ThreadModel([]),continuity=fixture.NoContinuity(),
                           voice=fixture.SilentVoice(),overlap=fixture.FakeOverlap([]),call_memory=failed)
            with TestClient(app,base_url='http://127.0.0.1:8791') as client:
                headers={'X-Appel-Local':'1'}
                cid=client.post('/api/start',json={},headers=headers).json()['call_id']
                client.post('/api/answer',json={'call_id':cid,'consent':True},headers=headers).raise_for_status()
                heard=client.post('/api/listen',headers=headers,json={'call_id':cid,'turn_id':'heard',
                    'audio':base64.b64encode(fixture.audio(4000,1800)).decode()})
                heard.raise_for_status()
                client.post('/api/respond',headers=headers,json={'call_id':cid,'turn_id':'answer'}).raise_for_status()
                report=client.get('/api/supervision').json()
                self.assertEqual(report['call_memory']['last_error'],'start_unavailable')
                self.assertNotIn('PRIVATE_START_ERROR',str(report));self.assertEqual(failed.rows,[])
                self.assertTrue(report['call_threads'])
            self.assertTrue(failed.closed)

    def test_owner_similarity_cannot_remove_a_competing_ready_guest(self):
        async def vectors(pcm):
            marker=abs(struct.unpack('<h',pcm[:2])[0])
            return (1.,0.) if marker==1000 else (.72,math.sqrt(1-.72**2))
        with patch.object(self.voices,'embed',side_effect=vectors):
            self.model.words[2100]='Une autre proposition du même invité.'
            first=self.listen('guest_before_owner',2000)
            second=self.listen('guest_ready',2100)
            sid=first['voice_progress'][0]['speaker_id'];self.assertTrue(second['voice_progress'][0]['ready'])
            self.known_owner()
            self.listen('guest_after_owner',2000)
            before=(len(self.mem.compares),len(self.mem.reads),len(self.mem.writes))
            generated_before=len(self.model.calls)
            result=self.turn(fixture.audio(2000,1400))
            self.assertEqual(result['identity'],'guest');self.assertEqual(result['speaker_id'],sid)
            self.assertEqual((len(self.mem.compares),len(self.mem.reads),len(self.mem.writes)),before)
            self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(self.model.calls[generated_before:]))
            self.assertNotIn('PRIVATE_OWNER_FIXTURE',result['say'])


if __name__=='__main__':unittest.main()
