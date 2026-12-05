"""Cloud Basira memory for explicitly shared, actually heard call events only.

Each call gets its own monde entity. No owner profile, PCM, voice enrollment or
personal recall is used. enqueue is RAM-only; a background worker persists the
bounded outbox and invokes the unchanged official SDK. Expiry disables access,
not remote retention. Only explicit forget requests an entity-scoped purge.
"""
import asyncio
from contextlib import contextmanager, suppress
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
import sqlite3
import stat
import threading
import time

from memoire import _config, _sdk, _transport, _job_status, ConfirmationDefinitive, ENTITY, EVIDENCE

SCHEMA = 'luma-call-event/v1'
MAX_QUEUE = 256
TTL = 48 * 3600
FIELDS = frozenset('schema call event speaker_id label role text source delivery provisional sequence part parts signature'.split())
FORBIDDEN = frozenset('audio pcm raw_pcm voiceprint embedding vector memories private_memory owner_profile profile entity_id reasoning'.split())


class ErreurMemoireAppel(RuntimeError):
    pass


def _canonical(row):
    return json.dumps(row, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def _retry_time(now,exc):
    value=getattr(exc,'retry_after',None)
    delay=float(value) if type(value) in (int,float) and math.isfinite(value) and value>0 else 5
    return now+max(5,delay)


class BasiraAppel:
    """Synchronous official-SDK backend. Credentials never enter the registry."""
    @property
    def space_id(self):
        return _config()[0]

    @contextmanager
    def client(self, write=False):
        space, read, key = _config()
        client = _sdk().BasiraClient(space, key if write else read, http_client=_transport(),
                                    timeout=3.0, max_retries=0)
        try:
            yield client
        finally:
            client.close()

    def create(self, token):
        with self.client(True) as c:
            result = c.create_entity('monde', 'Luma shared call ' + token,
                description='Shared heard-call events; isolated from every personal entity.',
                idempotency_key='luma-call-create-' + token)
            return {**result, 'memory_space_id':result.get('memory_space_id',c.space_id)}

    def write(self, entity, events, key):
        with self.client(True) as c:
            return c.events_batch(events, entity_id=entity, batch_size=8, idempotency_key=key)

    def recall(self, entity, query, limit):
        with self.client() as c:
            return c.recall_tsst(query, entity_id=entity, limit=limit, timeout=2.3)

    def job(self, job):
        with self.client() as c:
            return c.job(job)

    def purge(self, entity, key):
        with self.client(True) as c:
            return c.purge_entity(entity, idempotency_key=key)


class MemoireAppel:
    def __init__(self, root, backend=None):
        self.root = Path(root) / 'call-memory'
        self.path = self.root / 'outbox.sqlite3'
        self.backend = backend if backend is not None else BasiraAppel()
        self._queue = queue.Queue(maxsize=MAX_QUEUE)
        self._states, self._ram, self._seen = {}, {}, {}
        self._lock, self._writer_lock = threading.RLock(), threading.RLock()
        self._task = None
        self._accepting = False
        self._next_submit = self._next_poll = 0.0
        self._staging = []

    @staticmethod
    def _key(call_id):
        if not isinstance(call_id,str) or not 1 <= len(call_id) <= 160:
            raise ErreurMemoireAppel('Identifiant d’appel invalide.')
        return hashlib.sha256(call_id.encode()).hexdigest()

    def _db(self):
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        if self.root.is_symlink() or stat.S_IMODE(self.root.stat().st_mode)!=0o700:raise ErreurMemoireAppel('Registre d’appel invalide.')
        if not self.path.exists():
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        info=self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode)!=0o600:
            raise ErreurMemoireAppel('Le registre d’appel doit être privé.')
        db=sqlite3.connect(self.path,timeout=2)
        return db

    def _load(self):
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS calls (key TEXT PRIMARY KEY, token TEXT, secret TEXT, created REAL, entity TEXT, binding TEXT, closed INTEGER DEFAULT 0)')
            db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, call_key TEXT, payload TEXT, digest TEXT, status TEXT, job TEXT, attempts INTEGER DEFAULT 0, next_try REAL DEFAULT 0)')
            db.execute('CREATE INDEX IF NOT EXISTS events_call ON events(call_key,status)')
            with self._lock:
                for key,token,secret,created,entity,binding,closed in db.execute('SELECT * FROM calls'):
                    self._states[key]={'token':token,'secret':secret,'created':created,'entity':entity,'binding':binding,'closed':bool(closed),'last_error':None,'dropped':0}
            self._refresh(db)

    async def start(self):
        if self._task:return
        await asyncio.to_thread(self._load)
        self._accepting=True
        self._task=asyncio.create_task(self._run())

    def _active(self,key):
        with self._lock:
            s=self._states.get(key)
            return bool(s and not s['closed'] and time.time()-s['created']<TTL)

    def enqueue(self,call_id,eventrow):
        """RAM only. Returns False for rejected/full/expired input; never calls SDK."""
        try:key=self._key(call_id)
        except ErreurMemoireAppel:return False
        row=eventrow
        if (not self._accepting or not isinstance(row,dict) or row.get('shared') is not True
                or FORBIDDEN.intersection(row) or row.get('source') not in {'live_call','separated_audio'}
                or (row.get('role'),row.get('delivery')) not in {('user','heard'),('assistant','played')}):return False
        text=row.get('text');turn=row.get('turn_id');speaker=row.get('speaker_id');seq=row.get('sequence')
        if (not isinstance(text,str) or not text.strip() or len(text)>2000
                or not isinstance(turn,str) or not 1<=len(turn)<=100
                or not isinstance(speaker,str) or not 1<=len(speaker)<=100
                or type(seq) is not int or not 0<=seq<1_000_000_000):return False
        text=text.strip().replace('\x00','')
        if not text:return False
        with self._lock:
            state=self._states.get(key)
            if state is None:
                if len(self._states)>=4096:return False
                state={'token':secrets.token_hex(16),'secret':secrets.token_hex(32),'created':time.time(),
                       'entity':None,'binding':None,'closed':False,'last_error':None,'dropped':0}
                self._states[key]=state
            if not self._active(key):return False
            chunks=[text[i:i+500] for i in range(0,len(text),500)]
            if self._queue.qsize()+len(chunks)>MAX_QUEUE:
                state['dropped']+=1;return False
            pending=[]
            for i,chunk in enumerate(chunks):
                identity='call-'+hashlib.sha256((key+'|'+turn+'|'+str(seq)+'|'+row['role']+'|'+str(i)).encode()).hexdigest()
                envelope={'schema':SCHEMA,'call':state['token'],'event':identity,'speaker_id':speaker,
                          'label':str(row.get('label') or 'Voix non attribuée')[:80], 'role':row['role'],
                          'text':chunk,'source':row['source'],'delivery':row['delivery'],
                          'provisional':not(row['source']=='live_call' and row.get('verified') is True),
                          'sequence':seq,'part':i+1,'parts':len(chunks)}
                envelope['signature']=hmac.new(bytes.fromhex(state['secret']),_canonical(envelope).encode(),hashlib.sha256).hexdigest()
                payload=_canonical(envelope);digest=hashlib.sha256(payload.encode()).hexdigest()
                if identity in self._seen:
                    if self._seen[identity]!=digest:state['last_error']='event_conflict'
                    continue
                pending.append((identity,key,payload,digest))
            for item in pending:
                self._seen[item[0]]=item[3];self._queue.put_nowait(item)
                self._ram[key]=self._ram.get(key,0)+1
            while len(self._seen)>4096:self._seen.pop(next(iter(self._seen)))
            return bool(pending)

    def _refresh(self,db):
        counts={}
        for key,status,n in db.execute('SELECT call_key,status,COUNT(*) FROM events GROUP BY call_key,status'):
            counts.setdefault(key,{})[status]=n
        with self._lock:
            for key,s in self._states.items():s['counts']=counts.get(key,{})

    def _binding(self,state):
        space=self.backend.space_id
        binding=hashlib.sha256(space.encode()).hexdigest()
        if state['binding'] and state['binding']!=binding:raise ErreurMemoireAppel('Périmètre d’appel différent.')
        return space,binding

    def _tick(self):
        with self._writer_lock, self._db() as db:
            now=time.time()
            with self._lock:states={k:dict(v) for k,v in self._states.items()}
            for key,s in states.items():
                db.execute('INSERT OR IGNORE INTO calls(key,token,secret,created,entity,binding,closed) VALUES(?,?,?,?,?,?,?)',
                           (key,s['token'],s['secret'],s['created'],s['entity'],s['binding'],int(s['closed'])))
                if s['closed'] or now-s['created']>=TTL:
                    db.execute("UPDATE events SET status='expired',payload=NULL WHERE call_key=? AND status IN ('queued','accepted')",(key,))
            capacity=MAX_QUEUE-db.execute("SELECT COUNT(*) FROM events WHERE status IN ('queued','accepted')").fetchone()[0]
            for _ in range(max(0,min(16,capacity))):
                try:identity,key,payload,digest=self._queue.get_nowait()
                except queue.Empty:break
                self._staging.append((identity,key,payload,digest))
                with self._lock:self._ram[key]=max(0,self._ram.get(key,0)-1)
                if self._active(key):
                    s=self._states[key]
                    db.execute('INSERT OR IGNORE INTO calls(key,token,secret,created,entity,binding,closed) VALUES(?,?,?,?,?,?,?)',
                               (key,s['token'],s['secret'],s['created'],s['entity'],s['binding'],int(s['closed'])))
                    old=db.execute('SELECT digest FROM events WHERE id=?',(identity,)).fetchone()
                    if old and old[0]!=digest:
                        with self._lock:self._states[key]['last_error']='event_conflict'
                    else:db.execute("INSERT OR IGNORE INTO events(id,call_key,payload,digest,status) VALUES(?,?,?,?,'queued')",(identity,key,payload,digest))
                self._queue.task_done()
            db.commit()  # Durable spool precedes any SDK write.
            self._staging.clear()
            if now>=self._next_submit:
                first=db.execute("SELECT call_key FROM events WHERE status='queued' AND next_try<=? ORDER BY rowid LIMIT 1",(now,)).fetchone()
                if first and self._active(first[0]):
                    key=first[0];s=self._states[key]
                    rows=db.execute("SELECT id,payload FROM events WHERE call_key=? AND status='queued' AND next_try<=? ORDER BY rowid LIMIT 8",(key,now)).fetchall()
                    self._next_submit=now+1
                    try:
                        space,binding=self._binding(s)
                        if not s['entity']:
                            receipt=self.backend.create(s['token']);entity=receipt.get('entity_id')
                            if not isinstance(entity,str) or not ENTITY.fullmatch(entity) or receipt.get('memory_space_id',space)!=space:raise ErreurMemoireAppel('Entité d’appel non confirmée.')
                            s.update(entity=entity,binding=binding)
                            db.execute('UPDATE calls SET entity=?,binding=? WHERE key=?',(entity,binding,key));db.commit()
                        events=[{'event_id':eid,'kind':'document','content':payload,'title':'Shared heard call event'} for eid,payload in rows]
                        batchkey='luma-call-batch-'+hashlib.sha256('|'.join(e[0] for e in rows).encode()).hexdigest()
                        receipts=self.backend.write(s['entity'],events,batchkey)
                        if not isinstance(receipts,list) or len(receipts)!=1:raise ErreurMemoireAppel('Reçu d’appel invalide.')
                        r=receipts[0];_job_status(r,r.get('job_id'),space,s['entity'])
                        if not re.fullmatch(r'job_[0-9a-f]{32}',str(r.get('job_id',''))):raise ErreurMemoireAppel('Reçu d’appel invalide.')
                        status='confirmed' if r['status']=='completed' else 'accepted'
                        for eid,_ in rows:db.execute('UPDATE events SET status=?,job=?,next_try=?,payload=CASE WHEN ?=\'confirmed\' THEN NULL ELSE payload END WHERE id=?',(status,r['job_id'],now+2,status,eid))
                        s['last_error']=None
                    except Exception as exc:
                        s['last_error']='write_unavailable'
                        for eid,_ in rows:db.execute("UPDATE events SET attempts=attempts+1,next_try=?,status=CASE WHEN attempts>=3 THEN 'failed' ELSE status END WHERE id=?",(_retry_time(now,exc),eid))
            if now>=self._next_poll:
                job=db.execute("SELECT call_key,job FROM events WHERE status='accepted' AND next_try<=? ORDER BY next_try LIMIT 1",(now,)).fetchone()
                if job and self._active(job[0]):
                    key,identity=job;s=self._states[key];self._next_poll=now+2
                    try:
                        space,_=self._binding(s);receipt=self.backend.job(identity)
                        status=_job_status(receipt,identity,space,s['entity'])
                        if status=='completed':db.execute("UPDATE events SET status='confirmed',payload=NULL WHERE call_key=? AND job=?",(key,identity))
                        else:db.execute('UPDATE events SET next_try=? WHERE call_key=? AND job=?',(now+2,key,identity))
                    except ConfirmationDefinitive:
                        s['last_error']='receipt_failed'
                        db.execute("UPDATE events SET status='failed',payload=NULL WHERE call_key=? AND job=?",(key,identity))
                    except Exception as exc:
                        s['last_error']='receipt_unavailable';db.execute('UPDATE events SET next_try=? WHERE call_key=? AND job=?',(_retry_time(now,exc),key,identity))
            db.execute("DELETE FROM events WHERE status='confirmed' AND rowid NOT IN (SELECT rowid FROM events WHERE status='confirmed' ORDER BY rowid DESC LIMIT 4096)")
            db.commit();self._refresh(db)

    async def _run(self):
        while True:
            try:await asyncio.to_thread(self._tick)
            except asyncio.CancelledError:raise
            except Exception:
                with self._lock:
                    for item in self._staging:
                        if not self._queue.full():
                            self._queue.put_nowait(item);self._ram[item[1]]=self._ram.get(item[1],0)+1
                        else:self._states[item[1]]['dropped']+=1
                    self._staging.clear()
                    for s in self._states.values():s['last_error']='spool_unavailable'
            await asyncio.sleep(.25)

    def status(self,call_id):
        try:key=self._key(call_id)
        except ErreurMemoireAppel:return {'known':False}
        with self._lock:
            s=self._states.get(key)
            if not s:return {'known':False,'provider':'basira','queued':0,'accepted':0,'confirmed':0}
            counts=s.get('counts',{})
            return {'known':True,'provider':'basira','queued':counts.get('queued',0)+self._ram.get(key,0),
                    'accepted':counts.get('accepted',0),'confirmed':counts.get('confirmed',0),
                    'failed':counts.get('failed',0),'dropped':s['dropped'],'entity_ready':bool(s['entity']),
                    'expired':time.time()-s['created']>=TTL,'closed':s['closed'],'last_error':s['last_error'],
                    'recall_verified':s.get('recall_verified',0),'recall_skipped':s.get('recall_skipped',0)}

    async def recall(self,call_id,query,limit=8):
        key=self._key(call_id)
        with self._lock:
            if key in self._states:
                self._states[key]['recall_verified']=0
                self._states[key]['recall_skipped']=0
        if not self._active(key) or not isinstance(query,str) or not 1<=len(query)<=8192 or type(limit) is not int or not 1<=limit<=10:return []
        with self._lock:s=dict(self._states[key])
        if not s['entity']:return []
        try:
            space,_=await asyncio.to_thread(self._binding,s)
            result=await asyncio.wait_for(asyncio.to_thread(self.backend.recall,s['entity'],query,limit),2.5)
            if not self._active(key):return []
            if (not isinstance(result,dict) or result.get('schema') not in {'basira-evidence/v1','basira-tsst-evidence/v1'}
                    or result.get('memory_space_id')!=space or result.get('entity_id')!=s['entity']
                    or not isinstance(result.get('evidence'),list) or len(result['evidence'])>limit):raise ErreurMemoireAppel('Rappel d’appel hors périmètre.')
            out=[];seen=set()
            for proof in result['evidence']:
                if proof.get('entity_id',s['entity'])!=s['entity'] or proof.get('memory_space_id',space)!=space:raise ErreurMemoireAppel('Preuve d’appel hors périmètre.')
                if proof.get('integrity_verified') is not True or not EVIDENCE.fullmatch(str(proof.get('evidence_id',''))):continue
                try:row=json.loads(proof.get('excerpt',''))
                except (ValueError,TypeError):continue
                if not isinstance(row,dict) or set(row)!=FIELDS or row.get('schema')!=SCHEMA or row.get('call')!=s['token']:continue
                signature=row.pop('signature')
                expected=hmac.new(bytes.fromhex(s['secret']),_canonical(row).encode(),hashlib.sha256).hexdigest()
                if not isinstance(signature,str) or not hmac.compare_digest(signature,expected):continue
                if (row.get('source') not in {'live_call','separated_audio'} or (row.get('role'),row.get('delivery')) not in {('user','heard'),('assistant','played')}
                        or not isinstance(row.get('text'),str) or not 1<=len(row['text'])<=500 or type(row.get('provisional')) is not bool):continue
                if row['event'] in seen:continue
                seen.add(row['event'])
                out.append({**row,'signature':signature,'evidence_id':proof['evidence_id'],'origin':'basira_call','identity_authorization':False})
            with self._lock:
                self._states[key]['recall_verified']=len(out)
                self._states[key]['recall_skipped']=len(result['evidence'])-len(out)
            return out
        except Exception:
            with self._lock:self._states[key]['last_error']='recall_unavailable'
            return []

    async def forget(self,call_id):
        key=self._key(call_id)
        with self._lock:
            if key not in self._states:return False
            self._states[key]['closed']=True
            retained=[]
            while True:
                try:item=self._queue.get_nowait()
                except queue.Empty:break
                self._queue.task_done()
                if item[1]!=key:retained.append(item)
            for item in retained:self._queue.put_nowait(item)
            self._ram[key]=0
        def purge():
            with self._writer_lock,self._db() as db:
                s=self._states[key];db.execute('UPDATE calls SET closed=1 WHERE key=?',(key,))
                db.execute("UPDATE events SET status='expired',payload=NULL WHERE call_key=?",(key,));db.commit()
                if s['entity']:
                    space,_=self._binding(s)
                    r=self.backend.purge(s['entity'],'luma-call-purge-'+s['token'])
                    receipt=r.get('purge_receipt') or r.get('purge_receipt_id') or r.get('receipt_id')
                    if r.get('entity_id')!=s['entity'] or r.get('memory_space_id',space)!=space or not re.fullmatch(r'pgr_[0-9a-f]{32}',str(receipt)):
                        raise ErreurMemoireAppel('Purge d’appel non confirmée.')
                self._refresh(db)
                return True
        try:return await asyncio.to_thread(purge)
        except Exception:
            with self._lock:self._states[key]['last_error']='purge_unconfirmed'
            return False

    async def close(self,flush_timeout=1.0):
        self._accepting=False
        deadline=asyncio.get_running_loop().time()+max(0,min(float(flush_timeout),3))
        while not self._queue.empty() and asyncio.get_running_loop().time()<deadline:await asyncio.sleep(.01)
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):await self._task
            self._task=None
