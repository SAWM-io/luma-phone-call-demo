"""Synthetic call worlds only. SDK transport tests use MockTransport, never live HTTP."""
import asyncio
import hashlib
import json
from pathlib import Path
import stat
import tempfile
import time
import unittest
from unittest.mock import patch

import httpx
import memoire_appel as module
from memoire_appel import BasiraAppel, MemoireAppel


class Backend:
    space_id='mem_'+'a'*32
    def __init__(self):
        self.entities={};self.contents={};self.jobs={};self.calls=[]
        self.complete=True;self.receipt_override={};self.result_override=None;self.job_status='completed'
    def create(self,token):
        self.calls.append(('create',token))
        entity=self.entities.setdefault(token,'ent_'+hashlib.sha256(token.encode()).hexdigest()[:32])
        return {'entity_id':entity,'memory_space_id':self.space_id}
    def write(self,entity,events,key):
        self.calls.append(('write',entity,events,key))
        for event in events:
            content=self.contents.setdefault(entity,{})
            if event['event_id'] in content and content[event['event_id']]!=event['content']:raise RuntimeError('conflict')
            content[event['event_id']]=event['content']
        job='job_'+hashlib.sha256(key.encode()).hexdigest()[:32];self.jobs[job]=entity
        return [{'entity_id':entity,'memory_space_id':self.space_id,'job_id':job,
                 'status':'completed' if self.complete else 'pending',**self.receipt_override}]
    def job(self,identity):
        self.calls.append(('job',identity))
        return {'job_id':identity,'entity_id':self.jobs[identity],'memory_space_id':self.space_id,'status':self.job_status}
    def recall(self,entity,query,limit):
        self.calls.append(('recall',entity,query,limit))
        result={'schema':'basira-tsst-evidence/v1','entity_id':entity,'memory_space_id':self.space_id,
                'evidence':[{'evidence_id':'ev_'+hashlib.sha256(k.encode()).hexdigest()[:32],
                             'integrity_verified':True,'excerpt':v} for k,v in list(self.contents.get(entity,{}).items())[:limit]]}
        return self.result_override(result) if self.result_override else result
    def purge(self,entity,key):
        self.calls.append(('purge',entity,key));self.contents.pop(entity,None)
        return {'entity_id':entity,'memory_space_id':self.space_id,'purge_receipt':'pgr_'+'f'*32}


def row(sequence=1,text='Une question de cet appel.',**extra):
    return {'sequence':sequence,'turn_id':str(sequence),'speaker_id':'speaker_synthetic',
            'label':'Invité de test','role':'user','text':text,'source':'live_call',
            'delivery':'heard','verified':False,'shared':True,**extra}


