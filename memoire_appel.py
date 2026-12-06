"""Cloud Basira memory for explicitly shared, actually heard call events only.

Each call gets its own monde entity. No personal entity, PCM or voice enrollment
is used. A verified caller may bind a locally hashed profile to heard speakers;
person history then quotes only those bound call worlds. enqueue/amend are RAM
only; the worker persists a signed projection and bounded outbox through the
unchanged official SDK. Expiry disables access, not remote retention. Only an
explicit forget requests an entity-scoped purge.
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
SCHEMA_V2 = 'luma-call-event/v2'
MAX_QUEUE = 256
MAX_PROJECTION = 8192
TTL = 48 * 3600
FIELDS = frozenset('schema call event speaker_id label role text source delivery provisional sequence part parts signature'.split())
FIELDS_V2 = FIELDS | frozenset('kind base_event attribution_revision candidate_speaker_id candidate_label attribution'.split())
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
        self._tick_task = None
        self._accepting = False
        self._next_submit = self._next_poll = 0.0
        self._staging = []
        self._projection, self._documents, self._turn_keys = {}, {}, {}
        self._bindings, self._binding_dirty, self._archive_dirty = {}, {}, {}
        self._binding_count=0
        self._configured_binding=None

    def _current_binding(self):
        """Public space identifier only: no SDK/network; may read local config."""
        try:
            space=self.backend.space_id
            if not isinstance(space,str) or not space.strip():return None
            binding=hashlib.sha256(space.encode()).hexdigest()
        except Exception:return None
        with self._lock:self._configured_binding=binding
        return binding

    def binding_token(self):
        """Current configured-space SHA only, for cache guards; never a credential."""
        return self._current_binding()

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
        current_binding=self._current_binding()
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS calls (key TEXT PRIMARY KEY, token TEXT, secret TEXT, created REAL, entity TEXT, binding TEXT, closed INTEGER DEFAULT 0)')
            db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, call_key TEXT, payload TEXT, digest TEXT, status TEXT, job TEXT, attempts INTEGER DEFAULT 0, next_try REAL DEFAULT 0)')
            db.execute('CREATE INDEX IF NOT EXISTS events_call ON events(call_key,status)')
            db.execute('CREATE TABLE IF NOT EXISTS call_projection (id TEXT PRIMARY KEY, call_key TEXT, revision INTEGER, payload TEXT NOT NULL, turn_key TEXT, status TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS call_participants (profile_hash TEXT, call_key TEXT, speaker_id TEXT, signature TEXT, PRIMARY KEY(profile_hash,call_key,speaker_id))')
            with self._lock:
                for key,token,secret,created,entity,binding,closed in db.execute('SELECT * FROM calls'):
                    if binding is None and entity is None and current_binding is not None:
                        binding=current_binding
                        db.execute('UPDATE calls SET binding=? WHERE key=?',(binding,key))
                    self._states[key]={'token':token,'secret':secret,'created':created,'entity':entity,'binding':binding,'closed':bool(closed),'last_error':None,'dropped':0}
                for identity,key,payload,turn,status in db.execute('SELECT p.id,p.call_key,p.payload,p.turn_key,COALESCE(e.status,p.status) FROM call_projection p LEFT JOIN events e ON e.id=p.id ORDER BY p.revision,p.rowid'):
                    row=self._parse(key,payload)
                    if row and row['event']==identity:self._project(key,row,turn,status=status,durable=True)
                # Upgrade queued/accepted v1 documents without changing their IDs/signatures.
                for identity,key,payload,status in db.execute('SELECT id,call_key,payload,status FROM events WHERE payload IS NOT NULL'):
                    row=self._parse(key,payload)
                    if row:self._project(key,row,'',status=status,archive=True)
                for profile,key,speaker,signature in db.execute('SELECT * FROM call_participants'):
                    if self._binding_signature(key,profile,speaker)==signature:
                        participants=self._bindings.setdefault(profile,{}).setdefault(key,set())
                        if speaker not in participants and self._binding_count<MAX_PROJECTION:
                            participants.add(speaker);self._binding_count+=1
            self._refresh(db)

    async def start(self):
        if self._task:return
        await asyncio.to_thread(self._load)
        self._accepting=True
        self._task=asyncio.create_task(self._run())

    def _active(self,key):
        with self._lock:
            s=self._states.get(key)
            created=s.get('created') if s else None
            return bool(s and not s['closed'] and type(created) in (int,float) and math.isfinite(created)
                        and 0<created<=time.time()+60 and time.time()-created<TTL)

    def enqueue(self,call_id,eventrow):
        return self._enqueue(call_id,eventrow,amend=False)

    def amend(self,call_id,eventrow):
        """Append an attribution revision; original heard words remain immutable."""
        return self._enqueue(call_id,eventrow,amend=True)

    def _enqueue(self,call_id,eventrow,*,amend):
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
        revision=row.get('attribution_revision',0)
        if type(revision) is not int or not 0<=revision<=1_000_000:return False
        if amend and (revision<1 or row['role']!='user'):return False
        candidate=row.get('candidate_speaker_id');candidate_label=row.get('candidate_label')
        if candidate is not None and (not isinstance(candidate,str) or not 1<=len(candidate)<=100):return False
        if candidate_label is not None and (not isinstance(candidate_label,str) or not 1<=len(candidate_label)<=80):return False
        attribution=row.get('attribution','heard')
        if not isinstance(attribution,str) or not re.fullmatch('[a-z_]{1,48}',attribution):return False
        if candidate is not None or candidate_label is not None:
            if (not self._candidate_attribution(speaker,row.get('label'),row['role'],row['source'],
                    row['delivery'],row.get('verified') is not True,candidate,candidate_label,attribution)):return False
        with self._lock:
            state=self._states.get(key)
            if state is None:
                if len(self._states)>=4096:return False
                state={'token':secrets.token_hex(16),'secret':secrets.token_hex(32),'created':time.time(),
                       'entity':None,'binding':self._configured_binding,'closed':False,'last_error':None,'dropped':0}
                self._states[key]=state
            if not self._active(key):return False
            chunks=[text[i:i+500] for i in range(0,len(text),500)]
            if self._queue.qsize()+len(chunks)>MAX_QUEUE:
                state['dropped']+=1;return False
            pending=[]
            for i,chunk in enumerate(chunks):
                base='call-'+hashlib.sha256((key+'|'+turn+'|'+str(seq)+'|'+row['role']+'|'+str(i)).encode()).hexdigest()
                identity='call-attribution-'+hashlib.sha256((base+'|'+str(revision)).encode()).hexdigest() if amend else base
                envelope={'schema':SCHEMA,'call':state['token'],'event':identity,'speaker_id':speaker,
                          'label':str(row.get('label') or 'Voix non attribuée')[:80], 'role':row['role'],
                          'text':chunk,'source':row['source'],'delivery':row['delivery'],
                          'provisional':not(row['source']=='live_call' and row.get('verified') is True),
                          'sequence':seq,'part':i+1,'parts':len(chunks)}
                if amend or candidate is not None or candidate_label is not None:
                    envelope.update(schema=SCHEMA_V2,kind='attribution' if amend else 'utterance',base_event=base,
                        attribution_revision=revision if amend else 0,candidate_speaker_id=candidate,
                        candidate_label=candidate_label,attribution=attribution)
                if amend:
                    original=self._projection.get(key,{}).get(base)
                    if not original or not self._same_words(original['original'],envelope):return False
                    if revision<original['revision']:return False
                envelope['signature']=hmac.new(bytes.fromhex(state['secret']),_canonical(envelope).encode(),hashlib.sha256).hexdigest()
                payload=_canonical(envelope);digest=hashlib.sha256(payload.encode()).hexdigest()
                previous=self._seen.get(identity)
                if previous is None and identity in self._documents:
                    previous=hashlib.sha256(_canonical(self._documents[identity]['row']).encode()).hexdigest()
                if previous is not None:
                    if previous!=digest:state['last_error']='event_conflict'
                    continue
                pending.append((identity,key,payload,digest))
            if len(self._documents)+len(pending)>MAX_PROJECTION:
                state['last_error']='projection_full';state['dropped']+=1;return False
            for item in pending:
                self._seen[item[0]]=item[3];self._queue.put_nowait(item)
                self._ram[key]=self._ram.get(key,0)+1
                self._turn_keys[item[0]]=turn
                self._project(key,json.loads(item[2]),turn)
            while len(self._seen)>4096:self._seen.pop(next(iter(self._seen)))
            return bool(pending)

    @staticmethod
    def _same_words(original,row):
        return all(original.get(k)==row.get(k) for k in ('text','role','source','delivery','sequence','part','parts','call'))

    @staticmethod
    def _candidate_attribution(speaker,label,role,source,delivery,provisional,candidate,candidate_label,attribution):
        return (role=='user' and delivery=='heard' and source=='live_call' and provisional is True
                and speaker in {'unknown','uncertain','unassigned'}
                and label in {'Voix non attribuée','Interlocuteur non attribué'}
                and isinstance(candidate,str) and (candidate=='owner' or candidate.startswith('speaker_'))
                and isinstance(candidate_label,str) and bool(candidate_label.strip())
                and attribution=='continuity_pending')

    def _parse(self,key,payload):
        try:row=json.loads(payload) if isinstance(payload,str) else dict(payload)
        except (ValueError,TypeError):return None
        state=self._states.get(key)
        if not state or not isinstance(row,dict):return None
        expected_fields=FIELDS if row.get('schema')==SCHEMA else FIELDS_V2 if row.get('schema')==SCHEMA_V2 else None
        if expected_fields is None or set(row)!=expected_fields or row.get('call')!=state['token']:return None
        signature=row.get('signature');unsigned={k:v for k,v in row.items() if k!='signature'}
        expected=hmac.new(bytes.fromhex(state['secret']),_canonical(unsigned).encode(),hashlib.sha256).hexdigest()
        if not isinstance(signature,str) or not hmac.compare_digest(signature,expected):return None
        if ((row.get('role'),row.get('delivery')) not in {('user','heard'),('assistant','played')}
                or row.get('source') not in {'live_call','separated_audio'} or type(row.get('provisional')) is not bool
                or not isinstance(row.get('text'),str) or not 1<=len(row['text'])<=500
                or not isinstance(row.get('speaker_id'),str) or not 1<=len(row['speaker_id'])<=100
                or type(row.get('sequence')) is not int or not 0<=row['sequence']<1_000_000_000
                or type(row.get('part')) is not int or type(row.get('parts')) is not int or not 1<=row['part']<=row['parts']<=4):return None
        if row.get('schema')==SCHEMA_V2:
            if (row['kind'] not in {'utterance','attribution'} or type(row['attribution_revision']) is not int
                    or not 0<=row['attribution_revision']<=1_000_000 or not isinstance(row['base_event'],str)
                    or not re.fullmatch('call-[a-f0-9]{64}',row['base_event'])):return None
            if row['kind']=='utterance' and (row['base_event']!=row['event'] or row['attribution_revision']!=0):return None
            if row['kind']=='attribution' and (row['role']!='user' or row['attribution_revision']<1):return None
            for name,size in (('candidate_speaker_id',100),('candidate_label',80)):
                if row[name] is not None and (not isinstance(row[name],str) or not 1<=len(row[name])<=size):return None
            if not isinstance(row['attribution'],str) or not re.fullmatch('[a-z_]{1,48}',row['attribution']):return None
            if row['candidate_speaker_id'] is not None or row['candidate_label'] is not None:
                if not self._candidate_attribution(row['speaker_id'],row['label'],row['role'],row['source'],
                    row['delivery'],row['provisional'],row['candidate_speaker_id'],row['candidate_label'],row['attribution']):return None
        return row

    def _project(self,key,row,turn,*,status='queued',durable=False,archive=False):
        identity=row['event'];base=row.get('base_event',identity);revision=row.get('attribution_revision',0)
        current=self._projection.setdefault(key,{}).get(base)
        if row.get('kind')=='attribution':
            if not current or not self._same_words(current['original'],row):return False
        elif current and current['original']!=row:return False
        if identity not in self._documents and len(self._documents)>=MAX_PROJECTION:return False
        prior=self._documents.get(identity,{})
        self._documents[identity]={'key':key,'row':dict(row),'turn':turn or prior.get('turn',''),
            'status':status,'durable':durable or prior.get('durable',False)}
        self._seen[identity]=hashlib.sha256(_canonical(row).encode()).hexdigest()
        if current is None or revision>current['revision']:
            self._projection[key][base]={'original':dict(row) if current is None else current['original'],
                'row':dict(row),'revision':revision,'turn':turn or (current or {}).get('turn','')}
        if archive:self._archive_dirty[identity]=True
        return True

    def _binding_signature(self,key,profile,speaker):
        state=self._states.get(key)
        if not state:return None
        value=_canonical({'call':state['token'],'profile':profile,'speaker_id':speaker})
        return hmac.new(bytes.fromhex(state['secret']),value.encode(),hashlib.sha256).hexdigest()

    def bind_participant(self,call_id,speaker_id,profile):
        """No SDK/DB access. Caller supplies fresh proof; the public space is checked."""
        try:key=self._key(call_id);hashed=self._key(profile)
        except ErreurMemoireAppel:return False
        if (not isinstance(speaker_id,str) or not 1<=len(speaker_id)<=100
                or not(speaker_id=='owner' or speaker_id.startswith('speaker_')) or not self._active(key)):return False
        binding=self._current_binding()
        with self._lock:
            if not binding or self._states[key]['binding']!=binding:return False
            participants=self._bindings.setdefault(hashed,{}).setdefault(key,set())
            if len(participants)>=9 and speaker_id not in participants:return False
            if speaker_id not in participants:
                if self._binding_count>=MAX_PROJECTION:return False
                participants.add(speaker_id);self._binding_count+=1
            self._binding_dirty[(hashed,key,speaker_id)]=self._binding_signature(key,hashed,speaker_id)
        return True

    def _projection_quote(self,key,base,item):
        row=item['row'];document=self._documents[row['event']]
        return {**row,'base_event':base,'attribution_revision':item['revision'],
                'candidate_speaker_id':row.get('candidate_speaker_id'),'candidate_label':row.get('candidate_label'),
                'origin':'local_call','cloud_confirmed':document['status']=='confirmed','durable':document['durable'],
                'call_token':row['call'],'identity_authorization':False,
                'conversation_started_at':float(self._states[key]['created']),
                'time_scope':'conversation_start_only'}

    def _local_rows(self,key,*,binding=None):
        binding=self._current_binding() if binding is None else binding
        if not binding or not self._active(key):return []
        with self._lock:
            if self._states[key]['binding']!=binding:return []
            result=[]
            for base,item in self._projection.get(key,{}).items():
                result.append(self._projection_quote(key,base,item))
            return sorted(result,key=lambda r:(r['sequence'],r['part']))

    @staticmethod
    def _select_rows(rows,query,limit):
        terms=set(re.findall(r'[^\W\d_]{3,}',query.casefold()))
        def started(row):
            value=row.get('conversation_started_at',0)
            return value if type(value) in (float,int) and math.isfinite(value) else 0
        def rank(row):return (len(terms&set(re.findall(r'[^\W\d_]{3,}',(row['text']+' '+row.get('label','')+' '+(row.get('candidate_label') or '')).casefold()))),started(row),row['sequence'])
        selected=sorted(rows,key=rank,reverse=True)[:limit]
        return sorted(selected,key=lambda r:(started(r),r.get('call_token',r.get('call','')),r['sequence'],r['part']))

    def local_context(self,call_id,query,limit=8):
        """Synchronous quotes; no SDK/DB access, only the configured public space check."""
        try:key=self._key(call_id)
        except ErreurMemoireAppel:return []
        if not isinstance(query,str) or len(query)>8192 or type(limit) is not int or not 1<=limit<=64:return []
        return self._select_rows(self._local_rows(key),query,limit)

    def _refresh(self,db):
        counts={}
        for key,status,n in db.execute('SELECT call_key,status,COUNT(*) FROM events GROUP BY call_key,status'):
            counts.setdefault(key,{})[status]=n
        with self._lock:
            for key,s in self._states.items():s['counts']=counts.get(key,{})
            for identity,status in db.execute('SELECT id,status FROM events'):
                document=self._documents.get(identity)
                if document and document['status']!=status:
                    document['status']=status
                    db.execute('UPDATE call_projection SET status=? WHERE id=?',(status,identity))

    def _binding(self,state):
        space=self.backend.space_id
        binding=hashlib.sha256(space.encode()).hexdigest()
        if state['binding'] and state['binding']!=binding:raise ErreurMemoireAppel('Périmètre d’appel différent.')
        return space,binding

    def _tick(self):
        self._current_binding()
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
            with self._lock:
                archive=set(self._archive_dirty)|{item[0] for item in self._staging}
                bindings=dict(self._binding_dirty)
                for identity in archive:
                    document=self._documents.get(identity)
                    if not document or not self._active(document['key']):continue
                    row=document['row']
                    db.execute('INSERT OR IGNORE INTO call_projection(id,call_key,revision,payload,turn_key,status) VALUES(?,?,?,?,?,?)',
                        (identity,document['key'],row.get('attribution_revision',0),_canonical(row),document['turn'],document['status']))
                for (profile,key,speaker),signature in bindings.items():
                    if self._active(key):db.execute('INSERT OR REPLACE INTO call_participants VALUES(?,?,?,?)',(profile,key,speaker,signature))
            db.commit()  # Durable spool and signed local projection precede SDK writes.
            with self._lock:
                for identity in archive:
                    if identity in self._documents:self._documents[identity]['durable']=True
                    self._archive_dirty.pop(identity,None)
                for identity,signature in bindings.items():
                    if self._binding_dirty.get(identity)==signature:self._binding_dirty.pop(identity,None)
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
            db.commit()

    async def _run(self):
        while True:
            tick=asyncio.create_task(asyncio.to_thread(self._tick))
            self._tick_task=tick
            try:await asyncio.shield(tick)
            except asyncio.CancelledError:raise
            except Exception:
                with self._lock:
                    for item in self._staging:
                        if not self._queue.full():
                            self._queue.put_nowait(item);self._ram[item[1]]=self._ram.get(item[1],0)+1
                        else:self._states[item[1]]['dropped']+=1
                    self._staging.clear()
                    for s in self._states.values():s['last_error']='spool_unavailable'
            finally:
                # Cancelling the runner must not discard the only handle to
                # its still-writing Python thread. close() joins that handle.
                if tick.done() and self._tick_task is tick:self._tick_task=None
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
                    'recall_verified':s.get('recall_verified',0),'recall_skipped':s.get('recall_skipped',0),
                    'projected_quotes':len(self._projection.get(key,{})),
                    'projected_confirmed':sum(self._documents[item['row']['event']]['status']=='confirmed' for item in self._projection.get(key,{}).values()),
                    'projected_durable':sum(self._documents[item['row']['event']]['durable'] for item in self._projection.get(key,{}).values()),
                    'partition_count':len({item['row']['speaker_id'] for item in self._projection.get(key,{}).values()}),
                    'attribution_revisions':sum(doc['key']==key and doc['row'].get('kind')=='attribution' for doc in self._documents.values())}

    async def recall(self,call_id,query,limit=8):
        key=self._key(call_id)
        return await self._recall_key(key,query,limit)

    async def _recall_key(self,key,query,limit):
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
            if s['binding']!=self._current_binding():return []
            if (not isinstance(result,dict) or result.get('schema') not in {'basira-evidence/v1','basira-tsst-evidence/v1'}
                    or result.get('memory_space_id')!=space or result.get('entity_id')!=s['entity']
                    or not isinstance(result.get('evidence'),list) or len(result['evidence'])>limit):raise ErreurMemoireAppel('Rappel d’appel hors périmètre.')
            out=[];seen=set();parsed=[]
            for proof in result['evidence']:
                if proof.get('entity_id',s['entity'])!=s['entity'] or proof.get('memory_space_id',space)!=space:raise ErreurMemoireAppel('Preuve d’appel hors périmètre.')
                if proof.get('integrity_verified') is not True or not EVIDENCE.fullmatch(str(proof.get('evidence_id',''))):continue
                row=self._parse(key,proof.get('excerpt',''))
                if row is None:continue
                if row['event'] in seen:continue
                seen.add(row['event'])
                parsed.append((row,proof['evidence_id']))
            resolved={}
            for row,evidence in sorted(parsed,key=lambda item:item[0].get('attribution_revision',0)):
                base=row.get('base_event',row['event']);revision=row.get('attribution_revision',0)
                with self._lock:
                    prior=self._projection.get(key,{}).get(base)
                    if row.get('kind')=='attribution' and (not prior or not self._same_words(prior['original'],row)):continue
                    status=self._documents.get(row['event'],{}).get('status','confirmed')
                    self._project(key,row,self._turn_keys.get(row['event'],''),status=status,archive=True)
                old=resolved.get(base)
                if old is None or revision>old['attribution_revision']:
                    resolved[base]={**row,'base_event':base,'attribution_revision':revision,
                        'evidence_id':evidence,'origin':'basira_call','cloud_confirmed':True,
                        'call_token':row['call'],'identity_authorization':False,
                        'conversation_started_at':float(s['created']),'time_scope':'conversation_start_only'}
            # Ranked native recall may return an old original while the newest
            # signed attribution falls outside both ranked windows. Resolve by
            # its exact base ID, never by the local_context top-k selection.
            with self._lock:
                for base,row in list(resolved.items()):
                    latest=self._projection.get(key,{}).get(base)
                    if latest and latest['revision']>row['attribution_revision']:
                        local=self._projection_quote(key,base,latest)
                        local['native_base_evidence_id']=row['evidence_id']
                        local['native_base_attribution_revision']=row['attribution_revision']
                        resolved[base]=local
            out=sorted(resolved.values(),key=lambda row:(row['sequence'],row['part']))
            with self._lock:
                self._states[key]['recall_verified']=len(out)
                self._states[key]['recall_skipped']=len(result['evidence'])-len(out)
            return out
        except Exception:
            with self._lock:self._states[key]['last_error']='recall_unavailable'
            return []

    def _person_bindings(self,profile,binding):
        try:hashed=self._key(profile)
        except ErreurMemoireAppel:return {}
        if not binding:return {}
        with self._lock:
            bindings={key:set(speakers) for key,speakers in self._bindings.get(hashed,{}).items()
                      if self._active(key) and self._states[key]['binding']==binding}
            return {key:bindings[key] for key in sorted(bindings,key=lambda key:self._states[key]['created'],reverse=True)[:8]}

    @staticmethod
    def _partition_quotes(rows,speakers,include_shared):
        quotes=[];relevant=False
        for row in sorted(rows,key=lambda r:(r['sequence'],r['part'])):
            own=row['speaker_id'] in speakers or row.get('candidate_speaker_id') in speakers
            if row['role']=='user':relevant=own
            if include_shared or own or row['role']=='assistant' and relevant:
                quotes.append({**row,'scope':'call/shared','identity_authorization':False})
        return quotes

    def local_person_context(self,profile,query,limit=8,include_shared=False):
        """Immediate local history from bound call worlds; no SDK/network/DB reads."""
        if (not isinstance(query,str) or len(query)>8192 or type(limit) is not int
                or not 1<=limit<=64 or type(include_shared) is not bool):return []
        binding=self._current_binding();bindings=self._person_bindings(profile,binding);quotes=[]
        for key,speakers in bindings.items():
            quotes.extend(self._partition_quotes(self._local_rows(key,binding=binding),speakers,include_shared))
        return self._select_rows(quotes,query,limit)

    async def recall_person(self,profile,query,limit=8,include_shared=False):
        """Refresh at most eight bound call worlds; never scan personal entities."""
        if (not isinstance(query,str) or not 1<=len(query)<=8192 or type(limit) is not int
                or not 1<=limit<=10 or type(include_shared) is not bool):return []
        binding=self._current_binding();bindings=self._person_bindings(profile,binding);keys=list(bindings)
        semaphore=asyncio.Semaphore(2)
        async def read(key):
            async with semaphore:return await self._recall_key(key,query,10)
        results=await asyncio.gather(*(read(key) for key in keys),return_exceptions=True)
        if binding!=self._current_binding():return []
        quotes=[]
        for key,native in zip(keys,results):
            if not self._active(key):continue
            merged={}
            for row in ([] if isinstance(native,BaseException) else native)+self._local_rows(key,binding=binding):
                base=row.get('base_event',row['event']);old=merged.get(base)
                if old is None or row.get('attribution_revision',0)>=old.get('attribution_revision',0):merged[base]=row
            quotes.extend(self._partition_quotes(merged.values(),bindings[key],include_shared))
        return self._select_rows(quotes,query,limit)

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
            for identity,document in list(self._documents.items()):
                if document['key']==key:
                    self._documents.pop(identity);self._archive_dirty.pop(identity,None);self._turn_keys.pop(identity,None)
            self._projection.pop(key,None)
            for profile,calls in self._bindings.items():
                self._binding_count-=len(calls.pop(key,()))
            for identity in list(self._binding_dirty):
                if identity[1]==key:self._binding_dirty.pop(identity,None)
        def purge():
            with self._writer_lock,self._db() as db:
                s=self._states[key];db.execute('UPDATE calls SET closed=1 WHERE key=?',(key,))
                db.execute("UPDATE events SET status='expired',payload=NULL WHERE call_key=?",(key,));db.commit()
                db.execute('DELETE FROM call_projection WHERE call_key=?',(key,))
                db.execute('DELETE FROM call_participants WHERE call_key=?',(key,));db.commit()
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
        while (not self._queue.empty() or self._staging or self._binding_dirty or self._archive_dirty) and asyncio.get_running_loop().time()<deadline:await asyncio.sleep(.01)
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):await self._task
            self._task=None
        tick=self._tick_task
        if tick is not None:
            interrupted=False
            while not tick.done():
                try:await asyncio.shield(tick)
                except asyncio.CancelledError:interrupted=True
                except Exception:break
            # Consume a failed writer's exception without claiming a flush.
            if not tick.cancelled():
                with suppress(Exception):tick.result()
            if self._tick_task is tick:self._tick_task=None
            if interrupted:raise asyncio.CancelledError
