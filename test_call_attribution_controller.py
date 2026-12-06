"""Provisional per-call attribution integration, with isolated synthetic services.

No microphone, ASR/TTS model, remote memory or paid provider is used. A name
hypothesis never changes the current voice authority or personal journal.
"""
import asyncio
import base64
from copy import deepcopy
import inspect
import math
import hashlib
import os
import struct
import time
import unittest
from unittest.mock import patch

import test_memoire_appel_serveur as controller
import test_overlap_dialogue as fixture
from interlocuteurs import Monde
from serveur import useful_speech
from test_progressive_speakers import DelayedMemory


class AmendableSharedMemory(controller.SharedMemory):
    def __init__(self):super().__init__();self.amendments=[];self.bindings=[]
    def amend(self,call_id,row):self.amendments.append((call_id,deepcopy(row)));return True
    def bind_participant(self,call_id,speaker_id,profile):
        self.bindings.append((call_id,speaker_id,profile));return True
    def local_context(self,call_id,query,limit=8):return []


class CallAttribution(unittest.TestCase):
    setUp=controller.CallMemoryController.setUp
    post=controller.CallMemoryController.post
    new_call=controller.CallMemoryController.new_call
    turn=controller.CallMemoryController.turn
    known_owner=controller.CallMemoryController.known_owner

    def open_app(self,shared=True):
        self.shared=AmendableSharedMemory()
        controller.CallMemoryController.open_app(self,shared)

    def state(self):
        route=next(route for route in self.client.app.routes if route.path=='/api/start')
        return inspect.getclosurevars(route.endpoint).nonlocals['call']

    def row(self,tid):
        return next(row for row in self.state().fil.context(max_events=256) if row['turn_id']==tid)

    def counters(self):
        return tuple(len(items) for items in (self.mem.reads,self.mem.writes,self.mem.compares,self.mem.adds))

    def ready_owner(self):
        self.model.words[1000]='Nous vérifions le renouvellement du forfait Free dans cet appel.'
        self.known_owner();self.client.portal.call(asyncio.sleep,.025)
        self.assertEqual(self.state().shared_focus['speaker_id'],'owner')
        self.model.calls.clear();self.shared.amendments.clear()

    def listen(self,tid='weak',marker=1000,ms=500):
        response=self.post('listen',call_id=self.cid,turn_id=tid,
                           audio=base64.b64encode(fixture.audio(marker,ms)).decode())
        response.raise_for_status();return response.json()

    def assert_pending_owner(self,tid):
        row=self.row(tid)
        self.assertEqual((row['speaker_id'],row['label'],row['verified']),('unknown','Voix non attribuée',False))
        self.assertEqual(row['candidate_speaker_id'],'owner')
        self.assertEqual(row['candidate_label'],self.state().contact)
        self.assertEqual(row['attribution'],'continuity_pending')
        self.assertGreaterEqual(row['attribution_revision'],1)
        return row

    def test_short_clean_capture_keeps_owner_candidate_without_personal_read_write_or_proof(self):
        self.ready_owner();before=self.counters();bindings=len(self.shared.bindings)
        self.model.words[1000]='Parfait, on continue.'
        result=self.listen(ms=500);row=self.assert_pending_owner('weak')
        self.assertEqual(self.model.calls,[]);self.assertEqual(self.counters(),before)
        self.assertEqual(self.journal.run('SELECT heard FROM turns WHERE call_id=? AND turn_id=?',(self.cid,'weak')),[])
        self.assertEqual(self.state().owner_capture_proof,{})
        self.assertFalse(self.state().verified_turn);self.assertNotEqual(self.state().identity,'owner')
        self.assertNotEqual(result['speaker_state'],'known')
        self.assertEqual(len(self.shared.bindings),bindings)
        self.assertEqual(len(self.shared.amendments),1)
        identity,amendment=self.shared.amendments[0]
        self.assertEqual(identity,self.state().conversation_id)
        self.assertEqual((amendment['speaker_id'],amendment['verified']),('unknown',False))
        self.assertEqual(amendment['candidate_speaker_id'],'owner')
        self.assertEqual(amendment['text'],row['text']);self.assertIs(amendment['shared'],True)
        self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(self.shared.amendments))

    def test_short_normal_dialogue_association_stays_shared_and_cannot_recall_private_history(self):
        self.ready_owner();before=self.counters();self.model.words[1000]='Parfait.'
        result=self.turn(fixture.audio(1000,400),tid='brief_dialogue')
        self.assert_pending_owner('brief_dialogue');self.assertEqual(self.counters(),before)
        self.assertFalse(result['speaker_state']=='known')
        call=self.model.calls[-1]
        self.assertEqual((call['history'],call['memories']),([],[]))
        self.assertIsNone(call['speaker']['verified_name'])
        self.assertTrue(call['opts']['guest']);self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(call))

    def test_later_strong_owner_cannot_promote_older_short_quote_or_its_private_journal(self):
        self.ready_owner();self.model.words[1000]='Parfait.';self.listen('weak',ms=300)
        pending=deepcopy(self.assert_pending_owner('weak'));amendments=len(self.shared.amendments)
        self.model.words[1000]='Je reprends distinctement le dossier et les détails du renouvellement.'
        result=self.turn(fixture.audio(1000,1800),tid='later_owner')
        self.assertEqual(result['identity'],'owner')
        self.assertEqual(self.row('weak'),pending)
        self.assertEqual(len(self.shared.amendments),amendments)
        self.assertEqual(self.journal.run('SELECT heard FROM turns WHERE call_id=? AND turn_id=?',(self.cid,'weak')),[])

    def test_same_call_response_uses_heard_shared_thread_after_weak_voice_not_owner_private_memory(self):
        self.ready_owner();self.model.words[1000]='Parfait, gardons ce dossier.'
        self.listen('weak',ms=500);before=self.counters()
        reply=self.post('respond',call_id=self.cid,turn_id='shared_reply');reply.raise_for_status()
        self.assertEqual(reply.json()['speaker_scope'],'call/shared')
        call=self.model.calls[-1]
        self.assertEqual((call['history'],call['memories']),([],[]))
        words=[row['text'] for row in call['shared'] if row['role']=='user']
        self.assertIn('Parfait, gardons ce dossier.',words)
        self.assertTrue(any('forfait Free' in text for text in words))
        weak=next(row for row in call['shared'] if row['turn_id']=='weak')
        self.assertEqual((weak['speaker_id'],weak['verified']),('unknown',False))
        self.assertEqual(weak['candidate_speaker_id'],'owner')
        self.assertNotIn('PRIVATE_OWNER_FIXTURE',str(call));self.assertEqual(self.counters(),before)

    def test_complete_different_declared_handoff_and_overlap_refuse_owner_hypothesis(self):
        cases=('different','declared_other','handoff','overlap','uncertain')
        for index,case in enumerate(cases):
            with self.subTest(case=case):
                if index:self.post('hangup',call_id=self.cid,callback=False);self.new_call()
                self.ready_owner();before=self.counters()
                marker,ms=1000,500;self.model.words[1000]='Parfait.'
                # A complete useful foreign take confirms a change. A short
                # inconclusive fragment no longer erases conversational focus.
                if case=='different':marker,ms=2000,2200
                elif case=='declared_other':self.model.words[1000]='Je m’appelle Alice.'
                elif case=='handoff':self.model.words[1000]='Je te passe Julie.'
                elif case in ('overlap','uncertain'):self.provider.mode=case;marker=4000
                self.listen('barrier_'+str(index),marker,ms)
                self.assertFalse(any(row.get('candidate_speaker_id')=='owner' for row in self.state().fil.context()))
                self.assertFalse(any(row.get('candidate_speaker_id')=='owner' for _,row in self.shared.amendments))
                self.assertEqual(self.state().owner_capture_proof,{})
                self.assertFalse(self.state().verified_turn);self.assertEqual(self.counters(),before)

    def test_short_ambiguous_voice_keeps_only_a_provisional_owner_candidate(self):
        self.ready_owner();before=self.counters();bindings=len(self.shared.bindings)
        self.model.words[3000]='Parfait, poursuivons.'
        def add_competitor():
            vector=(0.,1.)+(0.,)*254
            self.state().worlds.guests['speaker_competitor']=Monde('speaker_competitor',name='Alice',anchor=vector,anchors=[vector])
        self.client.portal.call(add_competitor)
        async def ambiguous(_pcm):return (math.sqrt(.5),math.sqrt(.5))+(0.,)*254
        with patch.object(self.voices,'embed',side_effect=ambiguous):
            result=self.listen('ambiguous',3000,1000)
        self.assert_pending_owner('ambiguous')
        self.assertFalse(self.state().verified_turn)
        self.assertEqual(self.state().owner_capture_proof,{})
        self.assertEqual(self.counters(),before)
        self.assertEqual(len(self.shared.bindings),bindings)
        self.assertEqual(self.journal.run('SELECT heard FROM turns WHERE call_id=? AND turn_id=?',(self.cid,'ambiguous')),[])
        self.assertFalse(result['separated_transcripts'][0]['verified'])
        self.assertEqual(result['separated_transcripts'][0]['speaker_id'],'unknown')
        self.assertIsNone(self.state().voice_tracking['candidate'])
        self.assertEqual(result['conversation_speaker']['speaker_id'],'owner')
        self.assertFalse(result['conversation_speaker']['private_authorized'])
        self.assertEqual(self.model.calls,[])

    def test_retained_same_call_focus_survives_short_focus_timeout_but_new_call_resets(self):
        self.ready_owner();self.client.portal.call(lambda:self.state().shared_focus.update(at=time.monotonic()-121))
        before=self.counters();self.model.words[1000]='Parfait.';result=self.listen('old_short_focus',ms=500)
        self.assert_pending_owner('old_short_focus')
        self.assertEqual(result['conversation_speaker']['speaker_id'],'owner')
        self.assertFalse(result['conversation_speaker']['private_authorized'])
        self.assertFalse(self.state().verified_turn)
        self.assertEqual(self.state().owner_capture_proof,{})
        self.assertEqual(self.counters(),before)
        self.post('hangup',call_id=self.cid,callback=False);self.new_call();self.listen('fresh',ms=500)
        self.assertNotIn('candidate_speaker_id',self.row('fresh'))
        self.assertEqual(self.state().shared_focus,{})
        self.assertIsNone(self.state().focus.snapshot()['speaker_id'])
        self.assertFalse(any(row['turn_id']=='old_short_focus' for row in self.state().fil.context()))


