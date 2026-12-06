"""Bound-call history is visible only after a fresh current owner proof."""
import asyncio
import base64
from copy import deepcopy
import hashlib
import inspect
import math
from pathlib import Path
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import test_memoire_appel_serveur as controller
import test_overlap_dialogue as fixture
from serveur import Journal,create_app
from test_live_speakers import LiveTranscription
from identite import simple


def quote(text='person_bound_past_sentinel : le budget Luxembourg était de 51 euros.',**extra):
    return {'event':'past-event','base_event':'past-event','attribution_revision':0,
            'call_token':'bound_past_call','speaker_id':'owner','label':'Caller','role':'user',
            'delivery':'heard','source':'live_call','provisional':False,'text':text,'sequence':1,'part':1,'parts':1,
            'origin':'local_call','cloud_confirmed':True,'durable':True,'identity_authorization':False,
            'conversation_started_at':time.time()-300,'time_scope':'conversation_start_only','scope':'call/shared',**extra}


class PersonMemory(controller.SharedMemory):
    def __init__(self):
        super().__init__();self.bindings=[];self.amendments=[];self.local_rows={};self.native_rows={}
        self.person_calls=[];self.local_person_calls=[];self.person_rows=[];self.person_local_rows=[]
        self.person_release=threading.Event();self.person_release.set();self.person_started=threading.Event()
        self.person_ignore_cancel=False

    @staticmethod
    def base(call,row):return hashlib.sha256((call+'|'+row['turn_id']+'|'+str(row['sequence'])+'|'+row['role']).encode()).hexdigest()

    def store(self,call,row):
        base=self.base(call,row);revision=row.get('attribution_revision',0)
        value=quote(row['text'],event=base+':'+str(revision),base_event=base,call_token='current_'+call,
                    speaker_id=row['speaker_id'],label=row['label'],role=row['role'],delivery=row['delivery'],
                    source=row['source'],provisional=not(row.get('verified') is True and row['source']=='live_call'),
                    sequence=row['sequence'],attribution_revision=revision,cloud_confirmed=False,
                    candidate_speaker_id=row.get('candidate_speaker_id'),candidate_label=row.get('candidate_label'))
        self.local_rows.setdefault(call,{})[base]=value

    def enqueue(self,call,row):
        result=super().enqueue(call,row);self.store(call,row);return result

    def amend(self,call,row):
        self.amendments.append((call,deepcopy(row)));self.store(call,row);return True

    def bind_participant(self,call,speaker,profile):
        self.bindings.append((call,speaker,profile));return True

    def local_context(self,call,query,limit=8):return deepcopy(list(self.local_rows.get(call,{}).values())[-limit:])

    async def recall(self,call,query,limit=8):
        self.reads.append((call,query,limit));return deepcopy(self.native_rows.get(call,[])[:limit])

    def local_person_context(self,profile,query,limit=8,include_shared=False):
        self.local_person_calls.append((profile,query,limit,include_shared))
        return deepcopy(self.person_local_rows[:limit]) if any(p==profile for _,_,p in self.bindings) else []

    async def recall_person(self,profile,query,limit=8,include_shared=False):
        self.person_calls.append((profile,query,limit,include_shared));self.person_started.set()
        try:
            while not self.person_release.is_set():await asyncio.sleep(.005)
        except asyncio.CancelledError:
            if not self.person_ignore_cancel:raise
            while not self.person_release.is_set():await asyncio.sleep(.005)
        return deepcopy(self.person_rows[:limit])