class CallMemory(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.backend=Backend();self.memory=MemoireAppel(self.root,self.backend)
        await self.memory.start();self.addAsyncCleanup(self.memory.close,0)
    async def tick(self):
        self.memory._next_submit=self.memory._next_poll=0
        await asyncio.to_thread(self.memory._tick)
    async def settle(self,key='call-a',n=1):
        for _ in range(10):
            await self.tick()
            if self.memory.status(key).get('confirmed',0)>=n:return
            await asyncio.sleep(.005)

    async def test_enqueue_is_ram_only_and_sources_are_explicit(self):
        with patch.object(self.memory,'_db',side_effect=AssertionError('caller disk access')):
            self.assertTrue(self.memory.enqueue('call-a',row()))
        self.assertEqual(self.backend.calls,[])
        for bad in [row(shared=False),row(source='owner_memory'),row(delivery='generated'),
                    row(role='assistant',delivery='unplayed'),row(memories=['PRIVATE_SENTINEL']),row(audio=b'pcm')]:
            self.assertFalse(self.memory.enqueue('call-a',bad))
        await self.settle()
        self.assertEqual(self.memory.status('call-a')['confirmed'],1)
        self.assertEqual(stat.S_IMODE(self.memory.path.stat().st_mode),0o600)

    async def test_call_worlds_recall_only_their_own_signed_heard_events(self):
        self.memory.enqueue('call-a',row(text='Le sujet A appartient à cet appel.'))
        self.memory.enqueue('call-b',row(text='Le sujet B appartient à un autre appel.'))
        await self.settle();await self.settle('call-b')
        self.assertEqual(len(self.backend.entities),2)
        result=await self.memory.recall('call-a','Quel était le sujet ?')
        self.assertEqual([r['text'] for r in result],['Le sujet A appartient à cet appel.'])
        self.assertTrue(result[0]['provisional']);self.assertFalse(result[0]['identity_authorization'])
        self.assertEqual(result[0]['origin'],'basira_call')
        self.assertNotIn('secret',json.dumps(self.memory.status('call-a')))

    async def test_verified_live_voice_only_and_played_assistant_policy(self):
        self.memory.enqueue('call-a',row(1,verified=True))
        self.memory.enqueue('call-a',row(2,source='separated_audio',verified=True))
        self.memory.enqueue('call-a',row(3,role='assistant',speaker_id='luma',label='Luma',delivery='played'))
        await self.settle(n=3)
        result=await self.memory.recall('call-a','reprends',limit=8)
        self.assertEqual([r['provisional'] for r in result],[False,True,True])
        self.assertEqual([r['delivery'] for r in result],['heard','heard','played'])

    async def test_chunk_ids_are_stable_across_retries_and_restart(self):
        event=row(text='x'*1200)
        self.assertTrue(self.memory.enqueue('call-a',event));self.assertFalse(self.memory.enqueue('call-a',event))
        await self.settle(n=3)
        original={entity:dict(values) for entity,values in self.backend.contents.items()}
        await self.memory.close(0)
        self.memory=MemoireAppel(self.root,self.backend);await self.memory.start()
        self.addAsyncCleanup(self.memory.close,0)
        self.memory.enqueue('call-a',event);await self.tick()
        self.assertEqual(self.backend.contents,original)
        result=await self.memory.recall('call-a','x')
        self.assertEqual(len(result),3);self.assertTrue(all(len(r['text'])<=500 for r in result))

    async def test_attribution_cannot_be_changed_under_a_stable_event_id(self):
        self.memory.enqueue('call-a',row());await self.settle()
        self.assertFalse(self.memory.enqueue('call-a',row(label='Another name',speaker_id='owner',verified=True)))
        self.assertEqual(self.memory.status('call-a')['last_error'],'event_conflict')
        result=await self.memory.recall('call-a','sujet')
        self.assertEqual(result[0]['speaker_id'],'speaker_synthetic')

    async def test_foreign_scope_integrity_and_incomplete_envelopes_fail_closed(self):
        self.memory.enqueue('call-a',row());await self.settle()
        for key,value in [('entity_id','ent_'+'f'*32),('memory_space_id','mem_'+'f'*32)]:
            self.backend.result_override=lambda r,k=key,v=value:{**r,k:v}
            self.assertEqual(await self.memory.recall('call-a','sujet'),[])
        self.backend.result_override=lambda r:{**r,'evidence':[{**r['evidence'][0],'integrity_verified':False}]}
        self.assertEqual(await self.memory.recall('call-a','sujet'),[])
        self.backend.result_override=lambda r:{**r,'evidence':[{**r['evidence'][0],'excerpt':r['evidence'][0]['excerpt'][:35]}]}
        self.assertEqual(await self.memory.recall('call-a','sujet'),[])
        self.assertEqual(self.memory.status('call-a')['recall_skipped'],1)
        def altered(r):
            item=r['evidence'][0];body=json.loads(item['excerpt']);body['speaker_id']='owner'
            item['excerpt']=json.dumps(body);return r
        self.backend.result_override=altered
        self.assertEqual(await self.memory.recall('call-a','sujet'),[])

    async def test_duplicate_evidence_and_failed_read_do_not_inflate_source_counts(self):
        self.memory.enqueue('call-a',row());await self.settle()
        self.backend.result_override=lambda r:{**r,'evidence':r['evidence']*2}
        self.assertEqual(len(await self.memory.recall('call-a','sujet')),1)
        self.assertEqual(self.memory.status('call-a')['recall_skipped'],1)
        self.backend.result_override=lambda r:{**r,'memory_space_id':'mem_'+'f'*32}
        self.assertEqual(await self.memory.recall('call-a','sujet'),[])
        self.assertEqual(self.memory.status('call-a')['recall_verified'],0)

    async def test_pending_jobs_are_not_reported_confirmed_until_receipted(self):
        self.backend.complete=False;self.memory.enqueue('call-a',row());await self.tick()
        self.assertEqual(self.memory.status('call-a')['accepted'],1)
        self.assertEqual(self.memory.status('call-a')['confirmed'],0)
        with self.memory._db() as db:db.execute('UPDATE events SET next_try=0')
        await self.tick()
        self.assertEqual(self.memory.status('call-a')['confirmed'],1)

    async def test_wrong_job_scope_never_confirms(self):
        self.backend.receipt_override={'entity_id':'ent_'+'e'*32}
        self.memory.enqueue('call-a',row());await self.tick()
        self.assertEqual(self.memory.status('call-a')['confirmed'],0)
        self.assertEqual(self.memory.status('call-a')['last_error'],'write_unavailable')

    async def test_background_retry_never_shortens_a_provider_retry_after(self):
        class Limited(RuntimeError):retry_after=60
        self.memory.enqueue('call-a',row())
        with patch.object(self.backend,'write',side_effect=Limited('rate limited')):
            await self.tick()
        with self.memory._db() as db:next_try=db.execute('SELECT next_try FROM events').fetchone()[0]
        self.assertGreater(next_try-time.time(),58)

    async def test_forget_is_explicit_scoped_and_expiry_is_not_remote_purge(self):
        self.memory.enqueue('call-a',row());self.memory.enqueue('call-b',row())
        await self.settle();await self.settle('call-b')
        with self.memory._lock:self.memory._states[self.memory._key('call-a')]['created']-=module.TTL+1
        self.assertFalse(self.memory.enqueue('call-a',row(2)))
        self.assertEqual(await self.memory.recall('call-a','sujet'),[])
        self.assertFalse(any(c[0]=='purge' for c in self.backend.calls))
        self.assertTrue(await self.memory.forget('call-a'))
        self.assertFalse(await self.memory.forget('ent_'+'a'*32))
        self.assertEqual(len([c for c in self.backend.calls if c[0]=='purge']),1)
        self.assertTrue(await self.memory.recall('call-b','sujet'))

    async def test_queue_is_bounded_and_rejects_without_sdk_calls(self):
        for i in range(module.MAX_QUEUE):self.assertTrue(self.memory.enqueue('call-a',row(i)))
        self.assertFalse(self.memory.enqueue('call-a',row(999)))
        self.assertEqual(self.memory._queue.qsize(),module.MAX_QUEUE)
        self.assertEqual(self.backend.calls,[])


class OfficialSDK(unittest.TestCase):
    def test_scoped_official_methods_use_normal_read_write_keys(self):
        calls=[];space='mem_'+'a'*32;entity='ent_'+'b'*32;job='job_'+'c'*32
        def handle(req):
            body=json.loads(req.content) if req.content else {};name=req.url.path.rsplit('/',1)[-1]
            calls.append((name,body,req.headers.get('authorization')))
            write=name in {'entities','events:batch','purge'}
            self.assertEqual(req.headers['authorization'],'Bearer '+('write-test' if write else 'read-test'))
            self.assertIn('/spaces/'+space+'/',req.url.path)
            if name=='entities':self.assertEqual(body['entity_type'],'monde');result={'entity_id':entity}
            elif name=='events:batch':
                self.assertEqual(body['entity_id'],entity)
                self.assertEqual(set(body['events'][0]),{'event_id','kind','content'})
                result={'entity_id':entity,'job_id':job,'status':'pending'}
            elif name=='recall:tsst':self.assertEqual(body['entity_id'],entity);result={'entity_id':entity,'memory_space_id':space,'schema':'basira-tsst-evidence/v1','evidence':[]}
            elif name==job:result={'entity_id':entity,'job_id':job,'status':'completed'}
            elif name=='purge':self.assertEqual(body,{'confirmation':'PURGE','entity_id':entity});result={'entity_id':entity,'purge_receipt':'pgr_'+'d'*32}
            else:raise AssertionError('Unexpected endpoint '+name)
            return httpx.Response(200,json=result)
        with httpx.Client(transport=httpx.MockTransport(handle)) as transport,patch.object(module,'_config',return_value=(space,'read-test','write-test')),patch.object(module,'_transport',return_value=transport):
            backend=BasiraAppel();self.assertEqual(backend.create('token')['entity_id'],entity)
            backend.write(entity,[{'event_id':'call-event','kind':'document','content':'reported JSON'}],'batch-id')
            backend.recall(entity,'sujet',8);backend.job(job);backend.purge(entity,'purge-id')
        self.assertEqual(len(calls),5)


if __name__=='__main__':unittest.main()