class LateCaptureAttribution(unittest.TestCase):
    post=CallAttribution.post
    new_call=CallAttribution.new_call
    state=CallAttribution.state
    row=CallAttribution.row
    listen=CallAttribution.listen

    def setUp(self):
        env=patch.dict(os.environ,{'LUMA_VOICE_DEADLINE':'.04'})
        env.start();self.addCleanup(env.stop)
        controller.CallMemoryController.setUp(self)

    def open_app(self,shared=True):
        self.mem=DelayedMemory();self.shared=AmendableSharedMemory()
        controller.CallMemoryController.open_app(self,shared)
        self.addCleanup(self.mem.release_voice.set)

    def raw_listen(self,tid,raw):
        response=self.post('listen',call_id=self.cid,turn_id=tid,audio=base64.b64encode(raw).decode())
        response.raise_for_status();return response.json()

    def qualified(self):
        endpoint=next(route.endpoint for route in self.client.app.routes if route.path=='/api/listen')
        check=inspect.getclosurevars(endpoint).nonlocals['check_sample']
        identify=inspect.getclosurevars(check).nonlocals['identify']
        native=inspect.getclosurevars(identify).nonlocals['native_check']
        return inspect.getclosurevars(native).nonlocals['qualified_voice']

    def finish_native(self,c=None,tasks=None):
        c=c or self.state();tasks=list(c.native_checks.values()) if tasks is None else tasks
        self.mem.release_voice.set()
        async def finish():
            if tasks:await asyncio.wait_for(asyncio.gather(*tasks,return_exceptions=True),1)
            if c.anchor_task:await asyncio.wait_for(asyncio.shield(c.anchor_task),1)
        self.client.portal.call(finish)

    def authority(self):
        c=self.state()
        return (c.identity,c.profile,c.worlds.active,c.name,c.epoch,c.verified_turn,deepcopy(c.owner_capture_proof))

    def assert_no_personal_operations(self):
        self.assertEqual((self.mem.reads,self.mem.writes,self.mem.adds),([],[],[]))
        self.assertEqual(self.journal.run('SELECT heard FROM turns WHERE call_id=?',(self.cid,)),[])

    def test_exact_late_clean_capture_corrects_only_old_row_after_guest_takes_over(self):
        first='Une proposition publique pour notre dossier Luxembourg.'
        self.model.words[1000]=first
        raw=fixture.audio(1000,3600)+bytes(400*32)
        result=self.raw_listen('late_capture',raw)
        self.assertTrue(self.mem.entered.is_set());self.assertNotEqual(result['speaker_state'],'known')
        take=self.state().voice_takes['late_capture'];clip,_=useful_speech(raw)
        self.assertEqual(take['digest'],hashlib.sha256(clip).hexdigest())
        self.assertEqual(take['raw_digest'],hashlib.sha256(raw).hexdigest())
        self.assertNotEqual(take['digest'],take['raw_digest'])
        self.assertTrue(take['frozen']);self.assertTrue(take['eligible'])
        self.assertEqual(next(iter(self.state().native_checks))[1],'late_capture')
        self.model.words[2000]='Je m’appelle Alice, je prends le relais.'
        self.listen('guest_now',2000,1200)
        authority=self.authority();self.assertEqual(authority[0],'guest')
        guest=deepcopy(self.row('guest_now'));self.finish_native()
        corrected=self.row('late_capture')
        self.assertEqual((corrected['speaker_id'],corrected['verified'],corrected['text']),('owner',True,first))
        self.assertEqual(self.authority(),authority);self.assertEqual(self.row('guest_now'),guest)
        self.assertFalse(self.state().verified_turn);self.assertEqual(self.state().owner_capture_proof,{})
        amendment=next(row for _,row in self.shared.amendments if row['text']==first)
        self.assertEqual((amendment['speaker_id'],amendment['verified']),('owner',True))
        self.assertEqual(amendment['attribution_revision'],corrected['attribution_revision'])
        self.assertEqual(self.state().speaker_updates['late_capture']['source'],'native_full_utterance')
        self.assert_no_personal_operations()
        response=self.post('respond',call_id=self.cid,turn_id='guest_response');response.raise_for_status()
        self.assertEqual(response.json()['speaker_scope'],'call/shared')
        self.assertEqual((self.model.calls[-1]['history'],self.model.calls[-1]['memories']),([],[]))
        self.assertIsNone(self.model.calls[-1]['speaker']['verified_name'])
        self.assert_no_personal_operations()

    def test_prefix_native_receipt_cannot_confirm_a_longer_capture(self):
        self.mem.gated=False;self.mem.accept=False
        raw=fixture.audio(1000,3600);self.raw_listen('whole',raw)
        before=self.authority();self.mem.accept=True
        prefix=fixture.audio(1000,1800)
        self.client.portal.call(self.qualified(),self.state(),prefix,'owner','whole')
        self.client.portal.call(asyncio.sleep,0)
        self.assertFalse(self.row('whole')['verified']);self.assertNotEqual(self.row('whole')['speaker_id'],'owner')
        self.assertEqual(self.authority(),before);self.assertEqual(self.shared.amendments,[])
        self.assertNotIn('native_profile',self.state().voice_takes['whole'])
        self.assert_no_personal_operations()

    def test_raw_changed_request_and_wrong_raw_provenance_cannot_promote_original(self):
        raw=fixture.audio(1000,3600)+bytes(400*32);self.raw_listen('raw_bound',raw)
        before=self.authority();heard=deepcopy(self.row('raw_bound'))
        changed=self.post('listen',call_id=self.cid,turn_id='raw_bound',
                          audio=base64.b64encode(raw+bytes(400*32)).decode())
        self.assertEqual(changed.status_code,409);self.assertEqual(self.row('raw_bound'),heard)
        self.assertEqual(self.mem.compares,[len(useful_speech(raw)[0])])
        # Simulate a stale receipt record claiming another raw take while its
        # VAD payload happens to be identical. Immutable Fil binding must win.
        self.client.portal.call(lambda:self.state().voice_takes['raw_bound'].update(
            raw_digest=hashlib.sha256(raw+bytes(400*32)).hexdigest()))
        self.finish_native()
        self.assertEqual(self.row('raw_bound'),heard);self.assertEqual(self.authority(),before)
        self.assertEqual(self.shared.amendments,[]);self.assert_no_personal_operations()

    def test_exact_owner_receipt_cannot_override_a_declared_other_person(self):
        self.mem.gated=False;self.model.words[1000]='Je m’appelle Alice, je prends le relais.'
        raw=fixture.audio(1000,3600);self.raw_listen('declared',raw)
        before=self.authority();row=deepcopy(self.row('declared'))
        self.assertFalse(self.state().voice_takes['declared']['eligible'])
        self.client.portal.call(self.qualified(),self.state(),useful_speech(raw)[0],'owner','declared')
        self.client.portal.call(asyncio.sleep,0)
        self.assertEqual(self.row('declared'),row);self.assertEqual(self.authority(),before)
        self.assertFalse(row['verified']);self.assertNotEqual(row['speaker_id'],'owner')
        self.assertEqual(self.shared.amendments,[]);self.assert_no_personal_operations()

    def test_late_accepted_old_capture_cannot_relabel_reused_turn_in_new_call(self):
        self.mem.ignore_cancel=True;self.model.words[1000]='Un ancien propos synthétique.'
        self.raw_listen('reused',fixture.audio(1000,3600))
        old=self.state();tasks=list(old.native_checks.values());self.assertTrue(tasks)
        self.post('hangup',call_id=self.cid,callback=False).raise_for_status()
        self.mem.gated=False;self.mem.accept=False;self.new_call()
        self.model.words[1000]='Un nouveau propos dans un nouvel appel.'
        self.raw_listen('reused',fixture.audio(1000,3600))
        row=deepcopy(self.row('reused'));before=self.authority();amendments=len(self.shared.amendments)
        self.finish_native(old,tasks)
        self.assertEqual(self.row('reused'),row);self.assertEqual(self.authority(),before)
        self.assertFalse(row['verified']);self.assertEqual(len(self.shared.amendments),amendments)
        self.assertEqual(self.state().speaker_updates,{})
        self.assert_no_personal_operations()

    def test_profile_changed_before_native_receipt_refuses_late_confirmation(self):
        self.raw_listen('profile_guard',fixture.audio(1000,3600))
        row=deepcopy(self.row('profile_guard'));before=self.authority()
        self.mem.profile='other_profile';self.finish_native()
        self.assertEqual(self.row('profile_guard'),row);self.assertEqual(self.authority(),before)
        self.assertEqual(self.shared.amendments,[]);self.assert_no_personal_operations()


if __name__=='__main__':unittest.main()