class PersonCallController(unittest.TestCase):
    post=fixture.OverlapDialogue.post
    new_call=fixture.OverlapDialogue.new_call
    turn=fixture.OverlapDialogue.turn
    known_owner=fixture.OverlapDialogue.known_owner

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='luma-person-call-controller-');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.events=[];self.mem=fixture.Memory();self.mem.profile='owner'
        async def identify(data):
            self.mem.compares.append(len(data));return struct.unpack('<h',data[:2])[0]==1000
        self.mem.identify=identify
        self.model=controller.ThreadModel(self.events);self.voices=fixture.AuditVoices(self.events)
        self.provider=fixture.FakeOverlap(self.events);self.provider.mode='clean';self.shared=PersonMemory()
        async def no_tools(_research,_text):return []
        tools=patch('serveur.Recherche.run',new=no_tools);tools.start();self.addCleanup(tools.stop)
        self.journal=Journal(self.root);self.serial=0
        self.client=TestClient(create_app(self.root,self.mem,self.model,continuity=self.voices,
            voice=fixture.SilentVoice(),overlap=self.provider,call_memory=self.shared),base_url='http://127.0.0.1:8791')
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.addCleanup(self.shared.person_release.set);self.new_call()

    def state(self):
        route=next(route for route in self.client.app.routes if route.path=='/api/start')
        return inspect.getclosurevars(route.endpoint).nonlocals['call']

    def settle(self):self.client.portal.call(asyncio.sleep,.035)

    def test_next_call_needs_fresh_voice_proof_before_binding_or_person_lookup(self):
        self.known_owner();self.settle();first=self.cid
        self.assertIn((first,'owner','owner'),self.shared.bindings)
        before=len(self.shared.person_calls);bindings=len(self.shared.bindings);native=len(self.mem.compares)
        self.post('hangup',call_id=first,callback=False);self.new_call()
        self.model.words[1000]='Retrouve le budget du dossier Luxembourg.'
        short=self.turn(fixture.audio(1000,1400));self.assertNotEqual(short['identity'],'owner')
        self.assertEqual(len(self.shared.person_calls),before);self.assertEqual(len(self.shared.bindings),bindings)
        verified=self.turn(fixture.audio(1000,3600));self.assertEqual(verified['identity'],'owner');self.settle()
        self.assertGreater(len(self.mem.compares),native)
        self.assertIn((self.cid,'owner','owner'),self.shared.bindings)
        self.assertGreater(len(self.shared.person_calls),before)
        self.assertTrue(all(profile=='owner' for profile,_,_,_ in self.shared.person_calls))

    def test_guest_and_provisional_owner_candidate_cannot_request_person_history(self):
        self.model.words[2000]='Je m’appelle Alice et je prends le relais.'
        self.turn(fixture.audio(2000,1400));self.settle()
        self.assertEqual(self.shared.bindings,[]);self.assertEqual(self.shared.person_calls,[])
        self.assertEqual(self.shared.local_person_calls,[])
        self.new_call();self.shared.person_rows=[quote()];self.shared.person_local_rows=[quote()]
        self.known_owner();self.settle()
        before=(len(self.shared.person_calls),len(self.shared.local_person_calls),len(self.shared.bindings))
        original=self.voices.embed
        async def weak(data):
            if struct.unpack('<h',data[:2])[0]==2100:return (.65,math.sqrt(1-.65**2))+(0.,)*254
            return await original(data)
        self.model.words[2100]='On continue sur le budget Luxembourg.'
        with patch.object(self.voices,'embed',side_effect=weak):result=self.turn(fixture.audio(2100,900))
        self.settle();self.assertNotEqual(result['identity'],'owner')
        self.assertEqual((len(self.shared.person_calls),len(self.shared.local_person_calls),len(self.shared.bindings)),before)
        self.assertTrue(any(row.get('candidate_speaker_id')=='owner' and row['speaker_id']=='unknown'
                            and row.get('verified') is False for _,row in self.shared.amendments))
        self.assertNotIn('person_bound_past_sentinel',str(self.model.calls[-1]['evidence']))
        self.assertEqual(self.model.calls[-1]['memories'],[])
        call,changed=self.shared.amendments[-1]
        original_row=next(row for identity,row in reversed(self.shared.rows) if identity==call and row['turn_id']==changed['turn_id'])
        self.assertEqual(original_row['sequence'],changed['sequence'])

    def test_late_person_result_after_guest_epoch_change_is_discarded(self):
        self.known_owner();self.settle()
        self.client.portal.call(lambda:self.state().call_memory_cache.clear())
        self.shared.person_rows=[quote('late_bound_sentinel : le budget Luxembourg était de 51 euros.')]
        self.shared.person_release.clear();self.shared.person_started.clear();self.shared.person_ignore_cancel=True
        self.model.words[1000]='Quel était le budget Luxembourg dont on avait parlé ?'
        self.turn(fixture.audio(1000,1400));self.assertTrue(self.shared.person_started.wait(1))
        self.model.words[2000]='Je m’appelle Alice et je prends le relais.'
        guest=self.turn(fixture.audio(2000,1400));self.assertEqual(guest['identity'],'guest')
        self.shared.person_release.set();self.settle()
        self.assertNotIn('late_bound_sentinel',str(self.client.portal.call(lambda:self.state().call_memory_cache)))
        self.model.words[2000]='Reprenons le budget Luxembourg dans cet appel.'
        self.turn(fixture.audio(2000,1400))
        self.assertNotIn('late_bound_sentinel',str(self.model.calls[-1]))
        self.assertEqual(self.model.calls[-1]['memories'],[])

    def test_other_participant_lookup_expands_only_via_bound_profile_api(self):
        self.known_owner();self.settle();self.shared.person_calls.clear()
        self.model.words[1000]='Qu’a proposé l’autre interlocuteur dans notre appel sur Luxembourg ?'
        self.turn(fixture.audio(1000,1400));self.settle()
        self.assertTrue(self.shared.person_calls)
        self.assertTrue(any(profile=='owner' and shared is True and limit==8 for profile,_,limit,shared in self.shared.person_calls))
        count=len(self.shared.person_calls)
        self.model.words[2000]='Je m’appelle Alice. Que disait l’autre interlocuteur sur Luxembourg ?'
        self.turn(fixture.audio(2000,1400));self.settle()
        self.assertEqual(len(self.shared.person_calls),count)

    def test_latest_local_revision_supersedes_old_exact_query_native_without_duplicate(self):
        text='Le budget Luxembourg discuté dans cet appel est de 51 euros.'
        current='current_'+self.cid
        old=quote(text,event='native-original',base_event='same-spoken-event',call_token=current,
                  speaker_id='unknown',provisional=True,origin='basira_call')
        local=quote(text,event='local-revision',base_event='same-spoken-event',call_token=current,
                    speaker_id='owner',attribution_revision=1,cloud_confirmed=False)
        self.shared.native_rows[self.cid]=[old]
        self.shared.local_rows[self.cid]={'same-spoken-event':local}
        self.model.words[2000]='Quel était le budget Luxembourg dans cet appel ?'
        response=self.post('listen',call_id=self.cid,turn_id='heard_query',audio=base64.b64encode(fixture.audio(2000,900)).decode())
        response.raise_for_status()
        self.post('respond',call_id=self.cid,turn_id='first_response').raise_for_status();self.settle()
        self.post('respond',call_id=self.cid,turn_id='second_response').raise_for_status()
        selected=[row for row in self.model.calls[-1]['evidence'] if row.get('base_event')=='same-spoken-event']
        self.assertEqual(len(selected),1)
        self.assertEqual((selected[0]['speaker_id'],selected[0]['attribution_revision'],selected[0]['origin']),('owner',1,'local_call'))
        self.assertTrue(selected[0]['query_match']);self.assertFalse(selected[0]['cloud_confirmed'])
        self.assertTrue(self.model.calls[-1]['opts']['guest']);self.assertIsNone(self.model.calls[-1]['speaker']['verified_name'])

    def test_fresh_owner_can_use_bound_local_history_while_native_person_refresh_is_pending(self):
        self.known_owner();self.settle();old=self.cid
        self.post('hangup',call_id=old,callback=False);self.new_call()
        self.shared.person_local_rows=[quote('immediate_bound_quote : le budget Luxembourg était de 51 euros.',call_token='current_'+old)]
        self.shared.person_release.clear();self.shared.person_started.clear()
        self.model.words[1000]='Quel était le budget Luxembourg de notre dossier ?'
        try:
            result=self.turn(fixture.audio(1000,3600))
            self.assertEqual(result['identity'],'owner')
            self.assertFalse(self.shared.person_release.is_set())
            self.assertTrue(self.shared.person_started.wait(1))
            self.assertIn('immediate_bound_quote',str(self.model.calls[-1]['evidence']))
            self.assertTrue(self.shared.local_person_calls)
            self.assertEqual(self.shared.local_person_calls[-1][0],'owner')
        finally:self.shared.person_release.set()

    def test_new_websocket_take_blocks_local_and_cached_person_history_until_fresh_full_capture(self):
        query='Quel budget Luxembourg avions-nous prévu ?'
        self.model.words[1000]=query;self.known_owner();self.settle()
        self.shared.person_local_rows=[quote('local_past_private_sentinel : le budget Luxembourg était de 51 euros.',
                                            event='local-past',base_event='local-past')]
        cached=quote('cached_past_private_sentinel : le budget Luxembourg était de 43 euros.',
                     event='cached-past',base_event='cached-past')
        def prepare():
            c=self.state();c.call_memory_cache.clear()
            c.call_memory_cache['person:'+simple(query)]={'at':time.monotonic(),'rows':[cached],
                'scope':'person-associated','profile':c.profile,'epoch':c.epoch}
        self.client.portal.call(prepare)
        self.model.calls.clear()
        before=(len(self.shared.person_calls),len(self.shared.local_person_calls))
        with patch('serveur.TranscriptionFlux',LiveTranscription):
            with self.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
                    headers={'Origin':'http://127.0.0.1:8791'}) as ws:
                ws.send_json({'call_id':self.cid,'turn_id':'new_unverified_take'})
                self.client.portal.call(asyncio.sleep,.01)
                self.assertEqual(self.state().owner_capture_proof,{})
                self.assertFalse(self.state().verified_turn)
                response=self.post('respond',call_id=self.cid,turn_id='while_unverified');response.raise_for_status()
                generated=self.model.calls[-1]
                self.assertEqual(response.json()['speaker_scope'],'call/shared')
                self.assertTrue(generated['opts']['guest']);self.assertIsNone(generated['speaker']['verified_name'])
                self.assertEqual((generated['history'],generated['memories']),([],[]))
                self.assertNotIn('local_past_private_sentinel',str(generated))
                self.assertNotIn('cached_past_private_sentinel',str(generated))
                self.assertEqual((len(self.shared.person_calls),len(self.shared.local_person_calls)),before)
                ws.send_json({'type':'end'})
        # A complete clean utterance renews voice proof before the same
        # profile-associated projection/cache can become visible again.
        heard=self.post('listen',call_id=self.cid,turn_id='new_unverified_take',
                        audio=base64.b64encode(fixture.audio(1000,3600)).decode())
        heard.raise_for_status();self.assertTrue(heard.json()['separated_transcripts'][0]['verified'])
        response=self.post('respond',call_id=self.cid,turn_id='after_fresh_proof');response.raise_for_status()
        self.assertEqual(response.json()['speaker_scope'],'person/private')
        self.assertFalse(self.model.calls[-1]['opts']['guest'])
        self.assertGreater(len(self.shared.local_person_calls),before[1])
        self.assertIn('local_past_private_sentinel',str(self.model.calls[-1]['evidence']))
        self.assertIn('cached_past_private_sentinel',str(self.model.calls[-1]['evidence']))

    def test_shared_and_person_cache_are_pinned_to_space_even_with_same_owner_profile_epoch(self):
        query='Quel budget Luxembourg avions-nous prévu ?'
        self.model.words[1000]=query;self.known_owner();self.settle()
        scope=['space-a'];self.shared.binding_token=lambda:scope[0]
        old_shared=quote('old_space_shared_sentinel : le budget Luxembourg était de 51 euros.',
                         event='old-shared',base_event='old-shared')
        old_person=quote('old_space_person_sentinel : le budget Luxembourg était de 43 euros.',
                         event='old-person',base_event='old-person')
        new_shared=quote('new_space_shared_sentinel : le budget Luxembourg est de 65 euros.',
                         event='new-shared',base_event='new-shared')
        new_person=quote('new_space_person_sentinel : le budget Luxembourg est de 72 euros.',
                         event='new-person',base_event='new-person')
        def caches(space,shared,person):
            c=self.state();c.call_memory_cache.clear()
            c.call_memory_cache[simple(query)]={'at':time.monotonic(),'rows':[shared],'space':space}
            c.call_memory_cache['person:'+simple(query)]={'at':time.monotonic(),'rows':[person],'space':space,
                'scope':'person-associated','profile':c.profile,'epoch':c.epoch}
        self.client.portal.call(caches,'space-a',old_shared,old_person)
        before=(self.state().profile,self.state().epoch)
        with patch.object(self.shared,'local_context',return_value=[]),\
                patch.object(self.shared,'local_person_context',return_value=[]):
            scope[0]='space-b';self.turn(fixture.audio(1000,1400))
            self.assertEqual((self.state().profile,self.state().epoch),before)
            self.assertNotIn('old_space_',str(self.model.calls[-1]['evidence']))
            self.settle();self.client.portal.call(caches,'space-b',new_shared,new_person)
            self.turn(fixture.audio(1000,1400))
            self.assertIn('new_space_shared_sentinel',str(self.model.calls[-1]['evidence']))
            self.assertIn('new_space_person_sentinel',str(self.model.calls[-1]['evidence']))
            self.assertNotIn('old_space_',str(self.model.calls[-1]['evidence']))
            scope[0]=None;self.turn(fixture.audio(1000,1400))
            self.assertNotIn('new_space_',str(self.model.calls[-1]['evidence']))

    def test_old_space_shared_and_person_reads_cannot_repopulate_after_scope_change(self):
        query='Quel budget Luxembourg avions-nous prévu ?'
        self.model.words[1000]=query;self.known_owner();self.settle()
        scope=['space-a'];self.shared.binding_token=lambda:scope[0]
        old_shared=quote('late_old_space_shared_sentinel : le budget Luxembourg était de 51 euros.',
                         event='old-shared',base_event='old-shared')
        new_shared=quote('valid_new_space_shared_sentinel : le budget Luxembourg est de 65 euros.',
                         event='new-shared',base_event='new-shared')
        self.shared.person_rows=[quote('late_old_space_person_sentinel : le budget Luxembourg était de 43 euros.',
                                      event='old-person',base_event='old-person')]
        self.shared.person_started.clear();self.shared.person_release.clear()
        shared_started=threading.Event();release=threading.Event();self.addCleanup(release.set)
        shared_calls=[]
        async def shared_read(call,text,limit=8):
            binding=scope[0];shared_calls.append(binding)
            source=deepcopy(old_shared if binding=='space-a' else new_shared)
            if binding=='space-a':
                shared_started.set()
                while not release.is_set():await asyncio.sleep(.002)
            return [source]
        self.client.portal.call(lambda:self.state().call_memory_cache.clear())
        with patch.object(self.shared,'recall',side_effect=shared_read),\
                patch.object(self.shared,'local_context',return_value=[]),\
                patch.object(self.shared,'local_person_context',return_value=[]):
            self.turn(fixture.audio(1000,1400))
            self.assertTrue(shared_started.wait(1));self.assertTrue(self.shared.person_started.wait(1))
            tasks=list(self.state().call_memory_reads.values());self.assertEqual(len(tasks),2)
            scope[0]='space-b';release.set();self.shared.person_release.set()
            async def finish():await asyncio.wait_for(asyncio.gather(*tasks,return_exceptions=True),1)
            self.client.portal.call(finish)
            self.assertNotIn('late_old_space_',str(self.state().call_memory_cache))
            self.assertEqual(self.state().call_memory_cache,{})
            self.shared.person_rows=[quote('valid_new_space_person_sentinel : le budget Luxembourg est de 72 euros.',
                                          event='new-person',base_event='new-person')]
            self.turn(fixture.audio(1000,1400));self.settle()
            self.turn(fixture.audio(1000,1400))
            evidence=str(self.model.calls[-1]['evidence'])
            self.assertIn('valid_new_space_shared_sentinel',evidence)
            self.assertIn('valid_new_space_person_sentinel',evidence)
            self.assertNotIn('late_old_space_',evidence)
            self.assertIn('space-b',shared_calls)


if __name__=='__main__':unittest.main()
