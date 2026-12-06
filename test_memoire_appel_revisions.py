"""Durable shared-call quotes and signed attribution revisions; fake Cloud only."""
import asyncio
from contextlib import suppress
import json
import hashlib
from pathlib import Path
import stat
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import memoire_appel as module
from memoire_appel import MemoireAppel
import test_memoire_appel as fixtures


def heard(sequence=1,**extra):return fixtures.row(sequence,**extra)


class AttributionProjection(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='luma-call-revisions-');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.backend=fixtures.Backend();self.memory=MemoireAppel(self.root,self.backend)
        await self.memory.start();self.addAsyncCleanup(self.memory.close,0)

    async def tick(self):
        self.memory._next_submit=self.memory._next_poll=0
        await asyncio.to_thread(self.memory._tick)

    async def settle(self,call='call-a',count=1):
        for _ in range(10):
            await self.tick()
            if self.memory.status(call).get('confirmed',0)>=count:return
        self.fail('Synthetic native receipts did not settle.')

    async def restart(self):
        await self.memory.close(0)
        self.memory=MemoireAppel(self.root,self.backend);await self.memory.start()
        self.addAsyncCleanup(self.memory.close,0)

    async def test_candidate_correction_is_separate_signed_idempotent_document(self):
        original=heard(speaker_id='unknown',label='Voix non attribuée')
        self.assertTrue(self.memory.enqueue('call-a',original))
        initial=self.memory.local_context('call-a','question')[0]
        self.assertFalse(initial['cloud_confirmed']);self.assertFalse(initial['durable'])
        correction={**original,'candidate_speaker_id':'owner','candidate_label':'Caller',
                    'attribution':'continuity_pending','attribution_revision':1}
        with patch.object(self.memory,'_db',side_effect=AssertionError('caller disk access')):
            self.assertTrue(self.memory.amend('call-a',correction))
        self.assertFalse(self.memory.amend('call-a',correction));await self.settle(count=2)
        quote=self.memory.local_context('call-a','question')[0]
        self.assertEqual((quote['speaker_id'],quote['candidate_speaker_id']),('unknown','owner'))
        self.assertTrue(quote['provisional']);self.assertFalse(quote['identity_authorization'])
        self.assertEqual(quote['attribution_revision'],1);self.assertEqual(quote['origin'],'local_call')
        self.assertTrue(quote['cloud_confirmed']);self.assertTrue(quote['durable'])
        documents=list(next(iter(self.backend.contents.values())).values())
        self.assertEqual(len(documents),2)
        base=json.loads(documents[0]);revision=json.loads(documents[1])
        self.assertEqual(base['speaker_id'],'unknown');self.assertNotEqual(base['event'],revision['event'])
        self.assertEqual(revision['base_event'],base['event']);self.assertEqual(base['text'],revision['text'])
        native=await self.memory.recall('call-a','question',limit=10)
        self.assertEqual(len(native),1);self.assertEqual(native[0]['attribution_revision'],1)

    async def test_exact_late_attribution_remains_historical_quote_not_identity_authorization(self):
        original=heard(speaker_id='unknown',label='Voix non attribuée')
        self.memory.enqueue('call-a',original)
        self.memory.amend('call-a',{**original,'attribution_revision':1,'candidate_speaker_id':'owner',
                                    'candidate_label':'Caller','attribution':'continuity_pending'})
        self.assertTrue(self.memory.amend('call-a',{**original,'speaker_id':'owner','label':'Caller',
                                                  'verified':True,'attribution_revision':2,'attribution':'native_exact'}))
        await self.settle(count=3)
        result=(await self.memory.recall('call-a','question',limit=10))[0]
        self.assertEqual(result['speaker_id'],'owner');self.assertFalse(result['provisional'])
        self.assertFalse(result['identity_authorization']);self.assertEqual(result['attribution_revision'],2)
        self.assertFalse(self.memory.amend('call-a',{**original,'attribution_revision':1}))

    async def test_amend_cannot_invent_original_or_change_heard_words_or_source(self):
        original=heard()
        self.assertFalse(self.memory.amend('missing',{**original,'attribution_revision':1}))
        self.memory.enqueue('call-a',original)
        for change in ({'text':'INVENTED_TEXT'},{'source':'separated_audio'},{'audio':b'forbidden'},
                       {'delivery':'generated'},{'attribution_revision':0},{'candidate_speaker_id':123}):
            row={**original,'attribution_revision':1,**change}
            self.assertFalse(self.memory.amend('call-a',row),change)
        self.assertEqual(self.memory.local_context('call-a','question')[0]['text'],original['text'])
        self.assertEqual(self.backend.calls,[])

    async def test_projection_and_hashed_binding_survive_payload_redaction_and_restart(self):
        original=heard(speaker_id='unknown',label='Voix non attribuée',candidate_speaker_id='owner',candidate_label='Caller',attribution='continuity_pending')
        self.memory.enqueue('call-a',original)
        self.assertTrue(self.memory.bind_participant('call-a','owner','PRIVATE_PROFILE_SENTINEL'))
        await self.settle()
        with self.memory._db() as db:
            self.assertIsNone(db.execute('SELECT payload FROM events').fetchone()[0])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM call_projection').fetchone()[0],1)
        await self.restart();before=len(self.backend.calls)
        local=self.memory.local_context('call-a','question')
        self.assertEqual(len(local),1);self.assertTrue(local[0]['cloud_confirmed']);self.assertTrue(local[0]['durable'])
        self.assertEqual(len(self.backend.calls),before)
        own=await self.memory.recall_person('PRIVATE_PROFILE_SENTINEL','question')
        self.assertEqual(len(own),1);self.assertEqual(own[0]['speaker_id'],'unknown')
        self.assertEqual(own[0]['candidate_speaker_id'],'owner');self.assertFalse(own[0]['identity_authorization'])
        self.assertNotIn(b'PRIVATE_PROFILE_SENTINEL',self.memory.path.read_bytes())
        self.assertEqual(stat.S_IMODE(self.memory.path.stat().st_mode),0o600)

    async def test_person_default_partition_and_opt_in_shared_call_never_scan_unbound_call(self):
        self.memory.enqueue('call-a',heard(1,text='OWNER_CANDIDATE_QUOTE',speaker_id='unknown',label='Voix non attribuée',candidate_speaker_id='owner',candidate_label='Caller',attribution='continuity_pending'))
        self.memory.enqueue('call-a',heard(2,text='OTHER_SHARED_QUOTE',speaker_id='speaker_guest'))
        self.memory.enqueue('call-a',heard(3,text='OTHER_REPLY',speaker_id='luma',role='assistant',delivery='played'))
        self.memory.enqueue('call-a',heard(4,text='OWNER_QUOTE',speaker_id='owner',verified=True))
        self.memory.enqueue('call-a',heard(5,text='OWNER_REPLY',speaker_id='luma',role='assistant',delivery='played'))
        self.memory.enqueue('unbound-call',heard(1,text='FOREIGN_UNBOUND_SENTINEL',speaker_id='owner',verified=True))
        self.memory.bind_participant('call-a','owner','profile-a')
        await self.settle(count=5);await self.settle('unbound-call')
        own=await self.memory.recall_person('profile-a','QUOTE REPLY',limit=10)
        self.assertEqual({row['text'] for row in own},{'OWNER_CANDIDATE_QUOTE','OWNER_QUOTE','OWNER_REPLY'})
        shared=await self.memory.recall_person('profile-a','QUOTE REPLY',limit=10,include_shared=True)
        self.assertEqual(len(shared),5);self.assertNotIn('FOREIGN_UNBOUND_SENTINEL',str(shared))
        self.assertEqual(await self.memory.recall_person('profile-unbound','QUOTE',include_shared=True),[])
        self.assertTrue(all(not row['identity_authorization'] for row in shared))

    async def test_binding_tamper_fails_closed_after_restart(self):
        self.memory.enqueue('call-a',heard(speaker_id='owner'));self.memory.bind_participant('call-a','owner','profile-a')
        await self.settle()
        with self.memory._db() as db:db.execute("UPDATE call_participants SET speaker_id='foreign_speaker'")
        await self.restart();before=len(self.backend.calls)
        self.assertEqual(await self.memory.recall_person('profile-a','question',include_shared=True),[])
        self.assertEqual(len(self.backend.calls),before)

    async def test_legacy_v1_cloud_read_can_rebuild_local_projection_without_sdk_write(self):
        self.memory.enqueue('call-a',heard());await self.settle()
        with self.memory._db() as db:db.execute('DELETE FROM call_projection')
        await self.restart();self.assertEqual(self.memory.local_context('call-a','question'),[])
        writes=sum(call[0]=='write' for call in self.backend.calls)
        self.assertTrue(await self.memory.recall('call-a','question'))
        await self.tick();await self.restart()
        self.assertTrue(self.memory.local_context('call-a','question'))
        self.assertEqual(sum(call[0]=='write' for call in self.backend.calls),writes)

    async def test_local_latest_revision_wins_over_ranked_cloud_original_without_false_confirmation(self):
        original=heard(speaker_id='unknown',label='Voix non attribuée')
        self.memory.enqueue('call-a',original);self.memory.bind_participant('call-a','owner','profile-a')
        await self.settle()
        self.memory.amend('call-a',{**original,'speaker_id':'owner','verified':True,'attribution_revision':1})
        self.backend.result_override=lambda result:{**result,'evidence':result['evidence'][:1]}
        result=await self.memory.recall_person('profile-a','question')
        self.assertEqual(result[0]['speaker_id'],'owner');self.assertEqual(result[0]['origin'],'local_call')
        self.assertFalse(result[0]['cloud_confirmed']);self.assertFalse(result[0]['identity_authorization'])

    async def test_expiry_and_forget_close_projection_partitions_without_automatic_remote_purge(self):
        self.memory.enqueue('call-a',heard(speaker_id='owner'));self.memory.bind_participant('call-a','owner','profile-a')
        await self.settle();key=self.memory._key('call-a')
        with self.memory._lock:self.memory._states[key]['created']-=module.TTL+1
        self.assertEqual(self.memory.local_context('call-a','question'),[])
        self.assertEqual(await self.memory.recall_person('profile-a','question',include_shared=True),[])
        self.assertFalse(any(call[0]=='purge' for call in self.backend.calls))
        self.assertTrue(await self.memory.forget('call-a'))
        with self.memory._db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM call_projection').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM call_participants').fetchone()[0],0)

    async def test_correction_queue_is_bounded_and_refused_revision_does_not_change_projection(self):
        original=heard();self.memory.enqueue('call-a',original)
        for revision in range(1,module.MAX_QUEUE):
            self.assertTrue(self.memory.amend('call-a',{**original,'attribution_revision':revision}))
        self.assertFalse(self.memory.amend('call-a',{**original,'attribution_revision':module.MAX_QUEUE}))
        self.assertEqual(self.memory.local_context('call-a','question')[0]['attribution_revision'],module.MAX_QUEUE-1)
        self.assertEqual(self.backend.calls,[])

    async def test_person_recall_is_limited_to_eight_bound_call_entities(self):
        for index in range(10):
            call='bound-'+str(index);self.memory.enqueue(call,heard(text='OWN_QUOTE_'+str(index),speaker_id='owner'))
            self.memory.bind_participant(call,'owner','profile-a')
            with self.memory._lock:self.memory._states[self.memory._key(call)]['created']=time.time()-index
        for _ in range(12):await self.tick()
        self.backend.calls.clear()
        result=await self.memory.recall_person('profile-a','OWN_QUOTE',limit=10,include_shared=True)
        self.assertEqual(len(result),8)
        self.assertEqual(sum(call[0]=='recall' for call in self.backend.calls),8)

    async def test_tampered_signed_projection_and_cloud_correction_never_override_original(self):
        original=heard(speaker_id='unknown',label='Voix non attribuée')
        self.memory.enqueue('call-a',original)
        self.memory.amend('call-a',{**original,'speaker_id':'owner','verified':True,'attribution_revision':1})
        await self.settle(count=2)
        with self.memory._db() as db:
            identity,payload=db.execute('SELECT id,payload FROM call_projection WHERE revision=1').fetchone()
            body=json.loads(payload);body['text']='TAMPERED_FOREIGN_SENTINEL'
            db.execute('UPDATE call_projection SET payload=? WHERE id=?',(json.dumps(body),identity))
        await self.restart()
        local=self.memory.local_context('call-a','question')
        self.assertEqual(local[0]['speaker_id'],'unknown');self.assertNotIn('TAMPERED_FOREIGN_SENTINEL',str(local))
        def altered(result):
            for proof in result['evidence']:
                body=json.loads(proof['excerpt'])
                if body.get('kind')=='attribution':
                    body['speaker_id']='foreign_person';proof['excerpt']=json.dumps(body)
            return result
        self.backend.result_override=altered
        cloud=await self.memory.recall('call-a','question')
        self.assertEqual(cloud[0]['speaker_id'],'unknown')
        self.assertEqual(self.memory.status('call-a')['recall_skipped'],1)

    async def test_spool_failure_does_not_claim_durable_or_cloud_confirmed_quote(self):
        self.memory._task.cancel()
        with suppress(asyncio.CancelledError):await self.memory._task
        self.memory._task=None
        def finish_initial_tick():
            with self.memory._writer_lock:pass
        await asyncio.to_thread(finish_initial_tick)
        self.memory.enqueue('call-a',heard())
        with patch.object(self.memory,'_db',side_effect=OSError('synthetic disk unavailable')):
            with self.assertRaises(OSError):await asyncio.to_thread(self.memory._tick)
        local=self.memory.local_context('call-a','question')[0]
        self.assertFalse(local['durable']);self.assertFalse(local['cloud_confirmed'])
        self.assertEqual(self.backend.calls,[])

    async def test_failed_remote_purge_does_not_reopen_local_quotes_or_claim_success(self):
        self.memory.enqueue('call-a',heard(speaker_id='owner'));self.memory.bind_participant('call-a','owner','profile-a')
        await self.settle()
        with patch.object(self.backend,'purge',side_effect=RuntimeError('synthetic scope denied')):
            self.assertFalse(await self.memory.forget('call-a'))
        self.assertEqual(self.memory.status('call-a')['last_error'],'purge_unconfirmed')
        self.assertEqual(self.memory.local_context('call-a','question'),[])
        self.assertEqual(await self.memory.recall_person('profile-a','question',include_shared=True),[])

    async def test_provisional_candidate_cannot_claim_verified_identity_or_bind_every_unknown_voice(self):
        candidate=heard(speaker_id='unknown',label='Voix non attribuée',candidate_speaker_id='owner',
                        candidate_label='Caller',attribution='continuity_pending')
        for change in ({'speaker_id':'owner'},{'verified':True},{'source':'separated_audio'},
                       {'attribution':'verified'},{'candidate_speaker_id':'unknown'},
                       {'candidate_label':'  '},{'label':'A confirmed name'}):
            self.assertFalse(self.memory.enqueue('call-a',{**candidate,**change}),change)
        self.assertTrue(self.memory.enqueue('call-a',candidate))
        for speaker in ('unknown','uncertain','unassigned','luma'):
            self.assertFalse(self.memory.bind_participant('call-a',speaker,'profile-a'))

    async def test_call_start_provenance_is_numeric_utc_and_not_claimed_as_utterance_time(self):
        self.memory.enqueue('call-a',heard(speaker_id='owner'));self.memory.bind_participant('call-a','owner','profile-a')
        await self.settle()
        local=self.memory.local_context('call-a','question')[0]
        person=(await self.memory.recall_person('profile-a','question'))[0]
        for row in (local,person):
            self.assertIsInstance(row['conversation_started_at'],float)
            self.assertLess(abs(row['conversation_started_at']-time.time()),5)
            self.assertEqual(row['time_scope'],'conversation_start_only')
            self.assertTrue(row['call_token']);self.assertNotIn('event_time',row)

    async def test_local_person_projection_is_immediate_without_sdk_or_database_access(self):
        self.memory.enqueue('call-a',heard(1,text='OWNER_QUOTE',speaker_id='owner',verified=True))
        self.memory.enqueue('call-a',heard(2,text='GUEST_QUOTE',speaker_id='speaker_guest'))
        self.memory.bind_participant('call-a','owner','profile-a')
        with patch.object(self.memory,'_db',side_effect=AssertionError('caller DB access')),patch.object(self.backend,'recall',side_effect=AssertionError('caller SDK access')):
            own=self.memory.local_person_context('profile-a','QUOTE')
            shared=self.memory.local_person_context('profile-a','QUOTE',include_shared=True)
        self.assertEqual([row['text'] for row in own],['OWNER_QUOTE'])
        self.assertEqual({row['text'] for row in shared},{'OWNER_QUOTE','GUEST_QUOTE'})
        self.assertTrue(all(row['origin']=='local_call' and not row['identity_authorization'] for row in shared))
        self.assertEqual(self.memory.local_person_context('foreign-profile','QUOTE',include_shared=True),[])

    async def test_local_and_person_quotes_fail_closed_immediately_when_configured_space_changes(self):
        self.memory.enqueue('call-a',heard(speaker_id='owner'));self.memory.bind_participant('call-a','owner','profile-a')
        await self.settle();before=len(self.backend.calls);old=self.backend.space_id
        self.backend.space_id='mem_'+'f'*32
        self.assertEqual(self.memory.local_context('call-a','question'),[])
        self.assertEqual(self.memory.local_person_context('profile-a','question',include_shared=True),[])
        self.assertEqual(await self.memory.recall_person('profile-a','question',include_shared=True),[])
        self.assertFalse(self.memory.bind_participant('call-a','owner','same-profile-in-new-space'))
        self.assertEqual(len(self.backend.calls),before)
        self.backend.space_id=old
        self.assertTrue(self.memory.local_person_context('profile-a','question'))

    async def test_unsubmitted_state_is_pinned_before_first_native_write(self):
        self.memory.enqueue('call-a',heard(speaker_id='owner'));self.memory.bind_participant('call-a','owner','profile-a')
        key=self.memory._key('call-a');old=self.backend.space_id
        self.assertIsNotNone(self.memory._states[key]['binding'])
        self.backend.space_id='mem_'+'f'*32
        self.assertEqual(self.memory.local_context('call-a','question'),[])
        self.assertEqual(self.memory.local_person_context('profile-a','question'),[])
        await self.tick();self.assertEqual(self.backend.calls,[])
        self.backend.space_id=old

    async def test_space_change_during_native_wait_cannot_fall_back_to_old_local_projection(self):
        self.memory.enqueue('call-a',heard(speaker_id='owner'));self.memory.bind_participant('call-a','owner','profile-a')
        await self.settle();started=threading.Event();release=threading.Event();recall=self.backend.recall
        def delayed(*args):
            started.set();release.wait(1);return recall(*args)
        with patch.object(self.backend,'recall',side_effect=delayed):
            task=asyncio.create_task(self.memory.recall_person('profile-a','question',include_shared=True))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait,1))
                self.backend.space_id='mem_'+'f'*32;release.set()
                self.assertEqual(await task,[])
            finally:release.set()

    async def test_newer_bound_call_wins_equal_relevance_before_old_large_sequence(self):
        self.memory.enqueue('older-call',heard(300,text='QUESTION_QUOTE_OLDER',speaker_id='owner'))
        self.memory.enqueue('newer-call',heard(10,text='QUESTION_QUOTE_NEWER',speaker_id='owner'))
        self.memory.bind_participant('older-call','owner','profile-a')
        self.memory.bind_participant('newer-call','owner','profile-a')
        with self.memory._lock:
            self.memory._states[self.memory._key('older-call')]['created']=time.time()-300
            self.memory._states[self.memory._key('newer-call')]['created']=time.time()-30
        selected=self.memory.local_person_context('profile-a','QUESTION QUOTE',limit=1)
        self.assertEqual(selected[0]['text'],'QUESTION_QUOTE_NEWER')

    async def test_close_zero_joins_active_writer_before_returning_or_directory_cleanup(self):
        # Isolate a fresh lifecycle so the real background thread is inside a
        # controlled SQL/write operation when shutdown cancels its asyncio runner.
        await self.memory.close(0)
        started=threading.Event();release=threading.Event();finished=threading.Event();writes=[]
        original=self.memory._tick
        def held_tick():
            started.set();release.wait(2)
            try:original();writes.append('committed')
            finally:finished.set()
        with patch.object(self.memory,'_tick',side_effect=held_tick):
            await self.memory.start()
            self.assertTrue(await asyncio.to_thread(started.wait,1))
            closing=asyncio.create_task(self.memory.close(0))
            try:
                await asyncio.sleep(.01)
                self.assertFalse(closing.done());self.assertFalse(finished.is_set())
                release.set();await asyncio.wait_for(closing,1)
                self.assertTrue(finished.is_set());self.assertEqual(writes,['committed'])
                self.assertIsNone(self.memory._tick_task)
                # Removing the directory immediately is safe once close returns.
                import shutil
                shutil.rmtree(self.memory.root)
                self.assertFalse(self.memory.root.exists())
                await asyncio.sleep(0)
                self.assertFalse(self.memory.root.exists())
            finally:
                release.set()
                if not closing.done():await closing

    async def test_ranked_native_original_uses_latest_local_revision_outside_local_top_eight(self):
        original=heard(1,speaker_id='unknown',label='Voix non attribuée')
        self.memory.enqueue('call-a',original);await self.settle()
        self.backend.complete=False;self.backend.job_status='pending'
        self.assertTrue(self.memory.amend('call-a',{**original,'speaker_id':'owner','label':'Caller',
                                                  'verified':True,'attribution_revision':1}))
        for sequence in range(2,12):self.memory.enqueue('call-a',heard(sequence,text='Le budget a un nouveau montant.'))
        self.assertFalse(any(row['sequence']==1 for row in self.memory.local_context('call-a','budget',limit=8)))
        self.backend.result_override=lambda result:{**result,'evidence':result['evidence'][:1]}
        result=await self.memory.recall('call-a','budget')
        self.assertEqual(len(result),1);quote=result[0]
        self.assertEqual((quote['speaker_id'],quote['attribution_revision']),('owner',1))
        self.assertEqual(quote['text'],original['text']);self.assertEqual(quote['origin'],'local_call')
        self.assertFalse(quote['cloud_confirmed']);self.assertFalse(quote['identity_authorization'])
        self.assertNotIn('evidence_id',quote)
        self.assertRegex(quote['native_base_evidence_id'],r'^ev_[a-f0-9]{32}$')
        self.assertEqual(quote['native_base_attribution_revision'],0)
        self.assertTrue(self.memory._parse(self.memory._key('call-a'),{key:value for key,value in quote.items() if key in module.FIELDS_V2}))

    async def test_public_binding_token_tracks_scope_and_fails_closed_without_sdk_or_key_output(self):
        expected=hashlib.sha256(self.backend.space_id.encode()).hexdigest()
        before=len(self.backend.calls)
        self.assertEqual(self.memory.binding_token(),expected)
        self.backend.space_id='mem_'+'f'*32
        self.assertNotEqual(self.memory.binding_token(),expected)
        with patch.object(type(self.backend),'space_id',new=property(lambda _self:(_ for _ in ()).throw(OSError('synthetic config failure')))):
            self.assertIsNone(self.memory.binding_token())
            self.assertEqual(self.memory.local_person_context('profile-a','question'),[])
        self.backend.space_id=123
        self.assertIsNone(self.memory.binding_token())
        self.assertEqual(len(self.backend.calls),before)


if __name__=='__main__':unittest.main()
