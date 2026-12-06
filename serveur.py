"""Ligne vocale locale SAWM, une seule conversation active par Mac."""
import asyncio
import base64
import binascii
from contextlib import asynccontextmanager, aclosing, closing, suppress
from dataclasses import dataclass, field
import logging
import json
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3
import struct
import time
import io
import wave
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from memoire import ConfirmationDefinitive, ErreurMemoire, Memoire, close_transport
from modele import ErreurGeneration, Modele
from voix_cartesia import creer_voix, ErreurVoix
from identite import CONTACT_EXEMPLE, identite_declaree, simple, meme_prenom
from expression import Ton, hesitation, refus_net, fin_sujet, Replique
import numpy as np
import experience_luma
from temps_reel import EMIT, EXTERNAL, Supervision, MemoryRouter, emit, setting, SPEAKER, CALL_CONTEXT, CALL_THREADS, CALL_EVIDENCE, CALL_LANGUAGE, CALL_DOSSIERS
from langues import desired_language
from recherche import Recherche
from audio_flux import TranscriptionFlux
from continuite_vocale import ContinuiteVocale
from interlocuteurs import Monde, MondesAppel
from accumulation_voix import VoiceAccumulator
from suivi_voix import comparer, resemblance, learn_owner_reference
from contexte_appel import FilAppel, historical_request
from trace_appel import TraceAppel
from conversation_monitor import ConversationMonitor, handoff_cue
from dossiers_appel import DossiersAppel
from speaker_naming import SpeakerNaming
from speaker_recheck import NativeRechecks
from speaker_focus import SpeakerFocus
from focus_voice_window import FocusVoiceWindow

HERE = Path(__file__).resolve().parent
DEFAULT_STATE = Path.home() / "Library/Application Support/SAWM/Appel local"
RESUME = "Retrouve les derniers échanges avec cette personne, les sujets et projets abordés, les corrections, décisions et questions restées ouvertes."
RECALL_WAIT_SECONDS = setting("LUMA_RECALL_DEADLINE", 1.5)
LATE_RECALL_SECONDS = setting("LUMA_LATE_RECALL_DEADLINE", 8.0)
MEMORY_WORDS = re.compile(r"\b(?:souvi\w*|rappell\w*|rappel|derniere? fois|preceden\w*|deja|repren\w*|on en etait|je (?:vous|t')?\s*avais dit|mon budget|ma preference)\b")
CONSEIL = re.compile(r"\b(?:comment|conseill\w*|sugger\w*|propos\w*|recommand\w*|idees?|choisir|j'hesite|j'aimerais|j'aurais besoin|je cherche|je prefere|qui (?:me |m')?(?:irait|conviendrait)|qu'en pensez-vous)\b")


class Ref(BaseModel):
    call_id: str = Field(min_length=1, max_length=80)


class Answer(Ref):
    consent: bool = False


class Start(BaseModel):
    language: Literal['fr','en'] | None = None


class Interrupt(Ref):
    turn_id: str | None = Field(default=None, max_length=100)


class Respond(Ref):
    turn_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,100}$')


class Turn(Ref):
    interruption: bool = False
    audio: str = Field(min_length=4, max_length=4_054_000)
    turn_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")


class Hangup(Ref):
    callback: bool = False


class Speech(BaseModel):
    call_id: str | None = Field(default=None,max_length=80)
    turn_id: str | None = Field(default=None,max_length=100)
    ton: Ton = "chaleureux"
    text: str = Field(min_length=1, max_length=2200)


class Delivered(Ref):
    segment_id: str = Field(min_length=1,max_length=100)


@dataclass
class Call:
    id: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    conversation_id: str = ''
    shared_continuation: bool = False
    shared_sequence: int = 0
    shared_sequence_offset: int = 0
    phase: str = "sonnerie"
    profile: str = ""
    contact: str = CONTACT_EXEMPLE
    reprise: bool = False
    needs_consent: bool = True
    consent: bool = False
    identity: str = "pending"
    language: str = 'fr'
    language_source: str = 'default'
    name: str | None = None
    resume_due: bool = False
    resume_read: asyncio.Task | None = None
    voice_check: asyncio.Task | None = None
    read_subject: str = ""
    read_started: float = 0.0
    asked_name: bool = False
    asked_owner: bool = False
    guest_introduced: bool = False
    confirmation_due: bool = False
    last_tone: Ton = "chaleureux"
    waiting_line: str | None = None
    turn_id: str | None = None
    recall_context: dict | None = None
    recall_context_at: float = 0.0
    personal_cache: dict = field(default_factory=dict)
    personal_reads: dict = field(default_factory=dict)
    safe_owner_preview: dict = field(default_factory=dict)
    live_partial: dict = field(default_factory=dict)
    personal_read_status: str = 'idle'
    personal_error_at: float = 0.0
    recall_subject: str = ""
    turns_since_recall: int = 0
    frozen: bool = False
    voiced_frames: int = 0
    sample: bytearray = field(default_factory=bytearray)
    current: list = field(default_factory=list)
    cache: dict = field(default_factory=dict)
    turns: dict = field(default_factory=dict)
    epoch: int = 0
    transcripts: dict = field(default_factory=dict)
    audio_tasks: dict = field(default_factory=dict)
    speech_tasks: dict = field(default_factory=dict)
    verified_turn: bool = False
    declared_other: bool = False
    voice_score: float | None = None
    voice_prefetch: dict = field(default_factory=dict)
    voice_anchor: tuple | None = None
    owner_references: list = field(default_factory=list)
    owner_left: bool = False
    voice_tracking: dict = field(default_factory=dict)
    native_checks: dict = field(default_factory=dict)
    overlap_state: dict = field(default_factory=dict)
    overlap_inputs: dict = field(default_factory=dict)
    voice_bank: VoiceAccumulator = field(default_factory=VoiceAccumulator)
    monitor: ConversationMonitor = field(default_factory=ConversationMonitor)
    heard_revision: int = 0
    owner_capture_proof: dict = field(default_factory=dict)
    response_owner_proofs: dict = field(default_factory=dict)
    audio_revision: int = 0
    live_sessions: dict = field(default_factory=dict)
    live_scan: asyncio.Task | None = None
    live_cache: dict = field(default_factory=dict)
    live_progress: list = field(default_factory=list)
    live_clock_ms: int = 0
    shared_inputs: dict = field(default_factory=dict)
    listen_cache: dict = field(default_factory=dict)
    response_cache: dict = field(default_factory=dict)
    call_memory_cache: dict = field(default_factory=dict)
    call_memory_reads: dict = field(default_factory=dict)
    anchor_task: asyncio.Task | None = None
    owner_profile: str = ""
    fil: FilAppel = field(default_factory=FilAppel)
    dossiers: DossiersAppel = field(default_factory=DossiersAppel)
    shared_focus: dict = field(default_factory=dict)
    naming: SpeakerNaming = field(default_factory=SpeakerNaming)
    name_target: str | None = None
    native_rechecks: NativeRechecks = field(default_factory=NativeRechecks)
    native_recheck_lane: str | None = None
    focus: SpeakerFocus = field(default_factory=SpeakerFocus)
    focus_audio: FocusVoiceWindow = field(default_factory=FocusVoiceWindow)
    focus_audio_binding: tuple | None = None
    focus_generation: int = 0
    focus_native_guards: dict = field(default_factory=dict)
    focus_last_raw: str = 'clean'
    private_snapshot: dict = field(default_factory=dict)
    streamed_turns: dict = field(default_factory=dict)
    voice_takes: dict = field(default_factory=dict)
    speaker_updates: dict = field(default_factory=dict)
    worlds: MondesAppel = field(default_factory=MondesAppel)
    observations: dict = field(default_factory=dict)
    latest_vector: tuple | None = None
    recognition: str = "uncertain"
    last_remote_voice: float = 0.0
    busy: asyncio.Lock = field(default_factory=asyncio.Lock)

    def __post_init__(self):
        if not self.conversation_id:self.conversation_id=self.id


@dataclass(frozen=True)
class SharedContinuation:
    """One explicit callback, RAM only. No voice, private profile or audio tokens."""
    conversation_id: str
    rows: tuple
    language: str
    language_source: str
    last_tone: str
    sequence: int
    expires: float


def shared_continuation(c):
    # Fil's public views contain finalized heard/played speech only. Its bounded
    # per-speaker quotes may outlive the smaller shared chronological window.
    rows={}
    for row in c.fil.context(max_events=256):
        rows[(row['sequence'],row['role'],row['turn_id'])]=row
    for thread in c.fil.threads(max_speakers=9,max_quotes=24):
        for row in thread['quotes']:
            rows[(row['sequence'],row['role'],row['turn_id'])]=row
    ordered=tuple(rows[key] for key in sorted(rows))
    return SharedContinuation(c.conversation_id,ordered,c.language,c.language_source,c.last_tone,
                              c.shared_sequence,time.monotonic()+48*3600)


def restore_shared_thread(record):
    """Replay quotes, not opaque segment tokens or the old speaker authority."""
    thread=FilAppel()
    for row in record.rows:
        # A browser can restart its turn counter on the next physical call.
        old_turn='past_'+hashlib.sha256((record.conversation_id+'|'+row['turn_id']).encode()).hexdigest()
        if row['role']=='user' and row['delivery']=='heard':
            thread.user(old_turn,row['speaker_id'],row['label'],row['text'],
                        verified=row['verified'],source=row['source'],
                        candidate_speaker_id=row.get('candidate_speaker_id'),candidate_label=row.get('candidate_label'),
                        attribution=row.get('attribution'),attribution_revision=row.get('attribution_revision',0))
        elif row['role']=='assistant' and row['delivery']=='played':
            token=thread.propose(old_turn,row['text'])
            if token:thread.delivered(token)
    return thread


class Journal:
    def __init__(self, root):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.file = root / "conversation.sqlite3"
        descriptor = os.open(self.file, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(descriptor)
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS turns (
                profile TEXT NOT NULL, call_id TEXT NOT NULL, turn_id TEXT NOT NULL,
                heard TEXT NOT NULL, say TEXT NOT NULL, recall_ms INTEGER, sent INTEGER NOT NULL DEFAULT 0,
                UNIQUE(profile, call_id, turn_id))""")
            columns={r[1] for r in db.execute("PRAGMA table_info(turns)")}
            for name, spec in (("job","TEXT"),("confirmed","INTEGER NOT NULL DEFAULT 0")):
                if name not in columns: db.execute(f"ALTER TABLE turns ADD COLUMN {name} {spec}")
            db.execute("CREATE TABLE IF NOT EXISTS lignes (poste TEXT PRIMARY KEY, contact TEXT NOT NULL, profil TEXT)")
            experience_luma.preparer(db)
            nom=(os.getenv('SAWM_APPEL_CONTACT') or '').strip() or CONTACT_EXEMPLE
            if len(nom)>60 or not re.fullmatch(r"[^\W\d_]+(?:[ '\u2019-][^\W\d_]+)*",nom):
                raise ValueError('SAWM_APPEL_CONTACT doit contenir un prénom de 60 caractères au maximum.')
            db.execute("INSERT OR IGNORE INTO lignes(poste, contact) VALUES (?,?)",(POSTE,nom))
            db.commit()

    def contact(self):
        return self.run("SELECT contact FROM lignes WHERE poste=?", (POSTE,))[0][0]

    def bind(self, profile):
        with closing(sqlite3.connect(self.file)) as db:
            changed=db.execute("UPDATE lignes SET profil=? WHERE poste=? AND (profil IS NULL OR profil=?)",
                               (profile,POSTE,profile)).rowcount
            db.commit()
        if changed != 1:
            raise ErreurMemoire("La voix vérifiée et le profil associé à cette ligne ne correspondent pas.")

    def forget(self):
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("DELETE FROM turns")
            db.execute("DELETE FROM points_de_vue")
            db.execute("UPDATE lignes SET profil=NULL WHERE poste=?", (POSTE,))
            db.commit()

    def run(self, sql, args=()):
        with closing(sqlite3.connect(self.file)) as db:
            rows = db.execute(sql, args).fetchall()
            db.commit()
            return rows

    def history(self, profile):
        rows = self.run("SELECT heard,say FROM turns WHERE profile=? ORDER BY rowid DESC LIMIT 8", (profile,))
        return [{"role":role, "content":v} for heard, say in reversed(rows)
                for role, v in (("user", heard), ("assistant", say)) if v]

    def recall_local(self, profile, query, *, limit=12):
        rows=self.run("SELECT rowid,call_id,turn_id,heard,say FROM turns WHERE profile=? AND heard!='' ORDER BY rowid DESC LIMIT 2000",(profile,))
        terms=set(MemoryRouter.terms(query.split(' — ',1)[0]))
        candidates=[]
        for rid,cid,tid,heard,say in rows:
            h=set(MemoryRouter.terms(heard));a=set(MemoryRouter.terms(say))
            hits=len(terms&h)*3+len(terms&a)
            if terms and not hits:continue
            text=f"[Échange antérieur n°{rid}] Vous : {heard}"
            if say:text+='\nLuma : '+say
            identity='local_'+hashlib.sha256((profile+'|'+cid+'|'+tid).encode()).hexdigest()[:32]
            candidates.append((hits,rid,{'id':identity,'texte':text[:2000],'type':'dialogue_local',
                                       'heard':heard,'origin':'journal_local'}))
        selected=sorted(candidates,key=lambda x:(x[0],x[1]),reverse=True)[:limit]
        # Original order within the selected episodes helps distinguish earlier and corrected statements.
        return [s for _,_,s in sorted(selected,key=lambda x:x[1])]

    def get(self, profile, call, turn):
        result = self.run("SELECT heard,say,recall_ms FROM turns WHERE profile=? AND call_id=? AND turn_id=?",
                          (profile, call, turn))
        if result and result[0][1]:
            return dict(zip(("heard","say","recall_ms"), result[0]))

    def save(self, profile, call, turn, heard, say="", ms=None, sent=0, avis=None, preuves=()):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("""INSERT INTO turns(profile,call_id,turn_id,heard,say,recall_ms,sent) VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(profile,call_id,turn_id) DO UPDATE SET say=excluded.say,recall_ms=excluded.recall_ms,sent=excluded.sent""",
                    (profile,call,turn,heard,say,ms,sent))
            experience_luma.proposer(db,profile,call,turn,avis,preuves)

    def submitted(self, row, profile, cid, tid, job):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("UPDATE turns SET sent=1,job=? WHERE rowid=? AND profile=?", (job,row,profile))
            db.execute("""UPDATE points_de_vue SET job=? WHERE profil=? AND appel=? AND tour=? AND statut='attente'""",
                       (job,profile,cid,tid))


def pcm(encoded, minimum):
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "Extrait vocal illisible.") from None
    if len(data) < minimum or len(data) % 2:
        raise HTTPException(422, "Extrait trop court. Parlez encore quelques secondes.")
    if not any(data):
        raise HTTPException(422, "Le microphone a envoyé du silence. Vérifiez le micro sélectionné.")
    return data


POSTE = "01"
MAX_SAMPLE = 16_000 * 2 * 12


def useful_speech(data):
    """Count voiced 20 ms frames; padding an « allô » with silence cannot verify a person."""
    frames = np.frombuffer(data[:len(data)//640*640],dtype="<i2").reshape(-1,320)
    if not len(frames):
        return b"",0
    rms = np.sqrt(np.mean(np.square(frames.astype(np.float32)),axis=1))
    mask = rms > max(65.0,min(350.0,float(np.percentile(rms,85))*.07))
    # Keep a little context on each side of a voiced frame; long pauses add no evidence.
    kept = np.convolve(np.pad(mask.astype(int),2),np.ones(5,dtype=int),mode="valid")>0
    return frames[kept].tobytes(), int(np.count_nonzero(mask))


def speech_intervals(data, start_ms=0):
    """Voiced original-time ranges; never count a rolling window twice."""
    frames=np.frombuffer(data[:len(data)//640*640],dtype='<i2').reshape(-1,320)
    if not len(frames):return []
    rms=np.sqrt(np.mean(np.square(frames.astype(np.float32)),axis=1))
    mask=rms>max(65.,min(350.,float(np.percentile(rms,85))*.07))
    ranges=[]
    for index,voiced in enumerate(mask):
        if not voiced:continue
        first=start_ms+index*20;last=first+20
        if ranges and ranges[-1][1]==first:ranges[-1]=(ranges[-1][0],last)
        else:ranges.append((first,last))
    return ranges


def create_app(state_dir=None, memory=None, model=None, continuity=None, voice=None, overlap=None, call_memory=None):
    root = Path(state_dir or os.getenv("SAWM_APPEL_ETAT", DEFAULT_STATE))
    memory = memory if memory is not None else Memoire(root)
    model = model if model is not None else Modele()
    voice = voice if voice is not None else creer_voix()
    continuity = continuity if continuity is not None else ContinuiteVocale()
    # Test applications using an injected owner-memory fake stay offline by default.
    if call_memory is None and os.getenv('LUMA_CALL_MEMORY_ENABLED')=='1' and isinstance(memory,Memoire):
        from memoire_appel import MemoireAppel
        call_memory=MemoireAppel(root)
    if overlap is None and os.getenv('LUMA_OVERLAP_ENABLED')=='1':
        from chevauchement import Chevauchement
        overlap=Chevauchement()
    research = Recherche()
    supervision = Supervision()
    trace = TraceAppel(root)
    original_event=supervision.event
    def observe_event(kind,**data):
        row=original_event(kind,**data)
        trace.event(kind,**data)
        return row
    supervision.event=observe_event
    def elapsed(c,tid,name,start,epoch=None,**data):
        ms=(time.perf_counter()-start)*1000
        supervision.measure(name,ms)
        trace.event('latency.stage',call_id=c.id,turn_id=tid,epoch=c.epoch if epoch is None else epoch,
                    speaker_id=c.worlds.active,stage=name,ms=round(ms,1),**data)
        return ms
    journal = Journal(root)
    call = None
    pending_callback=None
    profile_lock = asyncio.Lock()
    wake_writer = asyncio.Event()
    avis_soumis = asyncio.Event()
    last_write_error = ""
    background_reads = set()
    legacy_reconciled=set()
    known_call_memories=set()
    call_memory_ready=False
    call_memory_error=None

    def call_binding():
        if call_memory is None or not hasattr(call_memory,'binding_token'):return None
        try:return call_memory.binding_token()
        except Exception:return None

    def call_memory_status(c):
        out={'enabled':call_memory is not None,'provider':'basira' if call_memory is not None else None,
             'known':False,'queued':0,'accepted':0,'confirmed':0,'failed':0,
             'scope':'call/shared','expiry_hours':48,'expiry_deletes_remote':False}
        if call_memory is not None and c:
            try:out.update(call_memory.status(c.conversation_id))
            except Exception:out['last_error']='status_unavailable'
        if call_memory_error:out['last_error']=call_memory_error
        return out

    def bind_call_memory(c):
        def envelope(row):
            row={**row,'sequence':c.shared_sequence_offset+row['sequence']}
            row['turn_id']='call_'+hashlib.sha256((c.id+'|'+row['turn_id']).encode()).hexdigest()
            return row
        def corrected(row):
            c.dossiers.observe({**row,'sequence':c.shared_sequence_offset+row['sequence']})
            if call_memory is None or not call_memory_ready or not hasattr(call_memory,'amend'):return
            try:
                if not call_memory.amend(c.conversation_id,{**envelope(row),'shared':True}):
                    supervision.event('call_memory.amend',call_id=c.id,status='unavailable')
                if row.get('speaker_id')=='owner' and row.get('verified') is True and c.owner_profile and hasattr(call_memory,'bind_participant'):
                    call_memory.bind_participant(c.conversation_id,'owner',c.owner_profile)
            except Exception:supervision.event('call_memory.amend',call_id=c.id,status='unavailable')
        def heard(row):
            if row.get('role')=='user':c.heard_revision+=1
            elif row.get('role')=='assistant':c.naming.delivered(row['turn_id'],row['text'])
            c.dossiers.observe({**row,'sequence':c.shared_sequence_offset+row['sequence']})
            c.shared_sequence=max(c.shared_sequence,c.shared_sequence_offset+row['sequence'])
            if call_memory is None or not call_memory_ready:return
            try:
                # The physical call namespaces otherwise reusable browser turn IDs.
                if call_memory.enqueue(c.conversation_id,{**envelope(row),'shared':True}):known_call_memories.add(c.conversation_id)
                else:supervision.event('call_memory.enqueue',call_id=c.id,status='unavailable')
                if (row.get('speaker_id')=='owner' and row.get('verified') is True and c.owner_profile
                        and hasattr(call_memory,'bind_participant')):
                    call_memory.bind_participant(c.conversation_id,'owner',c.owner_profile)
            except Exception:
                supervision.event('call_memory.enqueue',call_id=c.id,status='unavailable')
        c.fil.on_event=heard;c.fil.on_attribution=corrected

    def associate_call_user(c,tid,text,*,clean=False,voiced_ms=0,vector=None):
        """Keep conversation association separate from this turn's voice proof."""
        session=c.live_sessions.get(tid) or {}
        retained=c.focus.snapshot()
        focus=({'speaker_id':retained['speaker_id'],'label':retained['label']} if retained['association_allowed'] else c.shared_focus)
        barrier=(not clean or voiced_ms>MAX_SAMPLE//32 or c.declared_other or c.owner_left and focus.get('speaker_id')=='owner' and not retained['association_allowed'] or handoff_cue(text)
                 or session.get('had_overlap') or session.get('had_voice_change') or session.get('handoff_announced'))
        if barrier or not retained['association_allowed'] and retained['speaker_id']:
            c.shared_focus.clear();return
        if c.verified_turn:return
        if not focus:return
        if not retained['association_allowed'] and (time.monotonic()-focus['at']>120 or voiced_ms>2400):return
        if focus.get('owner_profile') and focus['owner_profile']!=c.owner_profile:return
        observed=vector if vector is not None else c.latest_vector
        scored=comparer(observed,c.owner_references or ([c.voice_anchor] if c.voice_anchor else []),c.worlds.guests.values())
        candidate=scored['candidate'];margin=exact_voice_margin(scored)
        refs=(c.owner_references or [c.voice_anchor]) if focus['speaker_id']=='owner' else []
        world=c.worlds.guests.get(focus['speaker_id'])
        if world:refs=world.anchors or [world.anchor]
        score=resemblance(observed,refs)
        if not retained['association_allowed'] and (candidate and candidate!=focus['speaker_id'] or margin is not None and margin<.06
                or score is not None and score<=.38):
            c.shared_focus.clear();return
        if c.fil.associate_user(tid,focus['speaker_id'],focus['label']):
            c.speaker_updates[tid]={'turn_id':tid,'speaker_id':focus['speaker_id'],'name':focus['label'],
                'verified':False,'recognition':'continuity_pending','source':'conversation_continuity'}
            while len(c.speaker_updates)>40:c.speaker_updates.pop(next(iter(c.speaker_updates)))

    def observe_focus(c,*,raw='clean',text='',vector=None,voiced_ms=0,confirm=False):
        """Keep the recognized caller separate from this capture's proof."""
        prior=c.focus.snapshot();sid=prior['speaker_id']
        c.focus_last_raw=raw
        claim=identite_declaree(text,c.contact)
        contradiction=claim['decision']=='autre' and (sid=='owner' or
            claim.get('prenom') and prior['label'] and not meme_prenom(claim['prenom'],prior['label']))
        scored=comparer(vector,c.owner_references or ([c.voice_anchor] if c.voice_anchor else []),c.worlds.guests.values())
        world=c.worlds.guests.get(sid)
        refs=(c.owner_references or ([c.voice_anchor] if c.voice_anchor else [])) if sid=='owner' else (world.anchors or [world.anchor]) if world else []
        score=resemblance(vector,refs)
        candidate=scored['candidate']
        best=next((r['score'] for r in scored['candidates'] if r['speaker_id']==candidate),None)
        # A phonetic fragment may suspect a switch, but only a complete useful
        # take can remove the conversational identity. Private preview has its
        # own stricter gates and remains independent.
        challenger=bool(voiced_ms>=700 and candidate not in (None,sid) and best is not None
                        and score is not None and best>=.80 and best-score>=.10)
        c.focus.observe(raw_status=raw,candidate_sid=candidate if voiced_ms>=700 else None,
                        candidate_score=best,focus_score=score if voiced_ms>=2000 or challenger else None,
                        handoff=handoff_cue(text),contradiction=bool(contradiction))
        if confirm and raw=='clean' and not handoff_cue(text) and not contradiction:
            if c.verified_turn and c.identity=='owner':
                c.focus.confirm('owner',c.contact,verified=True,exact=True)
            else:
                world=c.worlds.guests.get(c.worlds.active);current=c.focus.snapshot()['speaker_id']
                if world and world.name and candidate==world.key and current in (None,world.key):
                    c.focus.confirm(world.key,world.name,verified=True,exact=True)
        state=c.focus.snapshot()
        if raw!='clean' or prior['speaker_id']!=state['speaker_id'] or prior['association_allowed'] and not state['association_allowed']:
            c.focus_generation+=1
        if raw!='clean':c.focus_audio.discard()
        if prior['speaker_id'] and not state['speaker_id']:
            c.shared_focus.clear();c.focus_audio.clear();c.focus_audio_binding=None
        return state

    def queue_focus_validation(c,tid,data,vector,voiced_ms,*,raw='clean',text=''):
        """Coalesce only compatible clean speech; the receipt teaches future
        comparisons, never the active identity or any historical attribution.
        """
        focus=c.focus.snapshot();session=c.live_sessions.get(tid) or {}
        binding=(c.owner_profile,focus['speaker_id'])
        if c.focus_audio_binding!=binding:
            c.focus_audio.clear();c.focus_audio_binding=binding
        pending=bool(focus['speaker_id']=='owner' and focus['confirmed_for_call'] and raw=='clean'
            and focus['confirmation_pending'] and not c.verified_turn and c.owner_profile
            and not any((w.claimed_other or w.conflict_owner) and
                (resemblance(vector,w.anchors or [w.anchor]) or 0)>=.66 for w in c.worlds.guests.values()))
        claim=identite_declaree(text,c.contact)
        sample=c.focus_audio.add(data,vector,useful_ms=voiced_ms,pending=pending,raw_status=raw,
            handoff=handoff_cue(text) or bool(session.get('handoff_announced')),
            contradiction=claim['decision']=='autre' or bool(session.get('had_voice_change') or session.get('had_overlap')))
        if not sample:return False
        digest=hashlib.sha256(sample).hexdigest()
        if not c.native_rechecks.reserve(c.native_recheck_lane or 'speaker_focus_owner',digest,
                                        useful_ms=len(sample)//32,eligible=True):return False
        validation_tid='focus_'+digest[:24]
        c.focus_native_guards[validation_tid]={'profile':c.owner_profile,'generation':c.focus_generation}
        while len(c.focus_native_guards)>8:c.focus_native_guards.pop(next(iter(c.focus_native_guards)))
        try:native_check(c,sample,c.owner_profile,validation_tid)
        except ErreurMemoire:
            c.focus_native_guards.pop(validation_tid,None);return False
        supervision.event('speaker.validation',call_id=c.id,turn_id=tid,speaker_id='owner',
            state='pending',method='Basira',voiced_ms=len(sample)//32,reason='retained_speaker')
        return True

    def remember_language(c,text):
        opposite='en' if c.language=='fr' else 'fr'
        explicit=desired_language(text,opposite,allow_greeting=False)
        value=desired_language(text,c.language,allow_greeting=c.language_source=='default')
        if explicit!=opposite:c.language_source='live_utterance'
        if value!=c.language:
            c.language=value;c.language_source='live_utterance'
            trace.event('language.changed',call_id=c.id,epoch=c.epoch,language=value)

    def repeat_line(c):
        return 'Could you say that again, please?' if c.language=='en' else 'Vous pouvez répéter, s’il vous plaît ?'

    def native_anonymous_recheck(c,sid,clip,voiced_ms):
        # This lane remembers only retry cost after attribution abstains. It
        # never restores a speaker, profile, name or personal-memory scope.
        if sid in c.worlds.guests:c.native_recheck_lane=sid
        else:sid=c.native_recheck_lane
        # Without a tracked anonymous voice, retain the existing fresh native
        # proof path (also used when local embeddings are unavailable).
        if sid is None:return True
        world=c.worlds.guests.get(sid)
        eligible=bool((c.reprise or c.owner_profile) and (world is None or
            not world.claimed_other and not world.conflict_owner and not world.owner_reference
            and (not world.name or meme_prenom(world.name,c.contact))))
        allowed=c.native_rechecks.reserve(sid,hashlib.sha256(clip).hexdigest(),useful_ms=voiced_ms,eligible=eligible)
        if allowed:supervision.event('speaker.recheck',call_id=c.id,turn_id=c.turn_id,speaker_id=sid,
            state='started',voiced_ms=voiced_ms,language=c.language,reason='anonymous_speaker')
        return allowed

    def guest_name_question(c,tid,text):
        if c.focus.snapshot()['speaker_id']:return None
        world=c.worlds.guests.get(c.worlds.active)
        if not world or c.identity!='guest' or c.verified_turn or fin_sujet(text) or handoff_cue(text):return None
        ready=world.voiced>=150 or any(row.get('speaker_id')==world.key and row.get('ready')
                                       for row in c.voice_bank.view())
        question=c.naming.reserve(world.key,tid,ready=bool(ready),name=world.name,language=c.language,
                                  suppressed=c.overlap_state.get('status') not in (None,'clean'))
        if question:c.name_target=world.key;c.asked_name=True
        if question:supervision.event('speaker.name_requested',call_id=c.id,turn_id=tid,speaker_id=world.key,language=c.language)
        return question

    def bind_short_name_reply(c,claim,vector,voiced_ms):
        world=c.worlds.guests.get(c.name_target)
        if (not world or not c.asked_name or not c.naming.heard(world.key)
                or not claim.get('prenom') or voiced_ms>=700):return False
        if vector is not None or c.shared_focus.get('speaker_id')!=world.key:return False
        world.name=claim['prenom'];world.claimed_other=claim['decision']=='autre'
        cancel_personal_reads(c)
        if c.worlds.active!=world.key:c.epoch+=1
        c.worlds.active=world.key;c.identity='guest';c.profile='';c.verified_turn=False
        c.name=world.name;c.recognition='declared_guest';c.current=list(world.history)
        c.asked_name=False;c.name_target=None;c.naming.declared(world.key)
        name_live_speaker(c,world.key,world.name)
        return True

    async def transcribe(c,data):
        token=CALL_LANGUAGE.set(c.language)
        try:return await model.transcribe(data)
        finally:CALL_LANGUAGE.reset(token)

    async def synthesize(c,text,ton):
        token=CALL_LANGUAGE.set(c.language if c else 'fr')
        try:return await voice.synthese(text,ton)
        finally:CALL_LANGUAGE.reset(token)

    def schedule_shared_recall(c,tid,query):
        query=' '.join(query.split())[:1500] if isinstance(query,str) else ''
        if not c.dossiers.plan(query)['read']:return
        binding=call_binding()
        if hasattr(call_memory,'binding_token') and not binding:return
        now=time.monotonic();key=simple(query)
        cached=c.call_memory_cache.get(key)
        due=cached is None or cached.get('space')!=binding or now-cached['at']>(15 if cached['rows'] else 1)
        if (call_memory_ready and query and len(query.split())>=3 and due
                and key not in c.call_memory_reads and len(c.call_memory_reads)<2):
            async def read_shared():
                begun=time.perf_counter()
                try:
                    rows=await call_memory.recall(c.conversation_id,query,limit=8)
                    if call is c and c.phase!='termine' and call_binding()==binding:
                        c.call_memory_cache[key]={'at':time.monotonic(),'rows':rows[:8] if isinstance(rows,list) else [],'space':binding}
                        while len(c.call_memory_cache)>8:c.call_memory_cache.pop(next(iter(c.call_memory_cache)))
                        supervision.event('call_memory.recall',call_id=c.id,turn_id=tid,status='complete',
                                          sources_count=len(c.call_memory_cache[key]['rows']))
                except asyncio.CancelledError:raise
                except Exception:
                    if call is c and c.phase!='termine':
                        c.call_memory_cache[key]={'at':time.monotonic(),'rows':[],'space':binding}
                    supervision.event('call_memory.recall',call_id=c.id,turn_id=tid,status='unavailable')
                finally:
                    elapsed(c,tid,'call_memory_recall_ms',begun)
                    c.call_memory_reads.pop(key,None)
            task=asyncio.create_task(read_shared());c.call_memory_reads[key]=task
            background_reads.add(task);task.add_done_callback(background_reads.discard)

    def shared_person_query(c,query):
        return c.dossiers.plan(query)['cross_speaker'] or bool(re.search(
            r"\b(?:autre|invite|interlocuteur|ensemble|notre appel|cet appel|chatgpt|meeting|other|guest|our call|this call|disait|avait dit|what did)\b",simple(query)))

    def schedule_person_calls(c,tid,query,*,authorized=False):
        if (authorized is not True or not call_memory_ready or not hasattr(call_memory,'recall_person') or not c.verified_turn
                or c.identity!='owner' or c.profile!=c.owner_profile or not c.dossiers.plan(query)['read']):return
        profile,epoch=c.profile,c.epoch
        binding=call_binding()
        if hasattr(call_memory,'binding_token') and not binding:return
        shared=shared_person_query(c,query)
        key='person:'+simple(query)
        cached=c.call_memory_cache.get(key)
        if (cached and cached.get('profile')==profile and cached.get('epoch')==epoch and cached.get('space')==binding
                and time.monotonic()-cached['at']<15 or key in c.call_memory_reads or len(c.call_memory_reads)>=2):return
        async def read():
            try:
                rows=await call_memory.recall_person(profile,query,limit=8,include_shared=shared)
                if (call is c and c.phase!='termine' and c.verified_turn and c.identity=='owner'
                        and c.profile==profile==c.owner_profile and c.epoch==epoch and call_binding()==binding):
                    c.call_memory_cache[key]={'at':time.monotonic(),'rows':rows[:8],'scope':'person-associated',
                                              'profile':profile,'epoch':epoch,'space':binding}
                    while len(c.call_memory_cache)>8:c.call_memory_cache.pop(next(iter(c.call_memory_cache)))
            except asyncio.CancelledError:raise
            except Exception:supervision.event('call_memory.person',call_id=c.id,turn_id=tid,status='unavailable')
            finally:c.call_memory_reads.pop(key,None)
        task=asyncio.create_task(read());c.call_memory_reads[key]=task
        background_reads.add(task);task.add_done_callback(background_reads.discard)

    async def express(c,tid,history,text,memories,reprise,*,_call_query=None,**opts):
        focus=c.focus.snapshot()
        speaker={**SPEAKER.get(),'conversation_speaker':focus}
        if focus['association_allowed'] and speaker.get('attribution_tour')=='unassigned':
            speaker['attribution_tour']='continuity_pending'
        token=SPEAKER.set(speaker)
        try:return await express_reply(c,tid,history,text,memories,reprise,_call_query=_call_query,**opts)
        finally:SPEAKER.reset(token)

    async def express_reply(c,tid,history,text,memories,reprise,*,_call_query=None,**opts):
        """Local speaker threads are immediate; native shared evidence never stalls audio."""
        query=(_call_query if _call_query is not None else text)
        remember_language(c,query)
        query=' '.join(query.split())[:1500] if isinstance(query,str) else ''
        completion=fin_sujet(query)
        if completion:
            if c.language=='en':return Replique('Very well. Have a good day.' if completion=='farewell' else 'All right, we can leave it there.','chaleureux')
            return Replique('Très bien, bonne journée à vous.' if completion=='farewell' else 'Très bien, on en reste là.','chaleureux')
        question=guest_name_question(c,tid,query) if opts.get('guest') is True else None
        if question:return Replique(question,'curieux')
        threads=c.fil.threads(query=query,max_speakers=4,max_quotes=3)
        for thread in threads:
            for quote in thread['quotes']:quote['text']=quote['text'][:600]
        schedule_shared_recall(c,tid,query)
        private_turn=(opts.get('guest') is not True and SPEAKER.get().get('memory_scope')=='person/private'
                      and SPEAKER.get().get('attribution_tour')=='owner_verified'
                      and c.verified_turn and c.identity=='owner' and c.profile==c.owner_profile)
        schedule_person_calls(c,tid,query,authorized=private_turn)
        now=time.monotonic()
        binding=call_binding()
        evidence=[];seen=set()
        candidates=[]
        resume_query=not MemoryRouter.terms(query) and bool(re.search(r"\b(?:repren\w*|continue|on en etait|resume|pick up)\b",simple(query)))
        if call_memory_ready and hasattr(call_memory,'local_context'):
            try:candidates.extend({**row,'query_match':resume_query} for row in call_memory.local_context(c.conversation_id,query,limit=8))
            except Exception:pass
        if call_memory_ready and hasattr(call_memory,'local_person_context') and private_turn:
            try:
                candidates.extend({**row,'query_match':resume_query} for row in call_memory.local_person_context(
                    c.profile,query,limit=8,include_shared=shared_person_query(c,query)))
            except Exception:pass
        for key,cached in sorted(c.call_memory_cache.items(),key=lambda item:item[1]['at'],reverse=True):
            if now-cached['at']>30:continue
            if cached.get('space')!=binding or hasattr(call_memory,'binding_token') and not binding:continue
            if cached.get('scope')=='person-associated' and not(private_turn
                    and c.profile==cached.get('profile') and c.epoch==cached.get('epoch')):continue
            candidates.extend({**row,'query_match':key in {simple(query),'person:'+simple(query)}} for row in cached['rows'])
        resolved={}
        for row in candidates:
            base=row.get('base_event') or row.get('event') or row.get('evidence_id')
            if not isinstance(base,str):continue
            key=(row.get('call_token',row.get('call','')),base)
            old=resolved.get(key)
            revision=row.get('attribution_revision',0)
            if type(revision) is not int:revision=0
            if old is None or revision>old.get('attribution_revision',0) or revision==old.get('attribution_revision',0) and row.get('origin')=='local_call':
                resolved[key]={**row,'attribution_revision':revision,
                    'query_match':row.get('query_match') is True or bool(old and old.get('query_match'))}
            elif row.get('query_match') is True:old['query_match']=True
        selected=c.dossiers.filter_evidence([{**row,'scope':'call/shared'} for row in resolved.values()],query)
        for row in selected:
            identity=row.get('event') or row.get('evidence_id')
            if identity and identity not in seen:
                evidence.append(row);seen.add(identity)
            if len(evidence)>=8:break
        threads_token=CALL_THREADS.set(tuple(threads));evidence_token=CALL_EVIDENCE.set(tuple(evidence))
        dossier_token=CALL_DOSSIERS.set({'plan':c.dossiers.plan(query),'topics':c.dossiers.context(query)})
        language_token=CALL_LANGUAGE.set(c.language)
        try:return await model.expression(history,text,memories,reprise,**opts)
        finally:
            CALL_LANGUAGE.reset(language_token)
            CALL_EVIDENCE.reset(evidence_token);CALL_THREADS.reset(threads_token);CALL_DOSSIERS.reset(dossier_token)

    def name_live_speaker(c,speaker,label):
        world=c.worlds.guests.get(speaker)
        if world:world.name=label
        c.naming.declared(speaker)
        if c.name_target==speaker:c.name_target=None;c.asked_name=False
        for old_tid in c.fil.name_speaker(speaker,label):
            c.speaker_updates[old_tid]={'turn_id':old_tid,'speaker_id':speaker,'name':label,
                'verified':False,'source':'stable_guest_name','recognition':'local_guest'}
            while len(c.speaker_updates)>40:c.speaker_updates.pop(next(iter(c.speaker_updates)))

    async def writer():
        nonlocal last_write_error
        while True:
            try:
                await asyncio.wait_for(wake_writer.wait(), 12)
            except TimeoutError:
                pass
            wake_writer.clear()
            while True:
                async with profile_lock:
                    # Always bind an outstanding write to its original biometric profile.
                    if not journal.run("SELECT 1 FROM turns WHERE sent=0 AND heard!='' LIMIT 1"):
                        break
                    state = await memory.readiness()
                    profile = state.get("profile") if state.get("enrolled") else None
                    if not profile:
                        break
                    if isinstance(memory,Memoire) and profile not in legacy_reconciled:
                        # Replaying identical native event IDs recovers old receipts without creating duplicate events.
                        journal.run("UPDATE turns SET sent=0 WHERE profile=? AND sent=1 AND job IS NULL AND trim(heard)!='' AND trim(say)!=''",(profile,))
                        legacy_reconciled.add(profile)
                    rows = journal.run("SELECT rowid,call_id,turn_id,heard,say FROM turns WHERE sent=0 AND heard!='' AND profile=? ORDER BY rowid LIMIT 20", (profile,))
                    if not rows:
                        break
                    ready=[r for r in rows if r[4] or not(call and call.id==r[1] and (task:=call.turns.get(r[2])) and not task.done())]
                    if not ready:break
                    row, cid, tid, heard, say = ready[0]
                    try:
                        job = await memory.remember(heard, say, cid+"-"+tid)
                    except Exception:
                        last_write_error = "Écriture Basira en attente. Le tour est conservé sur ce Mac."
                        break
                    journal.submitted(row,profile,cid,tid,job)
                    avis_soumis.set()
                    last_write_error = ""
                    supervision.event("memory.accepted",call_id=cid,turn_id=tid,job_id=job)

    async def appliquer_avis():
        while True:
            avis_soumis.clear()
            for profil, job in journal.run("SELECT profile,job FROM turns WHERE sent=1 AND confirmed=0 AND job IS NOT NULL GROUP BY profile,job LIMIT 8"):
                try:
                    if await memory.confirm_job(job,profile=profil):
                        journal.run("UPDATE turns SET confirmed=1 WHERE profile=? AND job=?",(profil,job))
                        experience_luma.confirmer(journal.file,profil,job)
                        supervision.event('memory.confirmed',job_id=job)
                except ConfirmationDefinitive:
                    journal.run("UPDATE turns SET confirmed=-1 WHERE profile=? AND job=?",(profil,job))
                    supervision.event('memory.error',error='Dépôt définitivement non confirmé')
                except (ErreurMemoire,AttributeError): pass
            en_attente = journal.run("""SELECT profil,job FROM points_de_vue
                WHERE statut='attente' AND job IS NOT NULL ORDER BY rowid LIMIT 8""")
            for profil, job in en_attente:
                try:
                    if await memory.confirm_job(job,profile=profil):
                        experience_luma.confirmer(journal.file,profil,job)
                except ConfirmationDefinitive:
                    journal.run("UPDATE points_de_vue SET statut='non_confirme' WHERE profil=? AND job=? AND statut='attente'",(profil,job))
                except ErreurMemoire:
                    # Pas de confirmation d’origine : la proposition ne devient jamais un avis établi.
                    continue
            try:
                await asyncio.wait_for(avis_soumis.wait(), 3 if en_attente or journal.run("SELECT 1 FROM turns WHERE sent=1 AND confirmed=0 AND job IS NOT NULL LIMIT 1") else 60)
            except TimeoutError:
                pass

    @asynccontextmanager
    async def lifespan(app):
        nonlocal call_memory_ready,call_memory_error
        if call_memory is not None:
            try:
                await call_memory.start();call_memory_ready=True
            except Exception:call_memory_error='start_unavailable'
        task = asyncio.create_task(writer())
        projection = asyncio.create_task(appliquer_avis())
        warm = asyncio.create_task(voice.prechauffer())
        warm_continuity = asyncio.create_task(continuity.warm())
        wake_writer.set()
        try:
            yield
        finally:
            stop(call)
            projection.cancel()
            with suppress(asyncio.CancelledError):
                await projection
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            warm.cancel()
            with suppress(asyncio.CancelledError, RuntimeError):
                await warm
            for read in list(background_reads): read.cancel()
            if background_reads: await asyncio.gather(*background_reads,return_exceptions=True)
            warm_continuity.cancel()
            with suppress(asyncio.CancelledError): await warm_continuity
            await continuity.close()
            if overlap is not None:await overlap.close()
            await voice.close()
            await research.close()
            if call_memory is not None:
                try:await call_memory.close(flush_timeout=1.0)
                except Exception:pass
                call_memory_ready=False
            trace.close()
            if hasattr(model,'close'): await model.close()
            close_transport()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def local_only(req: Request, next_handler):
        host = req.headers.get("host", "")
        if not re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d{1,5})?", host):
            return JSONResponse({"detail":"Accès local uniquement."}, status_code=403)
        if req.method == "POST":
            origin = req.headers.get("origin")
            if (origin and origin != "http://" + host) or req.headers.get("x-appel-local") != "1":
                return JSONResponse({"detail":"Requête locale attendue."}, status_code=403)
            if req.headers.get("content-type","").split(";")[0] != "application/json":
                return JSONResponse({"detail":"JSON attendu."}, status_code=415)
            size = req.headers.get("content-length","")
            if not size.isdigit() or int(size) > 4_060_000:
                return JSONResponse({"detail":"Enregistrement trop volumineux."}, status_code=413)
        response = await next_handler(req)
        response.headers.update({"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff",
                                 "Referrer-Policy":"no-referrer", "X-Frame-Options":"DENY",
                                 "Permissions-Policy":"microphone=(self), camera=()",
                                 "Content-Security-Policy":"default-src 'self'; script-src 'self' blob:; worker-src 'self' blob:; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})
        return response

    @app.exception_handler(ErreurMemoire)
    async def memory_error(req, exc):
        return JSONResponse({"detail":str(exc)}, status_code=503)

    @app.exception_handler(RuntimeError)
    async def model_error(req, exc):
        return JSONResponse({"detail":str(exc)}, status_code=503)

    @app.exception_handler(ErreurGeneration)
    async def generation_error(req, exc):
        return JSONResponse({"detail":str(exc), "code":"generation_indisponible"}, status_code=503)

    @app.get("/")
    async def index():
        return FileResponse(HERE / "index.html")

    @app.get("/app.js")
    async def script():
        return FileResponse(HERE / "app.js", media_type="text/javascript")

    @app.get("/style.css")
    async def style():
        return FileResponse(HERE / "style.css", media_type="text/css")

    @app.get("/assets/{name}")
    async def asset(name: str):
        allowed = {"basira-landing-flower.webp", "favicon-sawm-company.svg", "archivo-latin.woff2", "jetbrainsmono-latin.woff2"}
        if name not in allowed or not (HERE / "assets" / name).is_file():
            raise HTTPException(404)
        return FileResponse(HERE / "assets" / name)

    @app.get("/api/ligne")
    async def line():
        return {"service":"sawm-appel-vocal-local","version":24}

    @app.get("/api/status")
    async def status():
        m, b = await asyncio.gather(model.readiness(), memory.readiness())
        return {"modele":m, "memoire":{"ok":b["ok"],"detail":last_write_error or b["detail"]},
                "enrolled":bool(b.get("enrolled")), "migration":bool(b.get("migration")),
                "needs_consent":not b.get("enrolled") or bool(b.get("migration")),
                "can_forget":bool(b.get("can_forget") or b.get("enrolled")),
                "voice_backend":b.get("voice_backend","remote"),
                "voice_continuity_available":continuity.available(),
                "overlap":overlap_status(),
                "voix":voice.status() if hasattr(voice,'status') else {"ok":True,"provider":"kokoro","streaming":False},
                "can_start":m["ok"] and b["ok"]}

    def active(cid):
        if not call or call.id != cid or call.phase == "termine":
            raise HTTPException(409, "Cet appel a pris fin.")
        return call

    def overlap_status():
        try:ready=bool(overlap is not None and overlap.available())
        except Exception:ready=False
        return {'enabled':overlap is not None,'available':ready,'beta':True,
                'max_speakers':2,'max_seconds':12,'processing':'after_utterance',
                'background':overlap is not None,'background_window_ms':3000,'background_interval_ms':1000,
                'last_status':call.overlap_state.get('status') if call else None}

    def stop(c):
        if c:
            trace.event('call.end',call_id=c.id,epoch=c.epoch,**{'context_events_count':c.fil.snapshot()['events']})
            c.phase = "termine"
            c.epoch += 1
            for task in list(c.audio_tasks.values()): task.cancel()
            c.audio_tasks.clear()
            for group in c.speech_tasks.values():
                for task in group: task.cancel()
            c.speech_tasks.clear()
            c.transcripts.clear()
            for pre in c.voice_prefetch.values(): pre[0].cancel()
            c.voice_prefetch.clear()
            for task in c.native_checks.values():task.cancel()
            c.native_checks.clear()
            c.overlap_state.clear();c.overlap_inputs.clear()
            if c.live_scan:c.live_scan.cancel()
            c.live_scan=None;c.live_sessions.clear();c.live_cache.clear();c.live_progress.clear();c.voice_bank.clear();c.live_clock_ms=0
            c.shared_inputs.clear();c.listen_cache.clear();c.response_cache.clear()
            cancel_personal_reads(c);c.personal_cache.clear();c.live_partial.clear();c.recall_context_at=0
            for task in list(c.call_memory_reads.values()):task.cancel()
            c.call_memory_reads.clear();c.call_memory_cache.clear()
            if c.resume_read: c.resume_read.cancel()
            if c.voice_check: c.voice_check.cancel()
            c.profile = ""
            c.voice_anchor=None
            c.owner_references.clear();c.voice_tracking.clear()
            c.owner_profile=''
            c.owner_capture_proof.clear();c.response_owner_proofs.clear();c.monitor.reset()
            c.fil.clear();c.private_snapshot.clear();c.shared_focus.clear();c.dossiers.clear()
            c.naming.clear();c.native_rechecks.clear();c.name_target=None
            c.native_recheck_lane=None
            c.focus.clear()
            c.focus_audio.clear();c.focus_audio_binding=None
            c.focus_generation+=1;c.focus_native_guards.clear()
            c.streamed_turns.clear()
            c.voice_takes.clear();c.speaker_updates.clear()
            c.worlds.clear()
            for task in c.observations.values():task.cancel()
            c.observations.clear()
            if c.anchor_task:c.anchor_task.cancel()
            c.anchor_task=None
            c.sample.clear()
            c.current.clear()
            c.cache.clear()
            c.recall_context = None
            c.resume_read = None
            c.voice_check = None
            c.read_subject = ""
            c.waiting_line = None
            for task in list(c.turns.values()):
                task.cancel()

    @app.post("/api/start")
    async def start(req:Start | None=None):
        nonlocal call,pending_callback
        health = await status()
        if not health["can_start"]:
            raise HTTPException(503, "Un service est indisponible. Consultez les détails sur la page.")
        stop(call)
        call = Call(contact=journal.contact(),reprise=health["enrolled"] or health["migration"], needs_consent=health["needs_consent"])
        retained=pending_callback;pending_callback=None
        if retained is not None and time.monotonic()<retained.expires:
            call.conversation_id=retained.conversation_id;call.shared_continuation=True
            call.language=retained.language;call.language_source=retained.language_source
            call.last_tone=retained.last_tone
            call.fil=restore_shared_thread(retained)
            call.shared_sequence=retained.sequence;call.shared_sequence_offset=retained.sequence
            for row in retained.rows:call.dossiers.observe(row)
        if req is not None and req.language is not None:
            call.language=req.language;call.language_source='explicit_selection'
        bind_call_memory(call)
        if call.shared_continuation:
            query=' '.join(row['text'] for row in reversed(call.fil.context()) if row['role']=='user')[:1500]
            schedule_shared_recall(call,'callback',query)
        trace.event('call.start',call_id=call.id,epoch=call.epoch)
        return {"call_id":call.id,'conversation_id':call.conversation_id,'shared_continuation':call.shared_continuation,
                'language':call.language,"reprise":call.reprise, "enrolled":health["enrolled"],
                "needs_consent":call.needs_consent, "contact_name":call.contact, "poste":POSTE, "migration":health["migration"]}

    @app.post("/api/answer")
    async def answer(req: Answer):
        c = active(req.call_id)
        if c.needs_consent and not req.consent:
            raise HTTPException(403, "Votre accord est nécessaire pour enregistrer l’empreinte dans Basira.")
        c.consent = c.consent or req.consent
        if c.phase == "sonnerie":
            c.phase = "ecoute"
        say="" if c.reprise else (f"Hello {c.contact}, I’m Luma, the AI assistant. Do you have a minute?" if c.language=='en' else
                                   f"Bonjour {c.contact}, c’est Luma, l’assistante IA. Vous avez une minute ?")
        return {"ok":True,"reprise":c.reprise,'language':c.language,"ton":"chaleureux","say":say,
                "segment_id":c.fil.propose('greeting',say)}

    @app.get("/api/progress")
    async def progress(call_id: str):
        c = active(call_id)
        waiting = c.phase in ("rappel_memoire","inscription","identification","reponse") and c.waiting_line
        return {"phase":c.phase, "turn_id":c.turn_id,
                "attente":{"texte":c.waiting_line,"ton":"pensif"} if waiting else None}

    async def read_context(query):
        start = time.perf_counter()
        try:
            emit('memory.query',query=query,level=MemoryRouter.level(query))
            context = await memory.recall_context(query)
        except (ErreurMemoire, TimeoutError) as exc:
            emit('memory.error',error=str(exc),level=MemoryRouter.level(query))
            return None, None
        return context, round((time.perf_counter()-start)*1000)

    async def resume_context(c, profile, query, tid=None):
        source_epoch=c.epoch
        source_subject=getattr(asyncio.current_task(),'personal_subject',c.read_subject)
        source_kind=getattr(asyncio.current_task(),'personal_kind','quick')
        def current():
            return (call is c and c.phase != "termine" and c.identity == "owner"
                    and c.profile == c.owner_profile == profile and c.epoch==source_epoch
                    and (c.resume_read is asyncio.current_task() or asyncio.current_task() in c.personal_reads.values()))
        # Reads use a validated profile snapshot and never queue behind cloud writes.
        if not current(): return None,None
        begun=time.perf_counter()
        try:result = await asyncio.wait_for(read_context(query),20)
        except TimeoutError:result=(None,None)
        elapsed(c,tid,'memory_backend_ms',begun,epoch=source_epoch,sources_count=len((result[0] or {}).get('sources',[])))
        if not current():return None,None
        if result[0] is not None:
            remember_personal_context(c,result[0],source_subject,kind=source_kind)
            c.personal_read_status='ready'
        else:c.personal_read_status='unavailable';c.personal_error_at=time.monotonic()
        return result

    def personal_topic(text):
        return ' '.join(sorted(set(MemoryRouter.terms(text))))[:240] or 'current context'

    def quick_personal_query(text):
        # A continuity phrase must not silently choose the historical/deep SDK route.
        terms=[word for word in MemoryRouter.terms(text) if not MemoryRouter.explicit(word) and not historical_request(word)]
        return ' '.join(dict.fromkeys(terms))[:1500] or 'contexte utile projets contraintes preferences'

    def remember_personal_context(c,context,subject,*,kind='quick',at=None):
        if not c.profile or c.profile!=c.owner_profile:return
        topic=personal_topic(subject) if kind=='quick' else simple(subject)[:240]
        key=(c.profile,c.epoch,kind,topic)
        c.personal_cache[key]={'context':context,'subject':subject,'at':time.monotonic() if at is None else at}
        while len(c.personal_cache)>8:c.personal_cache.pop(next(iter(c.personal_cache)))

    def cached_personal_context(c,subject,*,followup=False,for_model=True):
        if not(c.identity=='owner' and c.profile and c.profile==c.owner_profile):return None
        if for_model and not c.verified_turn:return None
        now=time.monotonic()
        for key,row in list(c.personal_cache.items()):
            if now-row['at']>=60:c.personal_cache.pop(key,None)
        if (followup and c.recall_context is not None and c.recall_context_at
                and now-c.recall_context_at<60):return c.recall_context,c.recall_subject,c.recall_context_at
        candidates=[row for key,row in c.personal_cache.items() if key[:2]==(c.profile,c.epoch)
                    and key[2]=='quick' and (followup or key[-1]=='current context' or MemoryRouter.compatible(row['subject'],subject))]
        if candidates:
            row=max(candidates,key=lambda row:row['at'])
            return row['context'],row['subject'],row['at']
        return None

    def invalidate_personal_preview(c,tid=None):
        if tid is None:c.safe_owner_preview.clear()
        else:c.safe_owner_preview.pop(tid,None)
        for key,task in list(c.personal_reads.items()):
            preview=getattr(task,'personal_preview_tid',None)
            if preview is not None and (tid is None or preview==tid):
                task.cancel();c.personal_reads.pop(key,None)
                if c.resume_read is task:c.resume_read=None

    def cancel_personal_reads(c):
        for task in tuple(c.personal_reads.values()):task.cancel()
        c.personal_reads.clear()
        if c.resume_read:c.resume_read.cancel()
        c.resume_read=None;c.safe_owner_preview.clear();c.personal_read_status='idle'

    def queue_personal_read(c,tid,text,*,kind='quick',force=False):
        if not(c.identity=='owner' and c.profile and c.profile==c.owner_profile):return None
        if not force and c.personal_error_at and time.monotonic()-c.personal_error_at<2:return None
        topic=personal_topic(text) if kind=='quick' else simple(text)[:240]
        key=(c.profile,c.epoch,kind,topic)
        for old,task in list(c.personal_reads.items()):
            if task.done():c.personal_reads.pop(old,None)
        for old,task in c.personal_reads.items():
            if old[:3]==key[:3] and (old==key or kind=='quick' and (old[-1]=='current context' or MemoryRouter.compatible(old[-1],topic))):
                return task
        if not force and kind=='quick' and cached_personal_context(c,text,for_model=False):return None
        if len(c.personal_reads)>=2:
            if not force:return None
            old=next(iter(c.personal_reads));c.personal_reads.pop(old).cancel()
        query=quick_personal_query(text) if kind=='quick' else ('[REPRISE_APPEL] '+text if kind=='resume' else MemoryRouter.query(text))
        task=asyncio.create_task(resume_context(c,c.profile,query,tid))
        task.personal_subject=text;task.personal_kind=kind
        c.personal_reads[key]=task;c.personal_read_status='pending'
        background_reads.add(task)
        def finished(done):
            if c.personal_reads.get(key) is done:c.personal_reads.pop(key,None)
            finished_read(done)
        task.add_done_callback(finished)
        trace.event('memory.prefetch',call_id=c.id,turn_id=tid,epoch=c.epoch,prefetch=True,method='native')
        return task

    def start_personal_prefetch(c,tid,text):
        """SYNC: a fresh clean owner preview may start a read, never model exposure."""
        proof=c.safe_owner_preview.get(tid) or {}
        if (not isinstance(text,str) or len(text.split())<3 or fin_sujet(text) or c.identity!='owner'
                or not c.profile or c.profile!=c.owner_profile or proof.get('profile')!=c.profile
                or proof.get('epoch')!=c.epoch or proof.get('candidate')!='owner' or proof.get('clean') is not True
                or type(proof.get('at')) not in (int,float) or not 0<=time.monotonic()-proof['at']<=5):return False
        if cached_personal_context(c,text,for_model=False):return False
        task=queue_personal_read(c,tid,text)
        if task is None:return False
        task.personal_preview_tid=tid
        c.resume_read=task;c.read_subject=text;c.read_started=time.monotonic()
        return True

    def finished_read(task):
        background_reads.discard(task)
        if not task.cancelled():
            task.exception()

    async def retrieve(c, query, subject):
        waited=time.perf_counter()
        c.phase = "rappel_memoire"
        profile = c.profile
        lookup_text=query if not MemoryRouter.terms(subject) else subject
        c.read_subject=lookup_text;c.read_started=time.monotonic()
        historical=historical_request(subject)
        if not historical:
            cached=cached_personal_context(c,lookup_text)
            if cached:return cached[0],0
        c.resume_read=queue_personal_read(c,c.turn_id,lookup_text,kind='history' if historical else 'quick',force=historical)
        if c.resume_read is None:return None,None
        try:
            budget=setting('LUMA_HISTORY_DEADLINE',4.0) if MemoryRouter.explicit(subject) else RECALL_WAIT_SECONDS
            result = await asyncio.wait_for(asyncio.shield(c.resume_read), budget)
        except TimeoutError:
            result = None, None
        else:
            c.resume_read = None
        active(c.id)
        if not profile or c.identity != "owner" or c.profile != profile:
            raise HTTPException(409, "Le correspondant a changé.")
        elapsed(c,c.turn_id,'memory_wait_ms',waited,prefetch=True)
        return result

    async def voice_result(payload):
        if hasattr(memory,'identify_detail'): return await memory.identify_detail(payload)
        return {'accepted':await memory.identify(payload),'score':None}

    def apply_late_label(c,tid):
        take=c.voice_takes.get(tid)
        if not take or not take.get('frozen') or not take.get('eligible'):return
        if take.get('native_profile')!=c.owner_profile or not c.owner_profile:return
        if take.get('raw_digest') and not c.fil.bind_audio(tid,take['raw_digest']):return
        if c.fil.relabel_user(tid,'owner',c.contact,verified=True):
            c.speaker_updates[tid]={'turn_id':tid,'speaker_id':'owner','name':c.contact,
                'verified':True,'source':'native_full_utterance'}
            while len(c.speaker_updates)>40:c.speaker_updates.pop(next(iter(c.speaker_updates)))
            supervision.event('speaker.relabelled',call_id=c.id,turn_id=tid,epoch=c.epoch,
                              speaker_id='owner',method='Basira',reason='late_receipt')
        take['eligible']=False

    def focus_receipt_valid(c,guard):
        focus=c.focus.snapshot()
        return bool(guard and call is c and c.phase!='termine' and guard['profile']==c.owner_profile
            and guard['generation']==c.focus_generation and focus['speaker_id']=='owner'
            and focus['confirmed_for_call'] and c.focus_last_raw=='clean')

    async def qualified_voice(c,payload,profile,tid=None):
        source_epoch=c.epoch
        guard=c.focus_native_guards.get(tid) if tid and tid.startswith('focus_') else None
        begun=time.perf_counter()
        try:result=await voice_result(payload)
        finally:elapsed(c,tid,'native_verification_ms',begun,epoch=source_epoch)
        if result.get('accepted') is True and call is c and c.phase!='termine':
            state=await memory.readiness()
            current_focus=not(tid and tid.startswith('focus_')) or focus_receipt_valid(c,guard)
            if current_focus and state.get('enrolled') and state.get('profile')==profile and (not c.owner_profile or c.owner_profile==profile):
                c.owner_profile=profile
                take=c.voice_takes.get(tid)
                if take and take['digest']==hashlib.sha256(payload).hexdigest():
                    take['native_profile']=profile
                    apply_late_label(c,tid)
                # A late native receipt improves future local checks. It never switches
                # current identity or exposes old memories from an obsolete audio sample.
                anchor(c,payload,guard=guard)
                supervision.event('speaker.native_receipt',call_id=c.id,epoch=c.epoch,
                                  state='match',score=result.get('score'),method='Basira')
        return result

    def native_check(c,payload,profile,turn_id=None):
        key=(profile,turn_id or c.turn_id,hashlib.sha256(payload).hexdigest())
        task=c.native_checks.get(key)
        if task is None:
            if sum(not t.done() for t in c.native_checks.values())>=2:
                raise ErreurMemoire('Une vérification vocale est encore en cours.')
            for old,t in list(c.native_checks.items()):
                if len(c.native_checks)>=8 and t.done():c.native_checks.pop(old)
            task=asyncio.create_task(qualified_voice(c,payload,profile,key[1]))
            c.native_checks[key]=task
            background_reads.add(task);task.add_done_callback(finished_read)
        return task

    async def identify(c,payload):
        pre=c.voice_prefetch.pop(c.turn_id,None)
        digest=hashlib.sha256(payload).hexdigest()
        if pre and pre[2]==c.epoch and pre[3]==digest:
            task,profile,_epoch,_digest=pre
            state=await memory.readiness()
            if state.get('profile')==profile:
                result=await asyncio.shield(task)
            else:
                task.cancel();result={'accepted':False,'score':None}
        else:
            state=await memory.readiness()
            result=await asyncio.shield(native_check(c,payload,state.get('profile')))
        c.voice_score=result.get('score')
        return result.get('accepted') is True

    async def check_sample(c, payload, remote_only):
        async with profile_lock:
            if remote_only and (call is not c or c.voice_check is not asyncio.current_task()):
                return None, False
            state = await memory.readiness()
            if not state["ok"]:
                raise ErreurMemoire(state["detail"])
            previous = state.get("profile")
            if remote_only and (not previous or not state.get("enrolled") or state.get("voice_backend") != "remote"):
                raise ErreurMemoire("Le profil vocal a changé. Rappelez pour le vérifier.")
            if remote_only and (call is not c or c.voice_check is not asyncio.current_task()):
                return None, False
            c.phase = "inscription" if state.get("migration") or not state.get("enrolled") else "identification"
            if state.get("migration"):
                if not c.consent:
                    raise HTTPException(403, "La migration vocale vers Basira nécessite votre accord.")
                accepted = await memory.bind_voice(payload)
                added = accepted
            elif state.get("enrolled"):
                if state.get("voice_backend") == "local":
                    raise ErreurMemoire("La migration du profil dans Basira est nécessaire.")
                try:
                    accepted = await asyncio.wait_for(identify(c,payload),setting('LUMA_VOICE_DEADLINE',2.5))
                except TimeoutError:
                    raise ErreurMemoire('Reconnaissance vocale momentanément trop lente.') from None
                added = False
            else:
                if not c.consent:
                    raise HTTPException(403, "L’enregistrement dans Basira nécessite votre accord.")
                await memory.enroll(payload)
                accepted, added = True, True
            if not accepted:
                return None, False
            state = await memory.readiness()
            profile = state.get("profile")
            if (not profile or not state["enrolled"] or state.get("voice_backend","remote") != "remote"
                    or (remote_only and profile != previous)):
                raise ErreurMemoire("Basira n’a pas confirmé le profil vocal distant.")
            return profile, added

    def anchor(c,payload,guard=None):
        if not continuity.available():return
        epoch=c.epoch;profile=c.owner_profile or c.profile
        async def bind():
            vector=await continuity.embed(payload)
            if call is c and c.phase!='termine' and c.owner_profile==profile and (guard is None or focus_receipt_valid(c,guard)):
                if vector is not None:
                    if c.voice_anchor is None:c.voice_anchor=vector
                    if not c.owner_references:c.owner_references=[c.voice_anchor]
                    if resemblance(vector,c.owner_references)<.995:
                        c.owner_references=[c.owner_references[0],*(c.owner_references[1:]+[vector])[-3:]]
                    for world in c.worlds.guests.values():
                        # A later owner fragment inside a guest's accumulated PCM
                        # does not prove that guest's original canonical is owner.
                        if (resemblance(vector,[world.anchor]) or 0)>=.995:
                            world.owner_reference=True
                        elif world.anchor is not None:
                            world.anchors=[world.anchor,*[ref for ref in world.anchors[1:]
                                if (resemblance(vector,[ref]) or 0)<.995]]
                    c.voice_bank.forget_owner_reference(vector)
                    if overlap is not None:live_candidates(c)
        c.anchor_task=asyncio.create_task(bind())
        background_reads.add(c.anchor_task);c.anchor_task.add_done_callback(finished_read)

    async def verify(c):
        if c.reprise and not c.needs_consent:
            c.phase = "identification"
            if c.voice_check is None:
                # Only the sample from an already transcribed, compatible turn leaves this device.
                c.voice_check = asyncio.create_task(check_sample(c, bytes(c.sample), True))
                background_reads.add(c.voice_check)
                c.voice_check.add_done_callback(finished_read)
            check = c.voice_check
            try:
                profile, added = await asyncio.shield(check)
            except Exception:
                c.voice_check = None
                raise
            c.voice_check = None
        else:
            profile, added = await check_sample(c, bytes(c.sample), False)
        active(c.id)
        if profile and c.identity == "pending":
            journal.bind(profile)
            c.profile = profile
            c.owner_profile=profile
            c.worlds.save(c.current);c.worlds.active='owner'
            c.recognition='basira';c.last_remote_voice=time.monotonic()
            c.identity = "owner"
            c.resume_due = c.reprise
            c.confirmation_due = added
            c.verified_turn = True
            supervision.event('speaker.verified',call_id=c.id,epoch=c.epoch,state='known',method='Basira voice',score=c.voice_score)
            emit('speaker',state='known',identity='owner',score=c.voice_score)
            anchor(c,bytes(c.sample))
        c.sample.clear()
        c.frozen = False
        c.voiced_frames = 0
        return bool(profile), added

    def guest(c, name, declared=False, vector=None, conflict=False):
        if c.identity=='owner' and c.profile:
            c.private_snapshot={'profile':c.profile,'context':c.recall_context,
                'subject':c.recall_subject,'turns':c.turns_since_recall,'at':time.monotonic(),
                'context_at':c.recall_context_at}
        cancel_personal_reads(c)
        c.worlds.save(c.current)
        previous=c.worlds.active
        focus=c.focus.snapshot()
        if focus['association_allowed'] and focus['speaker_id']=='owner' and not declared and not conflict:
            world=None
        else:
            world=c.worlds.guest(vector if vector is not None else c.latest_vector,name,conflict,
                                 owner_refs=c.owner_references or ([c.voice_anchor] if c.voice_anchor else []))
        if world is None:
            # Abstention is a shared-call state, not another learnt biometric person.
            first_introduction=not c.guest_introduced and not c.fil.context()
            if previous is not None:c.epoch+=1
            c.worlds.active=None
            c.identity,c.name,c.profile='guest',None,''
            c.recognition='unassigned';c.verified_turn=False
            c.declared_other=False;c.asked_name=first_introduction;c.current.clear();c.cache.clear()
            c.sample.clear();c.voiced_frames=0;c.frozen=False
            if c.resume_read:c.resume_read.cancel()
            if c.voice_check:c.voice_check.cancel()
            c.voice_check=None;c.resume_read=None;c.recall_context=None
            c.read_subject='';c.recall_subject='';c.resume_due=False;c.turns_since_recall=0
            c.guest_introduced=True
            if first_introduction:
                if c.language=='en':return "Hello, I'm Luma. What should I call you?"
                return f"Ah, je croyais parler à {c.contact} ! C’est Luma. À qui ai-je le plaisir de parler ?"
            return ''
        world.claimed_other=world.claimed_other or declared
        c.declared_other=declared
        c.verified_turn = False
        c.recognition='declared_guest' if declared else 'local_guest' if world.name else 'temporary_speaker'
        if previous==world.key:
            c.name=world.name
            if name:c.asked_name=False
            return ''
        c.epoch+=1
        # Native receipts remain useful as verified reference evidence; a guest
        # switch invalidates their routing slot, never their in-flight receipt.
        c.voice_prefetch.clear()
        if c.resume_read: c.resume_read.cancel()
        if c.voice_check: c.voice_check.cancel()
        emit('speaker',state='different',identity='guest',name=world.name,speaker_id=world.key,scope='temporary_call')
        supervision.event('speaker.changed',call_id=c.id,epoch=c.epoch,state='different',declared_name=name)
        c.voice_check = None
        c.identity, c.name, c.profile = "guest", world.name, ""
        c.asked_name = False
        c.frozen = False
        c.sample.clear()
        c.voiced_frames = 0
        c.current=list(world.history)
        c.cache.clear()
        c.resume_due = False
        c.resume_read = None
        c.read_subject = ""
        c.recall_context = None
        c.turns_since_recall = 0
        c.last_tone = "chaleureux"
        # A weak/short voice observation can open an unassigned temporary world.
        # This must never restart the phone introduction or repeatedly demand a name.
        if world.history or c.guest_introduced or c.fil.context():
            c.guest_introduced=True
            return ''
        c.guest_introduced=True
        if world.name:
            name=world.name
            if c.language=='en':return f"Oh, I thought I had {c.contact} on the phone. Hello {name}! I’m listening."
            return f"Ah, je pensais avoir {c.contact} au téléphone. Bonjour {name} ! Je vous écoute pour la suite."
        c.asked_name=True
        if c.language=='en':return f"Oh, I thought I was speaking to {c.contact}! I’m Luma. Who am I speaking to?"
        return f"Ah, je croyais parler à {c.contact} ! C’est Luma. À qui ai-je le plaisir de parler ?"

    def note(c, turn_id, heard, said):
        c.current.extend([{"role":"user","content":heard,"audience":"guest","turn":turn_id},
                          {"role":"assistant","content":said,"audience":"guest","turn":turn_id}])
        c.current[:] = c.current[-24:]
        c.worlds.save(c.current)

    async def restore_owner(c,remote=False):
        state=await memory.readiness()
        profile=state.get('profile') if state.get('enrolled') else None
        if not profile or (c.owner_profile and profile!=c.owner_profile):return False
        changed=c.identity!='owner'
        if changed:
            c.worlds.save(c.current)
            c.epoch+=1
            if c.resume_read:c.resume_read.cancel()
            c.resume_read=None;c.recall_context=None;c.read_subject='';c.recall_subject=''
            c.cache.clear();c.current.clear()
            cached=c.private_snapshot
            if cached.get('profile')==profile and time.monotonic()-cached.get('context_at',cached.get('at',0))<60:
                c.recall_context=cached.get('context');c.recall_subject=cached.get('subject','')
                c.turns_since_recall=cached.get('turns',0)
                c.recall_context_at=cached.get('context_at',cached.get('at',0))
                trace.event('memory.cache',call_id=c.id,epoch=c.epoch,cache_hit=True,method='local')
        c.worlds.active='owner';c.owner_profile=c.profile=profile
        c.identity='owner';c.name=None;c.declared_other=False;c.verified_turn=True
        c.owner_left=False
        journal.bind(profile)
        c.recognition='basira' if remote else 'local_owner'
        if c.focus.snapshot()['speaker_id']!='owner':c.focus_generation+=1
        c.focus.confirm('owner',c.contact,verified=True,exact=True)
        if remote:c.last_remote_voice=time.monotonic()
        if changed and c.recall_context is not None:
            remember_personal_context(c,c.recall_context,c.recall_subject,at=c.recall_context_at)
        c.resume_due=c.resume_due or changed
        emit('speaker',state='known',identity='owner',name=c.contact,method=c.recognition,score=c.voice_score)
        return True

    async def observe_voice(c,clip,tid=None):
        if not continuity.available() or len(clip)<22400:return None
        begun=time.perf_counter()
        try:return await continuity.embed(clip)
        finally:elapsed(c,tid,'speaker_embedding_ms',begun)

    async def local_verdict(c,clip,vector):
        if c.voice_anchor is None:return {'decision':'uncertain','score':None}
        if vector is not None:
            scores=comparer(vector,c.owner_references or [c.voice_anchor],c.worlds.guests.values())
            score=resemblance(vector,c.owner_references or [c.voice_anchor])
            return {'decision':'match' if scores['candidate']=='owner' else 'different' if score<=.38 else 'uncertain','score':score}
        # A scalar owner-only retry loses competing guests and can open the wrong
        # private scope. The one in-flight embedding may seed its exact guest later.
        return {'decision':'uncertain','score':None}

    def learn_clean_owner(c,tid,vector,voiced_ms,*,clean=False):
        session=c.live_sessions.get(tid) or {}
        if (not clean or not c.verified_turn or c.identity!='owner' or c.profile!=c.owner_profile
                or session.get('had_overlap') or session.get('had_voice_change') or session.get('handoff_announced')):return
        refs=learn_owner_reference(vector,c.voice_anchor,c.owner_references,c.worlds.guests.values(),
                                  voiced_ms=voiced_ms,verified=True)
        if refs!=c.owner_references:
            c.owner_references=refs
            supervision.event('speaker.reference',call_id=c.id,turn_id=tid,epoch=c.epoch,
                speaker_id='owner',method='local',reason='final_audio',reference_count=len(refs),voiced_ms=voiced_ms)

    def track_voice(c,vector,tid,provisional):
        snapshot=comparer(vector,c.owner_references or ([c.voice_anchor] if c.voice_anchor else []),c.worlds.guests.values())
        snapshot['best_score']=max((r['score'] for r in snapshot['candidates']),default=None)
        snapshot['owner_score']=next((r['score'] for r in snapshot['candidates'] if r['speaker_id']=='owner'),None)
        snapshot['reference_count']=len(c.owner_references)+sum(len(w.anchors or ([w.anchor] if w.anchor else [])) for w in c.worlds.guests.values())
        snapshot['guest_count']=len(c.worlds.guests)
        snapshot.update(turn_id=tid,provisional=provisional,at_ms=round(time.time()*1000))
        c.voice_tracking=snapshot
        supervision.event('speaker.preview' if provisional else 'speaker.scores',call_id=c.id,turn_id=tid,
                          epoch=c.epoch,**{k:v for k,v in snapshot.items() if k not in ('turn_id','at_ms')})
        return snapshot

    def exact_voice_margin(scored):
        eligible=[row for row in scored['candidates'] if not row.get('identity_conflict') and not row.get('owner_reference')]
        return eligible[0]['score']-eligible[1]['score'] if len(eligible)>1 else None

    def retain_guest_reference(c,task,tid,world,digest,voiced_ms):
        async def bind():
            vector=await asyncio.shield(task)
            take=c.voice_takes.get(tid)
            if (call is not c or c.phase=='termine' or not take or take['digest']!=digest
                    or not take.get('frozen')):return
            target=world
            if target is None:
                if not take.get('eligible') or not take.get('unassigned_guest'):return
                scores=comparer(vector,c.owner_references or ([c.voice_anchor] if c.voice_anchor else []),c.worlds.guests.values())
                target=c.worlds.guests.get(scores['candidate'])
                if not target or not target.name or target.conflict_owner or target.owner_reference:return
                if c.fil.relabel_guest_user(tid,target.key,target.name):
                    c.speaker_updates[tid]={'turn_id':tid,'speaker_id':target.key,'name':target.name,
                        'verified':False,'source':'local_full_utterance','recognition':'local_guest'}
                    while len(c.speaker_updates)>40:c.speaker_updates.pop(next(iter(c.speaker_updates)))
                    take['eligible']=False
                    supervision.event('speaker.relabel',call_id=c.id,turn_id=tid,epoch=c.epoch,
                                      speaker_id=target.key,method='local',reason='late_receipt')
            elif take.get('guest_world')!=target.key or c.worlds.guests.get(target.key) is not target:return
            if c.worlds.bind_reference(target.key,vector,
                    owner_refs=c.owner_references or ([c.voice_anchor] if c.voice_anchor else [])):
                supervision.event('speaker.reference',call_id=c.id,turn_id=tid,epoch=c.epoch,
                                  speaker_id=target.key,method='local',reason='final_audio',
                                  reference_count=len(target.anchors),guest_count=len(c.worlds.guests),voiced_ms=voiced_ms)
        follow=asyncio.create_task(bind())
        background_reads.add(follow);follow.add_done_callback(finished_read)

    def live_valid(c,tid,token):
        session=c.live_sessions.get(tid)
        return (call is c and c.phase!='termine' and session and
                session['token']==token and not session.get('cancelled'))

    def new_live_session(c,tid):
        # Reserve a logical original-sample timeline slot for each utterance.
        # Its offsets are shared by WS windows and that exact HTTP final take;
        # these are audio coordinates, never a wall-clock duration claim.
        c.owner_capture_proof.clear()
        c.verified_turn=False
        c.focus.observe()
        c.audio_revision+=1
        session={'token':secrets.token_hex(12),'samples':0,'cancelled':False,'base_ms':c.live_clock_ms,'had_overlap':False,
                 'audio_revision':c.audio_revision}
        c.live_clock_ms+=30000;c.live_sessions[tid]=session
        while len(c.live_sessions)>8:c.live_sessions.pop(next(iter(c.live_sessions)))
        return session

    def live_candidates(c):
        candidates=[]
        refs=c.owner_references or ([c.voice_anchor] if c.voice_anchor else [])
        if refs:candidates.append({'speaker_id':'owner','references':refs,'kind':'owner'})
        # Similarity cannot establish an owner alias. A known guest must remain
        # a competitor even when its timbre resembles the owner. Only the exact
        # native-verified audio path may set world.owner_reference.
        candidates.extend({'speaker_id':world.key,'references':world.anchors or [world.anchor],
                           'kind':'guest','name':world.name} for world in c.worlds.guests.values()
                          if world.anchor is not None and not world.conflict_owner and not world.owner_reference)
        c.voice_bank.set_candidates(candidates)

    def retain_live_guests(c,updates):
        # READY is coherent call-local evidence, never authority for a person.
        # Do not call guest(): it also changes the currently speaking identity.
        for update in updates:
            sid=update.get('speaker_id');candidate=update.get('candidate_id')
            if not update.get('ready') or not sid or candidate=='owner':continue
            if candidate and candidate!=sid and candidate in c.worlds.guests:continue
            refs=tuple(ref for ref in c.voice_bank.references(sid) if MondesAppel._vector(ref) is not None)
            if not refs:continue
            world=c.worlds.guests.get(sid)
            if world is None:
                if len(c.worlds.guests)>=8:continue
                c.worlds.guests[sid]=Monde(sid,name=update.get('name'),anchor=refs[0],anchors=list(refs[:4]))
            else:
                world.anchors=list(refs[:4])
                if update.get('name'):world.name=update['name']

    async def accumulate_live(c,tid,tracks,start_ms,end_ms,quality,vectors=None,token=None,promote=True):
        intervals=[speech_intervals(track,start_ms) for track in tracks]
        voiced=[sum(last-first for first,last in ranges) for ranges in intervals]
        if vectors is None:
            async def vector(track,duration):
                if duration<700 or not continuity.available():return None
                try:
                    async with asyncio.timeout(4):return await continuity.embed(useful_speech(track)[0])
                except Exception:return None
            vectors=await asyncio.gather(*(vector(track,duration) for track,duration in zip(tracks,voiced)))
        focus=c.focus.snapshot()
        if quality=='clean' and len(tracks)==1 and focus['association_allowed']:
            scored=comparer(vectors[0],c.owner_references,c.worlds.guests.values())
            world=c.worlds.guests.get(focus['speaker_id'])
            refs=c.owner_references if focus['speaker_id']=='owner' else world.anchors or [world.anchor] if world else []
            value=resemblance(vectors[0],refs)
            best=next((r['score'] for r in scored['candidates'] if r['speaker_id']==scored['candidate']),None)
            different=(voiced[0]>=2000 and value is not None and value<=.20 or
                voiced[0]>=700 and scored['candidate'] not in (None,focus['speaker_id']) and best is not None
                and value is not None and best>=.80 and best-value>=.10)
            if not different and (focus['speaker_id']=='owner' or scored['candidate']!=focus['speaker_id']):
                # Do not train a second temporary person from the established
                # caller's inconclusive English/short fragments.
                return vectors,[{'speaker_id':None,'candidate_id':focus['speaker_id'],
                    'status':'candidate','ready':False,'name':focus['label']}]
        active(c.id)
        if token is not None and not live_valid(c,tid,token):return vectors,[]
        live_candidates(c)
        items=[{'vector':vector,'pcm':bytes(track),'voiced_ms':duration,'quality':quality,
                'source_digest':hashlib.sha256(track).hexdigest(),'useful_intervals':ranges}
               for track,vector,duration,ranges in zip(tracks,vectors,voiced,intervals)]
        if len(items)==2:updates=c.voice_bank.observe_pair(items,turn_id=tid,start_ms=start_ms,end_ms=end_ms)
        else:updates=c.voice_bank.observe_single(items[0],turn_id=tid,start_ms=start_ms,end_ms=end_ms)
        if promote:retain_live_guests(c,updates)
        for update in updates:
            world=c.worlds.guests.get(update.get('candidate_id') or update.get('speaker_id'))
            if world and world.name:update['name']=world.name
        return vectors,updates

    async def inspect_audio(c,tid,payload):
        plan=c.monitor.plan(c.id,c.worlds.active)
        light=plan['mode']=='single'
        result=await overlap.analyser(payload,separate=not light)
        if not isinstance(result,dict):return {'status':'unavailable'}
        status=result.get('status')
        if status!='clean':observe_focus(c,raw=status)
        c.monitor.observe_raw(c.id,status,c.worlds.active)
        if status=='overlap':
            session=c.live_sessions.get(tid)
            if session:session['had_overlap']=True
            invalidate_personal_preview(c,tid)
            if light:
                result=await overlap.analyser(payload,separate=True)
                if not isinstance(result,dict) or result.get('status')!='overlap':
                    return {'status':'uncertain','reason':'overlap_not_reproduced'}
        elif status!='clean':invalidate_personal_preview(c,tid)
        return result

    def monitor_heard(c,tid,text,*,clean=False,voiced_ms=0,native=False):
        observe_focus(c,raw='clean' if clean else 'uncertain',text=text,vector=c.latest_vector,
                      voiced_ms=voiced_ms,confirm=True)
        candidate='owner' if c.verified_turn and c.identity=='owner' else c.worlds.active
        world=c.worlds.guests.get(candidate)
        confident=bool(c.verified_turn or c.latest_vector is not None and world and world.anchor is not None)
        before=c.monitor.plan(c.id,c.worlds.active)
        c.monitor.observe(c.id,c.worlds.active,overlap_status='clean' if clean else 'uncertain',
            candidate_sid=candidate,voice_decision='same' if candidate==before['active_sid'] else 'different',
            confident=confident,heard=text,voiced_ms=voiced_ms,observation_id=tid,
            native_verified=native)
        session=c.live_sessions.get(tid) or {}
        if (not clean or handoff_cue(text) or session.get('had_voice_change') or session.get('had_overlap')
                or session.get('handoff_announced')):
            c.shared_focus.clear()
            if handoff_cue(text):invalidate_personal_preview(c)
        elif candidate and confident and voiced_ms>=700:
            strong=c.verified_turn or comparer(c.latest_vector,c.owner_references,c.worlds.guests.values())['candidate']==candidate
            if strong:
                c.shared_focus={'speaker_id':candidate,'label':c.contact if candidate=='owner' else world.name or 'Invité',
                    'at':time.monotonic(),'owner_profile':c.owner_profile if candidate=='owner' else ''}

    def schedule_live(c,tid,token,payload,start_ms,ws):
        if c.live_scan and not c.live_scan.done():return False
        async def scan():
            try:
                async with asyncio.timeout(9):analysis=await inspect_audio(c,tid,payload)
                if not live_valid(c,tid,token) or not isinstance(analysis,dict):return
                state=analysis.get('status');tracks=analysis.get('tracks');quality=None
                if (state=='overlap' and isinstance(tracks,(list,tuple)) and len(tracks)==2 and
                        all(isinstance(t,(bytes,bytearray)) and len(t)==len(payload) and any(t) for t in tracks)):
                    tracks=[bytes(track) for track in tracks];quality='separated'
                elif state=='clean':tracks=[payload];quality='clean'
                else:tracks=[]
                vectors=[];updates=[]
                if state=='clean' and tracks:
                    before=c.monitor.plan(c.id,c.worlds.active)
                    prior_session=c.live_sessions.get(tid) or {}
                    watch=payload[-32000:] if before['mode']=='single' or prior_session.get('had_voice_change') else payload
                    clip,frames=useful_speech(watch)
                    vector=await observe_voice(c,clip,tid) if frames>=35 else None
                    if not live_valid(c,tid,token):return
                    scored=track_voice(c,vector,tid,True);candidate=scored['candidate']
                    active_refs=(c.owner_references or ([c.voice_anchor] if c.voice_anchor else [])) if before['active_sid']=='owner' else []
                    active_world=c.worlds.guests.get(before['active_sid'])
                    if active_world:active_refs=active_world.anchors or [active_world.anchor]
                    active_score=resemblance(vector,active_refs)
                    suspect=bool(before['active_sid'] and (candidate and candidate!=before['active_sid']
                                 or active_score is not None and active_score<=.38))
                    best=next((r['score'] for r in scored['candidates'] if r['speaker_id']==candidate),None)
                    definite_tail=bool(frames>=35 and candidate and candidate!=before['active_sid']
                        and best is not None and best>=.80 and active_score is not None and best-active_score>=.10)
                    changed=False
                    # A phonetic fragment may lack enough useful speech. Retry
                    # only this same clean take, never prepend an earlier voice
                    # or let its prefix override a definite new-voice tail.
                    ranked=scored['candidates']
                    margin=exact_voice_margin(scored)
                    unresolved=(not ranked or ranked[0]['speaker_id']==before['active_sid']
                                and (margin is None or margin>=.06))
                    if (not definite_tail and not candidate and (unresolved or suspect) and not prior_session.get('had_overlap')
                            and not prior_session.get('had_voice_change') and not prior_session.get('handoff_announced')
                            and len(watch)<len(payload)):
                        fuller,full_frames=useful_speech(payload)
                        if full_frames>frames and full_frames>=35:
                            full_vector=await observe_voice(c,fuller,tid)
                            if not live_valid(c,tid,token):return
                            full_score=track_voice(c,full_vector,tid,True)
                            if full_vector is not None:
                                vector=full_vector;scored=full_score;candidate=scored['candidate']
                                watch=payload;frames=full_frames
                                full_active=resemblance(full_vector,active_refs)
                                active_score=full_active
                    best=next((r['score'] for r in scored['candidates'] if r['speaker_id']==candidate),None)
                    # A short phonetic tail is a suspicion, not an irreversible
                    # speaker change. Require a fuller clean window and margin.
                    changed=bool(before['active_sid'] and (
                        frames>=35 and candidate and candidate!=before['active_sid'] and best is not None
                        and best>=.80 and active_score is not None and best-active_score>=.10
                        or frames>=100 and active_score is not None and active_score<=.20))
                    if suspect:
                        prior_session['voice_change_suspected']=True
                        invalidate_personal_preview(c,tid)
                    if changed:
                        session=c.live_sessions.get(tid)
                        if session:session['had_voice_change']=True
                        observe_focus(c,vector=vector,voiced_ms=frames*20)
                    margin=exact_voice_margin(scored)
                    c.monitor.observe(c.id,c.worlds.active,overlap_status='clean',candidate_sid=candidate,
                        voice_decision='different' if changed else 'ambiguous' if margin is not None and margin<.06
                            else 'same' if candidate==before['active_sid'] else 'different' if candidate else 'unknown',
                        confident=bool(candidate),voiced_ms=frames*20,
                        observation_id=tid+':'+hashlib.sha256(payload).hexdigest()[:20])
                    session=c.live_sessions.get(tid) or {}
                    if (candidate=='owner' and c.identity=='owner' and c.profile==c.owner_profile
                            and not session.get('had_overlap') and not session.get('handoff_announced') and not session.get('had_voice_change')):
                        c.safe_owner_preview[tid]={'profile':c.profile,'epoch':c.epoch,'at':time.monotonic(),'candidate':'owner','clean':True}
                        while len(c.safe_owner_preview)>8:c.safe_owner_preview.pop(next(iter(c.safe_owner_preview)))
                        start_personal_prefetch(c,tid,c.live_partial.get(tid,''))
                    else:invalidate_personal_preview(c,tid)
                    vectors=[vector]
                    hold=c.monitor.snapshot().get('continuity_hold',False)
                    if before['mode']=='single' and (candidate==c.worlds.active or hold) or c.focus.snapshot()['association_allowed'] and not changed:
                        updates=[{'speaker_id':None,'candidate_id':'owner','status':'candidate','ready':False}] if candidate=='owner' else []
                    else:
                        watch_start=start_ms+(len(payload)-len(watch))//32
                        vectors,updates=await accumulate_live(c,tid,[watch],watch_start,start_ms+len(payload)//32,quality,vectors=vectors,token=token,
                            promote=not(c.identity=='pending' and not c.owner_profile))
                    if watch is not payload:vectors=None
                elif tracks:
                    vectors,updates=await accumulate_live(c,tid,tracks,start_ms,start_ms+len(payload)//32,quality,token=token)
                if tracks:
                    if not live_valid(c,tid,token):return
                key=(tid,hashlib.sha256(payload).hexdigest())
                c.live_cache[key]={'analysis':analysis,'vectors':vectors,'updates':updates,'start_ms':start_ms}
                while len(c.live_cache)>2:c.live_cache.pop(next(iter(c.live_cache)))
                progress=[{key:update.get(key) for key in ('speaker_id','candidate_id','status','ready','name','unique_ms','observations')}
                          for update in updates]
                for update in progress:
                    update['provisional']=True;update['reference_ms']=update.get('unique_ms',0)
                c.live_progress=progress
                supervision.event('speaker.progress',call_id=c.id,turn_id=tid,epoch=c.epoch,
                                  status=state,count=len(progress),ready_count=sum(bool(x.get('ready')) for x in progress))
                try:await ws.send_json({'type':'speaker_progress','call_id':c.id,'turn_id':tid,'items':progress})
                except (RuntimeError,WebSocketDisconnect):pass
            except (Exception,asyncio.CancelledError):return
        c.live_scan=asyncio.create_task(scan(),name='speaker_'+tid)
        background_reads.add(c.live_scan);c.live_scan.add_done_callback(finished_read)
        return True

    def overlap_neutral(c,preserve_focus=False):
        # Preserve trusted clean references, but never carry their authority or
        # personal context into a mixed/separated utterance.
        if c.identity=='owner' and c.profile==c.owner_profile:
            c.private_snapshot={'profile':c.profile,'context':c.recall_context,
                'subject':c.recall_subject,'turns':c.turns_since_recall,'at':time.monotonic(),
                'context_at':c.recall_context_at}
        cancel_personal_reads(c)
        c.worlds.save(c.current);c.worlds.active=None
        c.identity='guest';c.name=None;c.profile='';c.verified_turn=False
        c.recognition='overlap';c.epoch+=1;c.guest_introduced=True
        if c.resume_read:c.resume_read.cancel()
        if c.voice_check:c.voice_check.cancel()
        c.resume_read=None;c.voice_check=None;c.resume_due=False
        c.recall_context=None;c.recall_context_at=0;c.cache.clear()
        c.read_subject='';c.recall_subject='';c.turns_since_recall=0
        c.current.clear();c.sample.clear();c.voiced_frames=0;c.frozen=False
        c.voice_prefetch.clear();c.latest_vector=None
        if not preserve_focus:c.shared_focus.clear()

    async def overlap_dialogue(c,req,data):
        """Inspect raw, time-preserving PCM before final ASR, embedding or native API."""
        started=time.perf_counter();source_epoch=c.epoch
        cached=c.live_cache.get((req.turn_id,hashlib.sha256(data).hexdigest()))
        session=c.live_sessions.get(req.turn_id)
        if (not session or session.get('cancelled') or session.get('samples')!=len(data)//2 or
                cached is not None and cached.get('start_ms')!=session['base_ms']):cached=None
        if session is None:session=new_live_session(c,req.turn_id)
        if len(data)>MAX_SAMPLE:
            analysis={'status':'uncertain','reason':'too_long'}
        elif cached is not None:
            analysis=cached['analysis']
        elif not overlap_status()['available']:
            analysis={'status':'unavailable','reason':'not_available'}
        else:
            try:
                async with asyncio.timeout(9):analysis=await inspect_audio(c,req.turn_id,data)
                if not isinstance(analysis,dict):analysis={'status':'unavailable'}
            except Exception:
                analysis={'status':'unavailable','reason':'backend_error'}
        active(c.id)
        state=analysis.get('status')
        if not isinstance(state,str) or state not in {'clean','overlap','uncertain','unavailable'}:state='unavailable'
        diagnostic={'status':state,'beta':True,'track_count':0,'max_speakers':2,
                    'processing':'after_utterance','duration_ms':round(len(data)/32)}
        for key in ('overlap_ms','speech_ms','compute_ms'):
            value=analysis.get(key)
            if type(value) in (float,int) and np.isfinite(value) and value>=0:
                diagnostic[key]=round(float(value),1)
        elapsed(c,req.turn_id,'overlap_analysis_ms',started,epoch=source_epoch)
        c.overlap_state=diagnostic
        supervision.event('overlap.analysis',call_id=c.id,turn_id=req.turn_id,epoch=c.epoch,
                          status=state,count=2 if state=='overlap' else 0)
        if state=='clean' and (session.get('had_overlap') or session.get('had_voice_change')):
            state='uncertain';diagnostic.update(status=state,reason='earlier_overlap' if session.get('had_overlap') else 'voice_changed_during_take')
        if state=='clean':return None
        observe_focus(c,raw=state)
        digest=hashlib.sha256(data).hexdigest()
        if not c.fil.bind_audio(req.turn_id,digest):
            raise HTTPException(409,'Cet identifiant de parole est déjà utilisé.')
        initial_pending=c.identity=='pending' and not c.owner_profile
        overlap_neutral(c)
        c.voice_tracking={'state':'overlap' if state=='overlap' else 'uncertain',
            'candidate':None,'candidates':[],'provisional':True,'calibrated_probability':False,
            'turn_id':req.turn_id,'at_ms':round(time.time()*1000),'assigned_speaker':None}
        c.voice_takes[req.turn_id]={'digest':digest,'frozen':True,'eligible':False,
                                  'unassigned_guest':False,'overlap':True}
        while len(c.voice_takes)>40:c.voice_takes.pop(next(iter(c.voice_takes)))
        rows=[];heard='';say='';ton='pose'
        short_neutral=(state=='uncertain' and (len(data)<32000 or (len(data)<=MAX_SAMPLE and analysis.get('overlap_ms')==0 and analysis.get('speech_ms',0)>=700 and not session.get('had_overlap'))))
        if short_neutral:
            # A brief pickup/answer cannot establish a speaker, but is still
            # useful dialogue. Keep its words exclusively in the live thread.
            c.recognition='uncertain';restore_pending=initial_pending
            try:
                begun=time.perf_counter()
                try:
                    async with asyncio.timeout(4):heard=await transcribe(c,data)
                    heard=heard.strip() if isinstance(heard,str) else ''
                except Exception:heard=''
                active(c.id)
                elapsed(c,req.turn_id,'overlap_transcription_ms',begun)
                if heard:
                    restore_pending=initial_pending and identite_declaree(heard,c.contact)['decision']!='autre'
                    c.fil.user(req.turn_id,'unknown','Voix non attribuée',heard,
                               verified=False,source='live_call')
                    emit('transcript',text=heard,final=True)
                    shared=CALL_CONTEXT.set(tuple(c.fil.context(exclude_turn=req.turn_id)))
                    speaker=SPEAKER.set({'speaker_id':'unknown','verified_name':None,'declared_name':None,
                        'recognition':'uncertain','attribution_tour':'unassigned','memory_scope':'call/shared',
                        'presentation_deja_faite':True,'nom_deja_demande':False,
                        'verification_vocale':c.voice_tracking,'suivi_conversation':c.monitor.snapshot(),'contexte_partage_appel':list(c.worlds.topics)})
                    c.phase='reponse';begun=time.perf_counter();emit('generation.start')
                    try:
                        response=await express(c,req.turn_id,[],heard,[],False,name=None,guest=True,ton_precedent=c.last_tone)
                        say,ton=response.texte,response.ton
                    finally:
                        CALL_CONTEXT.reset(shared);SPEAKER.reset(speaker)
                        elapsed(c,req.turn_id,'llm_total_ms',begun)
                    active(c.id)
                else:say=repeat_line(c)
            finally:
                # Do not let an uncertain first Allô consume consent or prevent
                # a subsequent clean take from enrolling a new profile.
                if (restore_pending and call is c and c.phase!='termine' and
                        c.identity=='guest' and not c.owner_profile and c.worlds.active is None):
                    c.identity='pending'
        tracks=analysis.get('tracks')
        valid=(state=='overlap' and isinstance(tracks,(list,tuple)) and len(tracks)==2 and
               all(isinstance(t,(bytes,bytearray)) and len(t)==len(data) and
                   3200<=len(t)<=MAX_SAMPLE and len(t)%2==0 and any(t) for t in tracks))
        if valid:
            begun=time.perf_counter()
            try:
                async with asyncio.timeout(10):texts=await asyncio.gather(*(transcribe(c,bytes(t)) for t in tracks))
                valid=all(isinstance(t,str) and t.strip() for t in texts)
            except Exception:valid=False
            active(c.id)
            elapsed(c,req.turn_id,'overlap_transcription_ms',begun)
        if valid:
            begun=time.perf_counter()
            vectors=[None,None]
            if cached is not None and len(cached.get('vectors',()))==2:
                vectors=cached['vectors']
            elif continuity.available():
                try:
                    async with asyncio.timeout(4):
                        async def embedding(track):
                            useful,frames=useful_speech(track)
                            return await continuity.embed(useful) if frames>=35 else None
                        vectors=await asyncio.gather(*(embedding(bytes(t)) for t in tracks))
                except Exception:vectors=[None,None]
            active(c.id)
            elapsed(c,req.turn_id,'overlap_matching_ms',begun)
            vectors,updates=await accumulate_live(c,req.turn_id,tracks,session['base_ms'],session['base_ms']+len(data)//32,'separated',vectors=vectors)
            scored=[comparer(vector,c.owner_references or ([c.voice_anchor] if c.voice_anchor else []),c.worlds.guests.values()) for vector in vectors]
            candidates=[update.get('candidate_id') or score['candidate'] for update,score in zip(updates,scored)]
            for index,(text,scores,update) in enumerate(zip(texts,scored,updates),1):
                candidate=candidates[index-1]
                if candidate is not None and candidates.count(candidate)>1:candidate=None
                world=c.worlds.guests.get(candidate)
                label=update.get('name') or (c.contact if candidate=='owner' else world.name if world and world.name else 'Voix séparée '+str(index))
                child='separated_'+hashlib.sha256((req.turn_id+':'+digest+':'+str(index)).encode()).hexdigest()[:30]
                speaker=update.get('speaker_id') or 'separated_track_'+str(index)+'_'+digest[:8]
                claim=identite_declaree(text,c.contact)
                if (update.get('speaker_id') and claim.get('prenom') and
                        c.voice_bank.link_declared_name(speaker,claim['prenom'],req.turn_id,hashlib.sha256(tracks[index-1]).hexdigest())):
                    label=claim['prenom'];update['name']=label
                    name_live_speaker(c,speaker,label)
                remember_language(c,text)
                c.worlds.share(text)
                row={'turn_id':child,'speaker_id':speaker,'name':label,'text':text.strip()[:4000],
                     'recognition':'separated_audio','verified':False,'candidate_id':candidate,
                     'parent_turn_id':req.turn_id,'start_ms':0,'end_ms':round(len(data)/32)}
                rows.append(row)
                c.fil.user(child,speaker,label,row['text'],verified=False,source='separated_audio')
            retain_live_guests(c,updates)
            diagnostic['track_count']=2
            heard='\n'.join(row['name']+' (attribution provisoire) : '+row['text'] for row in rows)
            emit('separated_transcripts',items=rows,overlap=diagnostic)
            shared=CALL_CONTEXT.set(tuple(c.fil.context()))
            speaker=SPEAKER.set({'speaker_id':'overlap','verified_name':None,'declared_name':None,
                'recognition':'overlap','attribution_tour':'separated_audio','memory_scope':'call/shared',
                'presentation_deja_faite':True,'interventions_simultanees':rows,
                'verification_vocale':c.voice_tracking,'suivi_conversation':c.monitor.snapshot(),'contexte_partage_appel':list(c.worlds.topics)})
            c.phase='reponse';begun=time.perf_counter();emit('generation.start')
            try:
                response=await express(c,req.turn_id,[],heard,[],False,name=None,guest=True,ton_precedent=c.last_tone)
                say,ton=response.texte,response.ton
            finally:
                CALL_CONTEXT.reset(shared);SPEAKER.reset(speaker)
                elapsed(c,req.turn_id,'llm_total_ms',begun)
            active(c.id)
        elif not short_neutral:
            say=repeat_line(c)
            if state=='overlap':
                diagnostic['status']='uncertain';diagnostic['reason']='separation_unusable'
            elif len(data)>MAX_SAMPLE:
                diagnostic['reason']='too_long'
        c.last_tone=ton
        emit('speaker',identity=c.identity,name=None,speaker_id=None,state='uncertain',recognition=c.recognition)
        return {'heard':heard,'say':say,'ton':ton,'identity':c.identity,'enrolled_now':False,'recall_ms':None,
                'segment_id':None if req.turn_id in c.streamed_turns else c.fil.propose(req.turn_id,say),
                'call_context':c.fil.snapshot(),'voice_tracking':c.voice_tracking,
                'speaker_state':'uncertain','memory_write':'temporary','speaker_id':None,'speaker_name':None,
                'recognition':c.recognition,'speaker_scope':'call/shared','overlap':dict(diagnostic),
                'separated_transcripts':rows}

    async def dialogue(c, req):
        c.owner_capture_proof.clear()
        data = pcm(req.audio, 3200)
        if overlap is not None:
            gated=await overlap_dialogue(c,req,data)
            if gated is not None:return gated
        stamp=time.perf_counter()
        clip,voiced=useful_speech(data)
        digest=hashlib.sha256(clip).hexdigest()
        if not c.fil.bind_audio(req.turn_id,digest):
            raise HTTPException(409,"Cet identifiant de parole est déjà utilisé. Reprenez avec une nouvelle phrase.")
        c.verified_turn=False
        c.voice_takes.setdefault(req.turn_id,{'digest':digest,'frozen':False,'eligible':False})
        while len(c.voice_takes)>40:c.voice_takes.pop(next(iter(c.voice_takes)))
        # Streaming previews use sliding excerpts (at most two seconds). They are
        # provisional: route the final turn from its complete useful speech,
        # in parallel with final transcription, instead of an earlier phonetic fragment.
        c.observations.pop(req.turn_id,None)
        observation=asyncio.create_task(observe_voice(c,clip,req.turn_id))
        background_reads.add(observation);observation.add_done_callback(finished_read)
        streamed=c.transcripts.pop(req.turn_id,None)
        if isinstance(streamed,asyncio.Future):
            try: heard=(await asyncio.wait_for(asyncio.shield(streamed),.8)).strip()
            except (TimeoutError,RuntimeError): heard=(await transcribe(c,data)).strip()
        else: heard=(await transcribe(c,data)).strip()
        if not heard: heard=(await transcribe(c,data)).strip()
        remember_language(c,heard)
        emit('transcript',text=heard,final=True)
        elapsed(c,req.turn_id,'stt_final_ms',stamp)
        active(c.id)
        brief_pickup = not heard and c.identity=="pending" and not c.current and 4 <= voiced < 55
        if not heard and not brief_pickup:
            raise HTTPException(422, "Je n’ai pas entendu. Vous pouvez reprendre ?")
        claim = identite_declaree(heard, c.contact, reponse_prenom=c.identity=="guest" and c.asked_name
                                 and (c.naming.heard(c.name_target) if c.name_target else True))
        waited=time.perf_counter()
        try:c.latest_vector=await asyncio.wait_for(asyncio.shield(observation),.75)
        except TimeoutError:c.latest_vector=None
        elapsed(c,req.turn_id,'speaker_embedding_wait_ms',waited)
        tools_task=asyncio.create_task(research.run(heard) if not MemoryRouter.explicit(heard) and not fin_sujet(heard) else asyncio.sleep(0,result=[]))
        async def generate(history, text, memories, reprise, **opts):
            waited=time.perf_counter()
            try:
                sources=await asyncio.wait_for(asyncio.shield(tools_task),3.5)
            except TimeoutError:
                tools_task.cancel();sources=[{'kind':'tool_error','text':'Recherche expirée, aucune information vérifiée.'}]
            elapsed(c,req.turn_id,'tools_wait_ms',waited)
            token=EXTERNAL.set(tuple(sources))
            built_at=time.perf_counter()
            call_context=CALL_CONTEXT.set(tuple(c.fil.context(exclude_turn=req.turn_id)))
            speaker=SPEAKER.set({'speaker_id':c.worlds.active or 'uncertain',
                'verified_name':c.contact if c.identity=='owner' and c.verified_turn else None,
                'declared_name':c.name if c.identity=='guest' else None,'recognition':c.recognition,
                'attribution_tour':'owner_verified' if c.verified_turn else 'guest_voice_match' if c.recognition=='local_guest' and c.name else 'name_declared' if c.name else 'unassigned',
                'presentation_deja_faite':c.guest_introduced if c.identity=='guest' else False,
                'nom_deja_demande':c.asked_name if c.identity=='guest' else False,
                'verification_vocale':{**c.voice_tracking,
                    'native_pending':any(not t.done() for t in c.native_checks.values())},
                'memory_scope':'person/private' if c.identity=='owner' and c.verified_turn else 'call/speaker/temporary',
                'suivi_conversation':c.monitor.snapshot(),'contexte_partage_appel':list(c.worlds.topics)})
            elapsed(c,req.turn_id,'context_build_ms',built_at,context_events_count=len(CALL_CONTEXT.get()))
            begun=time.perf_counter();emit('generation.start')
            try:return await express(c,req.turn_id,history,text,memories,reprise,**opts)
            finally:
                elapsed(c,req.turn_id,'llm_total_ms',begun)
                EXTERNAL.reset(token);SPEAKER.reset(speaker);CALL_CONTEXT.reset(call_context)
        tools_task.add_done_callback(lambda t: None if t.cancelled() else t.exception())
        owner_task=asyncio.current_task()
        owner_task.add_done_callback(lambda t: tools_task.cancel() if not tools_task.done() else None)
        ms, added, say = None, False, ""
        avis, preuves = None, ()
        ton = "chaleureux"
        native_checked_this_turn=False
        declared_other=claim['decision']=='autre' or (c.asked_owner and bool(re.fullmatch(r'non[\s.!?,]*',heard,re.I)))
        routing_at=time.perf_counter()
        verdict=await local_verdict(c,clip,c.latest_vector) if voiced>=35 else {'decision':'uncertain','score':None}
        scores=track_voice(c,c.latest_vector,req.turn_id,False)
        observe_focus(c,text=heard,vector=c.latest_vector,voiced_ms=voiced*20)
        supervision.event('speaker.sample',call_id=c.id,turn_id=req.turn_id,epoch=c.epoch,
            sample_ms=len(data)//32,voiced_ms=voiced*20,state='ready' if c.latest_vector is not None else 'unavailable',
            reason='none' if c.latest_vector is not None else 'insufficient_audio' if voiced<35 else 'unavailable',language=c.language)
        bound_reply=bind_short_name_reply(c,claim,c.latest_vector,voiced*20)
        routing_session=c.live_sessions.get(req.turn_id) or {}
        routing_blocked=bool(handoff_cue(heard) and verdict['decision']!='match' or routing_session.get('handoff_announced')
                             or routing_session.get('had_voice_change') or routing_session.get('had_overlap'))
        if verdict['decision']=='different' and c.voice_anchor is not None:c.owner_left=True
        if routing_blocked:
            overlap_neutral(c)
        elif bound_reply:
            say=''
        elif declared_other:
            # A contradictory declaration closes private context for this voice, but never disables future checks.
            conflict=verdict['decision']=='match'
            if voiced>=150 and c.voice_anchor is None and c.voice_check is None and (c.reprise or c.owner_profile):
                native_checked_this_turn=True
                try:conflict=await asyncio.wait_for(identify(c,clip[:MAX_SAMPLE]),setting('LUMA_VOICE_DEADLINE',2.5))
                except (ErreurMemoire,TimeoutError):pass
            say=guest(c,claim['prenom'],declared=True,conflict=conflict)
        else:
            world=c.worlds.guests.get(c.worlds.active)
            guest_changed=bool(world and world.anchor is not None and c.latest_vector is not None and sum(a*b for a,b in zip(world.anchor,c.latest_vector))<=.38)
            aliases=[w for w in c.worlds.guests.values() if w.conflict_owner]
            alias_match=bool(c.latest_vector is not None and any(
                (resemblance(c.latest_vector,w.anchors or [w.anchor]) or 0)>=.70 for w in aliases))
            conflict=bool(claim['decision']!='meme' and not c.owner_left and
                          (alias_match or world and world.conflict_owner and not guest_changed))
            recheck_sid=scores['candidate'] if scores['candidate'] in c.worlds.guests else c.worlds.active
            accepted=None
            if verdict['decision']=='match' and not conflict:
                c.voice_score=verdict['score']
                if await restore_owner(c):accepted=True
            elif not conflict and not native_anonymous_recheck(c,recheck_sid,clip,voiced*20):
                # A separated local guest match keeps its call-local reference and
                # does not repeat a remote owner comparison on every long sentence.
                accepted=False
            elif not conflict and c.identity in ('owner','guest') and voiced>=150 and len(clip)>=96000:
                before=(c.identity,c.profile,c.epoch)
                t=time.perf_counter()
                native_checked_this_turn=True
                try:accepted=await asyncio.wait_for(identify(c,clip[:MAX_SAMPLE]),setting('LUMA_VOICE_DEADLINE',2.5))
                except (ErreurMemoire,TimeoutError):
                    emit('agent.error',agent='speaker',error='Vérification distante indisponible pour ce tour.')
                active(c.id)
                if before!=(c.identity,c.profile,c.epoch):raise HTTPException(409,'Le correspondant a changé.')
                emit('metric',name='speaker_verification_ms',ms=(time.perf_counter()-t)*1000)
                if accepted and not conflict:
                    await restore_owner(c,remote=True)
                    if c.voice_anchor is None:anchor(c,clip[:MAX_SAMPLE])
                else:accepted=False if conflict else accepted
            if not c.verified_turn and c.identity!='pending':
                say=guest(c,None,vector=c.latest_vector,conflict=conflict)
                if claim['prenom']:c.name=claim['prenom'];c.asked_name=False
            if c.identity=='guest' and claim['decision']=='meme' and not c.verified_turn:
                c.identity='pending';c.name=None;c.asked_name=False;c.declared_other=False
                c.sample.clear();c.voiced_frames=0;c.current.clear()
        c.worlds.share(heard)
        c.waiting_line = hesitation(heard, c.last_tone, c.waiting_line,language=c.language)
        if c.identity == "pending" and refus_net(heard):
            c.voice_check = None
            c.sample.clear()
            c.voiced_frames = 0
            c.frozen = False
        if c.identity == "pending" and not refus_net(heard):
            if not clip and heard:
                clip, voiced = useful_speech(data)
            if not c.frozen and len(c.sample) < MAX_SAMPLE:
                room = MAX_SAMPLE-len(c.sample)
                c.sample.extend(clip[:room])
                c.voiced_frames += min(voiced, room//640)
            if c.voiced_frames >= 150 and len(c.sample)>=96_000:
                # Do not mix later takes into the bytes of an ambiguous, in-flight enrollment.
                c.frozen = True
                try:
                    accepted, added = await verify(c)
                    native_checked_this_turn=True
                except ErreurMemoire as exc:
                    if "nouvelle prise" in str(exc):
                        c.frozen=False
                        c.sample.clear()
                        c.voiced_frames=0
                    accepted=None;added=False
                    emit('agent.error',agent='speaker',error='Reconnaissance indisponible : échange temporaire sans anciens souvenirs.')
                if accepted is False:
                    say = guest(c, claim["prenom"] if claim["decision"]=="autre" else None)
            elif len(c.sample)>=MAX_SAMPLE:
                c.sample.clear()
                c.voiced_frames=0

        # Several short turns may supply the three seconds required by Basira, but only within
        # the same confidently matched temporary voice world. Never concatenate different speakers.
        if c.identity=='guest' and c.latest_vector is not None and voiced>=35:
            world=c.worlds.guests.get(c.worlds.active)
            if world and (resemblance(c.latest_vector,[world.anchor]) or 0)>=.70:
                room=MAX_SAMPLE-len(world.sample)
                world.sample.extend(clip[:room]);world.voiced+=min(voiced,room//640)
                if native_checked_this_turn:world.checked_bytes=len(world.sample)
                followed_guest=bool(c.voice_anchor is not None and scores['candidate']==world.key
                                    and not world.conflict_owner and not world.owner_reference)
                if (not world.conflict_owner and not native_checked_this_turn and world.voiced>=150
                        and not followed_guest and len(world.sample)-world.checked_bytes>=96000
                        and native_anonymous_recheck(c,world.key,bytes(world.sample),world.voiced*20)):
                    sample=bytes(world.sample);world.checked_bytes=len(sample)
                    try:matched=await asyncio.wait_for(identify(c,sample),setting('LUMA_VOICE_DEADLINE',2.5))
                    except (ErreurMemoire,TimeoutError):matched=None
                    if matched:
                        if world.claimed_other and not c.owner_left:
                            world.conflict_owner=True
                            emit('speaker.conflict',speaker_id=world.key,state='declared_identity_conflict')
                        elif await restore_owner(c,remote=True):
                            anchor(c,sample);say=''
                    if len(world.sample)>=MAX_SAMPLE and not matched:
                        world.sample.clear();world.voiced=0;world.checked_bytes=0

        if c.verified_turn and not handoff_cue(heard):
            learn_clean_owner(c,req.turn_id,c.latest_vector,voiced*20,
                clean=overlap is not None and c.overlap_state.get('status')=='clean')
        shared_followup=c.fil.continues(heard)
        registered=c.fil.user(req.turn_id,c.worlds.active or 'unknown',
                   c.contact if c.verified_turn else c.name or 'Voix non attribuée',heard,verified=c.verified_turn)
        take=c.voice_takes[req.turn_id];world=c.worlds.guests.get(c.worlds.active)
        if registered:
            take.update(frozen=True,eligible=not routing_blocked and not c.verified_turn and not c.name and not declared_other
                        and not (world and (world.claimed_other or world.conflict_owner)))
            if c.identity=='guest' and not routing_blocked:
                if world:take['guest_world']=world.key
                else:take['unassigned_guest']=True
                # The local worker observes at most 12 seconds. Its prefix cannot
                # justify an exact-full-utterance retrospective correction.
                if len(clip)<=MAX_SAMPLE:
                    retain_guest_reference(c,observation,req.turn_id,world,digest,voiced*20)
        associate_call_user(c,req.turn_id,heard,clean=True,voiced_ms=voiced*20)
        apply_late_label(c,req.turn_id)
        monitor_heard(c,req.turn_id,heard,clean=True,voiced_ms=voiced*20,native=c.recognition=='basira' and c.verified_turn)
        queue_focus_validation(c,req.turn_id,clip,c.latest_vector,voiced*20,text=heard)
        elapsed(c,req.turn_id,'speaker_routing_ms',routing_at)
        emit('speaker',identity='owner' if c.verified_turn else c.identity,
             name=c.contact if c.verified_turn else c.name,speaker_id=c.worlds.active,
             recognition=c.recognition,
             state='known' if c.verified_turn else 'different' if c.worlds.active in c.worlds.guests else 'uncertain')
        trace.event('context.shared',call_id=c.id,turn_id=req.turn_id,epoch=c.epoch,
                    speaker_id=c.worlds.active,context_events_count=len(c.fil.context()))
        if c.identity == "owner" and c.verified_turn:
            # Pre-verification turns are temporary and can include another speaker.
            c.current.clear()
            history = journal.history(c.profile)
            journal.save(c.profile,c.id,req.turn_id,heard)
            words = simple(heard)
            previous_words = next((turn["content"] for turn in reversed(history) if turn["role"]=="user"), "")
            declined = refus_net(heard) or bool(fin_sujet(heard))
            explicit_past=historical_request(heard)
            if explicit_past:shared_followup=False
            resume = c.resume_due and not declined
            memory_request = explicit_past or (MemoryRouter.explicit(heard) and not shared_followup)
            cached=None if memory_request else cached_personal_context(c,heard,
                followup=shared_followup or len(set(MemoryRouter.terms(heard)))<3)
            failed_read = False
            if declined:
                cancel_personal_reads(c)
            elif cached is not None:
                c.recall_context,c.recall_subject,c.recall_context_at=cached
                c.turns_since_recall=0
                trace.event('memory.cache',call_id=c.id,turn_id=req.turn_id,epoch=c.epoch,cache_hit=True,method='local')
            elif shared_followup and not memory_request:
                subject=heard if MemoryRouter.terms(heard) else c.recall_subject or previous_words or heard
                task=queue_personal_read(c,req.turn_id,subject)
                if task:c.resume_read=task;c.read_subject=subject;c.read_started=time.monotonic()
                # Final voice proof is present; shared context answers immediately
                # while a quick, scoped native read runs independently.
                ready=cached_personal_context(c,heard,followup=True)
                if ready:c.recall_context,c.recall_subject,c.recall_context_at=ready
                trace.event('memory.route',call_id=c.id,turn_id=req.turn_id,epoch=c.epoch,reason='shared_continuation',cache_hit=bool(c.recall_context),prefetch=bool(c.resume_read))
                supervision.measure('memory_wait_ms',0)
                trace.event('latency.stage',call_id=c.id,turn_id=req.turn_id,epoch=c.epoch,stage='memory_wait_ms',ms=0,reason='shared_continuation')
            elif resume or memory_request or (not added and MemoryRouter.level(heard)!='L1'):
                context, ms = await retrieve(c,MemoryRouter.query(heard,previous_words),heard)
                failed_read = context is None
                c.recall_context = context
                c.recall_subject=c.read_subject
                c.recall_context_at=time.monotonic() if context is not None else 0
                c.turns_since_recall = 0
            elif c.resume_read and c.resume_read.done():
                context, ms = c.resume_read.result()
                c.resume_read = None
                failed_read = context is None
                c.recall_context = context
                c.recall_subject=c.read_subject
                c.recall_context_at=time.monotonic() if context is not None else 0
                c.turns_since_recall = 0
            elif c.resume_read:
                failed_read = True
            c.resume_due = False
            context = dict(c.recall_context or {}) if c.recall_context_at and time.monotonic()-c.recall_context_at<60 else {}
            local=journal.recall_local(c.profile,MemoryRouter.query(heard,previous_words))
            # Current turn is already in the journal. Keep it as current speech, not a purported old memory.
            local=[s for s in local if s['heard']!=heard]
            if local:
                cloud=context.get('sources',[])
                unique=[s for s in local if not any(MemoryRouter.subject(s['heard']) in MemoryRouter.subject(x['texte']) for x in cloud)]
                sources=unique+cloud
                terms=set(MemoryRouter.terms(heard))
                if terms:sources.sort(key=lambda s:len(terms&set(MemoryRouter.terms(s['texte']))),reverse=True)
                sources=sources[:16]
                context={'sources':sources,'extraits':[s['texte'] for s in sources],
                         'indices':{**context.get('indices',{}),'journal_local':len(unique)}}
            pending_private=any(not task.done() for task in c.personal_reads.values())
            if pending_private or failed_read:
                context['indices']={**context.get('indices',{}),'cloud_read':'pending' if pending_private else 'unavailable'}
            c.phase = "reponse"
            if context.get('sources'):
                emit('memory.result',level=MemoryRouter.level(heard),sources=context['sources'],historical=context.get('indices',{}).get('historique'))
            if ms is not None and context.get("sources"):
                c.waiting_line = hesitation(heard, c.last_tone, None, souvenir_retrouve=True,language=c.language)
            if failed_read and memory_request and not context.get('sources') and not history:
                say, ton = "Je cherche encore le passage précis dans nos anciens échanges.", "pensif"
            else:
                if failed_read:resume=False
                experience = experience_luma.contexte(
                    journal.file,c.profile,c.id,req.turn_id,heard,context.get("sources",[]))
                rep = await generate(history, heard, context.get("extraits",[]), resume,
                                             name=c.contact, interruption=req.interruption,
                                             indices=context.get("indices",{}), ton_precedent=c.last_tone, experience=experience)
                say, ton = rep.texte, rep.ton
                if experience:
                    avis, preuves = rep.avis, experience["preuves"]
            c.turns_since_recall += 1
            active(c.id)
            if c.confirmation_due:
                added = True
                c.confirmation_due = False
            journal.save(c.profile,c.id,req.turn_id,heard,say,ms,avis=avis,preuves=preuves)
            wake_writer.set()
        else:
            greeting = brief_pickup or re.fullmatch(r"(?:all[oô]|allah|hello|bonjour|salut|oui|all[oô][, ]+oui|oui[, ]+all[oô])[.!?,\s]*",heard,re.I)
            if not say and greeting and not c.current and c.identity=="pending":
                if c.language=='en':
                    say=(f"Hello, it’s Luma calling again. Am I speaking to {c.contact}?" if c.reprise else
                         f"Hello, I’m Luma, the AI assistant. Am I speaking to {c.contact}?")
                else:
                    say = (f"Allô, c’est Luma, je vous rappelle. Je parle bien à {c.contact} ?" if c.reprise else
                           f"Bonjour, c’est Luma, l’assistante IA. Je parle bien à {c.contact} ?")
                c.asked_owner = True
            elif not say and c.identity=="pending" and c.asked_owner and re.fullmatch(r"(?:oui|oui c.est moi|c.est moi|oui tout à fait)[.!?,\s]*",heard,re.I):
                c.asked_owner=False
                if c.language=='en':
                    say=("I’m listening. What would you like to continue with?" if c.reprise else
                         "Nice to meet you! What would you like to discuss?")
                else:
                    say = ("Je vous écoute, vous alliez me dire quelque chose ?" if c.reprise else
                           "Enchantée ! De quoi aimeriez-vous parler ?")
            else:
                c.asked_owner = False
            if not say:
                c.phase = "reponse"
                rep = await generate(c.current, heard, [], False, name=c.name,
                                             guest=True, interruption=req.interruption,
                                             ton_precedent=c.last_tone)
                say, ton = rep.texte, rep.ton
            active(c.id)
            note(c,req.turn_id,heard,say)
        c.last_tone = ton
        c.voice_tracking['assigned_speaker']='owner' if c.verified_turn else c.worlds.active if c.identity=='guest' else None
        c.voice_tracking['native_pending']=any(not t.done() for t in c.native_checks.values())
        segment_id=None if req.turn_id in c.streamed_turns else c.fil.propose(req.turn_id,say)
        return {"heard":heard,"say":say,"ton":ton,"identity":c.identity,"enrolled_now":added,"recall_ms":ms,
                "segment_id":segment_id,"call_context":c.fil.snapshot(),
                "voice_tracking":c.voice_tracking,
                "speaker_state":"known" if c.verified_turn else "different" if c.worlds.active in c.worlds.guests else "uncertain",
                "memory_write":"queued" if c.identity=='owner' and c.verified_turn else "temporary",
                "speaker_id":c.worlds.active,"speaker_name":c.contact if c.identity=='owner' and c.verified_turn else c.name,
                "recognition":c.recognition,
                "speaker_scope":"person/private" if c.identity=='owner' and c.verified_turn else "call/speaker/temporary"}

    def shared_request(c,tid,kind,digest=''):
        value=(kind,digest);previous=c.shared_inputs.get(tid)
        if previous is not None:
            if previous!=value:raise HTTPException(409,'Cet identifiant de parole est déjà utilisé.')
            cache=c.listen_cache if kind=='listen' else c.response_cache
            if tid not in cache and tid not in c.turns:
                raise HTTPException(409,'Cette demande a déjà été traitée. Utilisez un nouvel identifiant.')
            return
        if tid in c.overlap_inputs or tid in c.cache or tid in c.voice_takes or len(c.shared_inputs)>=1024:
            raise HTTPException(409,'Utilisez un nouvel identifiant de parole.')
        c.shared_inputs[tid]=value

    async def shared_task(c,tid,work):
        task=c.turns.get(tid)
        if task is None:
            async def run():
                async with c.busy:
                    active(c.id)
                    if c.phase=='sonnerie':raise HTTPException(409,'Décrochez avant de parler.')
                    c.turn_id=tid
                    try:
                        result=await work()
                        if isinstance(result,dict):result['conversation_speaker']=c.focus.snapshot()
                        return result
                    finally:
                        if call is c and c.phase!='termine':c.phase='ecoute';c.turn_id=None
            task=asyncio.create_task(run());c.turns[tid]=task
        try:return await asyncio.shield(task)
        except asyncio.CancelledError:raise HTTPException(409,'La parole a été rendue à l’interlocuteur.') from None
        finally:
            if task.done() and c.turns.get(tid) is task:c.turns.pop(tid,None)

    @app.post('/api/listen')
    async def listen(req:Turn):
        c=active(req.call_id);data=pcm(req.audio,3200);digest=hashlib.sha256(data).hexdigest()
        shared_request(c,req.turn_id,'listen',digest)
        if not c.fil.bind_audio(req.turn_id,digest):raise HTTPException(409,'Cet identifiant de parole est déjà utilisé.')
        async def ingest():
            if req.turn_id in c.listen_cache:return c.listen_cache[req.turn_id]
            c.owner_capture_proof.clear();c.verified_turn=False
            session=c.live_sessions.get(req.turn_id)
            if session and session.get('cancelled'):raise HTTPException(409,'Cette prise de parole est annulée.')
            cached=c.live_cache.get((req.turn_id,digest))
            if (not session or session.get('samples')!=len(data)//2 or
                    cached is not None and cached.get('start_ms')!=session['base_ms']):cached=None
            if session is None:session=new_live_session(c,req.turn_id)
            if len(data)>MAX_SAMPLE:analysis={'status':'uncertain','reason':'too_long'}
            elif cached is not None:analysis=cached['analysis']
            elif not overlap_status()['available']:analysis={'status':'unavailable'}
            else:
                try:
                    async with asyncio.timeout(9):analysis=await inspect_audio(c,req.turn_id,data)
                    if not isinstance(analysis,dict):analysis={'status':'unavailable'}
                except Exception:analysis={'status':'unavailable'}
            active(c.id);state=analysis.get('status');tracks=[];rows=[];updates=[]
            if state=='clean':tracks=[data]
            elif state=='overlap':
                proposed=analysis.get('tracks')
                if (isinstance(proposed,(list,tuple)) and len(proposed)==2 and
                        all(isinstance(track,(bytes,bytearray)) and len(track)==len(data) and
                            3200<=len(track)<=MAX_SAMPLE and len(track)%2==0 and any(track) for track in proposed)):
                    tracks=[bytes(track) for track in proposed]
            if tracks:
                try:
                    async with asyncio.timeout(10):texts=await asyncio.gather(*(transcribe(c,track) for track in tracks))
                    if not all(isinstance(text,str) and text.strip() for text in texts):tracks=[]
                except Exception:tracks=[]
                active(c.id)
            if tracks:
                if session.get('cancelled'):raise HTTPException(409,'Cette prise de parole est annulée.')
                # Declarations and handoffs must close retained focus before
                # that focus can suppress anonymous voice-bank collection.
                observe_focus(c,raw=state,text=texts[0] if state=='clean' else '')
                vectors=cached.get('vectors') if cached is not None else None
                if vectors is not None and len(vectors)!=len(tracks):vectors=None
                if state=='clean' and session.get('had_voice_change'):
                    vectors=[None];updates=[{'speaker_id':None,'candidate_id':None,'status':'ambiguous','ready':False}]
                else:
                    vectors,updates=await accumulate_live(c,req.turn_id,tracks,session['base_ms'],
                        session['base_ms']+len(data)//32,'separated' if len(tracks)==2 else 'clean',vectors=vectors,token=session['token'],
                        promote=not(state=='clean' and not c.voice_anchor))
                observe_focus(c,raw=state,text=texts[0] if state=='clean' else '',
                              vector=vectors[0] if state=='clean' else None,
                              voiced_ms=useful_speech(data)[1]*20 if state=='clean' else 0)
                capture_owner=False;capture_native=False
                if (state=='clean' and len(tracks)==1 and not session.get('had_overlap') and not session.get('had_voice_change')
                        and not session.get('handoff_announced') and not handoff_cue(texts[0])):
                    c.latest_vector=vectors[0]
                    claim=identite_declaree(texts[0],c.contact,reponse_prenom=c.asked_name and c.naming.heard(c.name_target))
                    clip,frames=useful_speech(data)
                    bound_reply=bind_short_name_reply(c,claim,c.latest_vector,frames*20)
                    c.voice_takes.setdefault(req.turn_id,{'digest':hashlib.sha256(clip).hexdigest(),
                        'raw_digest':digest,'frozen':False,'eligible':False,'clean_capture':True})
                    while len(c.voice_takes)>40:c.voice_takes.pop(next(iter(c.voice_takes)))
                    scored=track_voice(c,c.latest_vector,req.turn_id,False)
                    world=c.worlds.guests.get(c.worlds.active)
                    identity_conflict=bool(world and world.conflict_owner and not c.owner_left and claim['decision']!='meme')
                    recheck_sid=scored['candidate'] if scored['candidate'] in c.worlds.guests else c.worlds.active
                    if claim['decision']!='autre' and not identity_conflict:
                        if c.owner_profile and scored['candidate']=='owner':
                            capture_owner=await restore_owner(c)
                        elif frames>=150 and native_anonymous_recheck(c,recheck_sid,clip,frames*20):
                            try:
                                profile,_=await asyncio.wait_for(check_sample(c,clip,False),setting('LUMA_VOICE_DEADLINE',2.5))
                                active(c.id)
                                if profile:
                                    capture_owner=await restore_owner(c,remote=True);capture_native=capture_owner
                                    if capture_owner:anchor(c,clip)
                            except (ErreurMemoire,TimeoutError):pass
                    if not capture_owner:
                        sid=updates[0].get('speaker_id');refs=c.voice_bank.references(sid) if sid else ()
                        if sid and refs and sid not in c.worlds.guests and len(c.worlds.guests)<8:
                            c.worlds.guests[sid]=Monde(sid,name=claim.get('prenom'),anchor=refs[0],anchors=list(refs))
                        if bound_reply:pass
                        elif scored['candidate'] in c.worlds.guests or claim['decision']=='autre' and not updates[0].get('speaker_id'):
                            guest(c,claim.get('prenom'),declared=claim['decision']=='autre',vector=c.latest_vector,
                                  conflict=claim['decision']=='autre' and scored['candidate']=='owner')
                        else:
                            overlap_neutral(c,preserve_focus=True);c.name=claim.get('prenom')
                else:
                    overlap_neutral(c)
                if capture_owner:
                    learn_clean_owner(c,req.turn_id,vectors[0],frames*20,clean=state=='clean')
                for index,(track,text,update) in enumerate(zip(tracks,texts,updates),1):
                    useful_ms=useful_speech(track)[1]*20
                    supervision.event('speaker.sample',call_id=c.id,turn_id=req.turn_id,epoch=c.epoch,
                        sample_ms=len(track)//32,voiced_ms=useful_ms,
                        state='ready' if vectors[index-1] is not None else 'unavailable',
                        reason='none' if vectors[index-1] is not None else 'insufficient_audio' if useful_ms<700 else 'unavailable',language=c.language)
                    sid=update.get('speaker_id');candidate=update.get('candidate_id')
                    world=c.worlds.guests.get(candidate)
                    label=update.get('name') or (c.contact if candidate=='owner' else world.name if world and world.name else
                                               'Voix séparée '+str(index) if len(tracks)==2 else 'Voix non attribuée')
                    claim=identite_declaree(text,c.contact)
                    if sid and claim.get('prenom') and c.voice_bank.link_declared_name(sid,claim['prenom'],req.turn_id,hashlib.sha256(track).hexdigest()):
                        label=claim['prenom'];update['name']=label
                        name_live_speaker(c,sid,label)
                    child=req.turn_id if len(tracks)==1 else 'separated_'+hashlib.sha256((req.turn_id+':'+digest+':'+str(index)).encode()).hexdigest()[:30]
                    row={'turn_id':child,'speaker_id':sid or 'unknown','name':label,'text':text.strip()[:4000],
                         'recognition':'separated_audio' if len(tracks)==2 else 'live_audio','verified':False,
                         'candidate_id':candidate,'parent_turn_id':req.turn_id,'start_ms':0,'end_ms':len(data)//32}
                    if capture_owner:
                        row.update(speaker_id='owner',name=c.contact,verified=True)
                    elif not sid and c.focus.snapshot()['association_allowed']:
                        row.update(speaker_id='unknown',name='Voix non attribuée')
                    elif state=='clean' and c.worlds.active and not sid:
                        row.update(speaker_id=c.worlds.active,name=c.name or label)
                    rows.append(row)
                    followup=c.fil.continues(row['text'])
                    c.fil.user(child,row['speaker_id'],row['name'],row['text'],verified=row['verified'],
                               source='separated_audio' if len(tracks)==2 else 'live_call')
                    associate_call_user(c,child,row['text'],clean=state=='clean' and len(tracks)==1,
                                        voiced_ms=useful_speech(track)[1]*20,vector=vectors[0] if state=='clean' else None)
                    if child in c.speaker_updates and c.speaker_updates[child].get('recognition')=='continuity_pending':
                        linked=c.speaker_updates[child]
                        row.update(candidate_speaker_id=linked['speaker_id'],candidate_label=linked['name'],recognition='continuity_pending')
                    take=c.voice_takes.get(child)
                    if take and take.get('clean_capture'):
                        take.update(frozen=True,eligible=not capture_owner and claim['decision']!='autre')
                        apply_late_label(c,child)
                    remember_language(c,row['text'])
                    c.worlds.share(row['text'])
                    if capture_owner:
                        journal.save(c.profile,c.id,child,row['text']);wake_writer.set()
                        c.owner_capture_proof={'profile':c.profile,'epoch':c.epoch,'revision':c.heard_revision,
                            'turn_id':child,'heard':row['text'],'digest':digest,'followup':followup,
                            'audio_revision':session['audio_revision']}
                        if not fin_sujet(row['text']) and (historical_request(row['text']) or cached_personal_context(c,row['text'],followup=followup) is None):
                            queue_personal_read(c,child,row['text'],kind='history' if historical_request(row['text']) else 'quick')
                    monitor_heard(c,child,row['text'],clean=state=='clean',voiced_ms=useful_speech(track)[1]*20,
                                  native=capture_native)
                    queue_focus_validation(c,child,useful_speech(track)[0],vectors[0] if state=='clean' else None,
                        useful_speech(track)[1]*20,raw=state,text=row['text'])
                if not capture_owner:retain_live_guests(c,updates)
            else:
                observe_focus(c,raw=state)
                overlap_neutral(c)
            diagnostic={'status':state if state in {'clean','overlap','uncertain','unavailable'} else 'unavailable',
                        'track_count':len(rows),'duration_ms':len(data)//32,'beta':True}
            if len(data)>MAX_SAMPLE:diagnostic['reason']='too_long'
            c.overlap_state=diagnostic
            result={'heard':'\n'.join(row['name']+' : '+row['text'] for row in rows),
                    'separated_transcripts':rows,'voice_progress':updates,'call_context':c.fil.snapshot(),
                    'speaker_state':'known' if c.verified_turn else 'uncertain','identity':c.identity,
                    'memory_write':'queued' if c.verified_turn else 'temporary','overlap':diagnostic}
            c.listen_cache[req.turn_id]=result
            while len(c.listen_cache)>32:c.listen_cache.pop(next(iter(c.listen_cache)))
            supervision.event('audio.ingested',call_id=c.id,turn_id=req.turn_id,epoch=c.epoch,count=len(rows))
            return result
        return await shared_task(c,req.turn_id,ingest)

    @app.post('/api/respond')
    async def respond(req:Respond):
        c=active(req.call_id);shared_request(c,req.turn_id,'respond')
        async def answer_shared():
            def current_proof(proof):
                return bool(proof and c.owner_capture_proof and c.verified_turn and c.identity=='owner'
                    and c.profile==c.owner_profile==proof.get('profile') and c.epoch==proof.get('epoch')
                    and c.heard_revision==proof.get('revision') and c.audio_revision==proof.get('audio_revision')
                    and c.owner_capture_proof.get('turn_id')==proof.get('turn_id'))
            def require_proof(proof):
                active(c.id)
                if not current_proof(proof):raise HTTPException(409,'La parole a changé. Je vous écoute.')
            if req.turn_id in c.response_cache:
                if req.turn_id in c.response_owner_proofs:require_proof(c.response_owner_proofs[req.turn_id])
                return c.response_cache[req.turn_id]
            proof=dict(c.owner_capture_proof)
            owner=current_proof(proof)
            if owner:
                heard=proof['heard'];ms=None
                historical=historical_request(heard)
                cached=None if historical else cached_personal_context(c,heard,followup=proof.get('followup',False))
                if historical:
                    row=c.personal_cache.get((c.profile,c.epoch,'history',simple(heard)[:240]))
                    if row and time.monotonic()-row['at']<60:cached=(row['context'],row['subject'],row['at'])
                if fin_sujet(heard):context={}
                elif cached:context=cached[0] or {}
                else:
                    context,ms=await retrieve(c,MemoryRouter.query(heard),heard)
                    context=context or {}
                require_proof(proof)
                c.recall_context=context;c.recall_subject=heard
                c.recall_context_at=cached[2] if cached else time.monotonic() if context else 0
                c.turns_since_recall=0
                local=[row for row in journal.recall_local(c.profile,heard) if row['heard']!=heard]
                sources=local+list(context.get('sources',[]))
                excerpts=[row['texte'] for row in sources[:16]]
                indices={**context.get('indices',{}),'rappel_en_cours':c.personal_read_status=='pending'}
                shared=CALL_CONTEXT.set(tuple(c.fil.context()));external=EXTERNAL.set(())
                speaker=SPEAKER.set({'speaker_id':'owner','verified_name':c.contact,'declared_name':None,
                    'recognition':c.recognition,'attribution_tour':'owner_verified','memory_scope':'person/private',
                    'verification_vocale':c.voice_tracking,'suivi_conversation':c.monitor.snapshot(),
                    'contexte_partage_appel':list(c.worlds.topics)})
                try:
                    response=await express(c,req.turn_id,journal.history(c.profile),heard,excerpts,False,
                        name=c.contact,guest=False,indices=indices,ton_precedent=c.last_tone)
                finally:
                    CALL_CONTEXT.reset(shared);EXTERNAL.reset(external);SPEAKER.reset(speaker)
                require_proof(proof)
                journal.save(c.profile,c.id,proof['turn_id'],heard,response.texte,ms);wake_writer.set()
                c.last_tone=response.ton
                result={'heard':'','say':response.texte,'ton':response.ton,'identity':'owner','enrolled_now':False,
                    'recall_ms':ms,'segment_id':c.fil.propose(req.turn_id,response.texte),'call_context':c.fil.snapshot(),
                    'voice_tracking':c.voice_tracking,'speaker_state':'known','memory_write':'queued',
                    'speaker_id':'owner','speaker_name':c.contact,'recognition':c.recognition,
                    'speaker_scope':'person/private','separated_transcripts':[]}
                c.response_cache[req.turn_id]=result
                c.response_owner_proofs[req.turn_id]=proof
                while len(c.response_cache)>32:
                    old=next(iter(c.response_cache));c.response_cache.pop(old);c.response_owner_proofs.pop(old,None)
                return result
            context=c.fil.context();say='Je vous écoute, que souhaitez-vous reprendre ?';ton='pose'
            world=None;name=None;matched=False;actual=False
            if any(row['role']=='user' for row in context):
                shared=CALL_CONTEXT.set(tuple(context));external=EXTERNAL.set(())
                last=next((row for row in reversed(context) if row['role']=='user'),{})
                sid=last.get('speaker_id');world=c.worlds.guests.get(sid)
                if world is None:
                    sid=last.get('candidate_speaker_id');world=c.worlds.guests.get(sid)
                actual=bool(world and last.get('speaker_id')==world.key and c.worlds.active==world.key)
                name=world.name if actual else None
                matched=actual and comparer(c.latest_vector,c.owner_references,c.worlds.guests.values())['candidate']==world.key
                speaker=SPEAKER.set({'speaker_id':sid if actual else 'unknown','verified_name':None,'declared_name':name,
                    'recognition':'local_guest' if matched else 'declared_guest' if name else 'unassigned',
                    'attribution_tour':'guest_voice_match' if matched and name else 'name_declared' if name else 'unassigned','memory_scope':'call/shared',
                    'presentation_deja_faite':True,'nom_deja_demande':c.asked_name,
                    'suivi_conversation':c.monitor.snapshot(),'contexte_partage_appel':list(c.worlds.topics)})
                c.phase='reponse';begun=time.perf_counter()
                try:
                    response=await express(c,req.turn_id,[],"Répondez aux dernières interventions entendues dans cet appel, en tenant compte de leurs attributions et des questions encore ouvertes.",
                                          [],False,_call_query=next((row['text'] for row in reversed(context) if row['role']=='user'),''),
                                          name=name,guest=True,ton_precedent=c.last_tone)
                    say,ton=response.texte,response.ton
                finally:
                    CALL_CONTEXT.reset(shared);SPEAKER.reset(speaker);EXTERNAL.reset(external)
                    elapsed(c,req.turn_id,'llm_total_ms',begun)
                active(c.id)
            c.last_tone=ton
            result={'heard':'','say':say,'ton':ton,'identity':'guest','enrolled_now':False,'recall_ms':None,
                    'segment_id':c.fil.propose(req.turn_id,say),'call_context':c.fil.snapshot(),
                    'voice_tracking':{'state':'uncertain','provisional':True,'assigned_speaker':None},
                    'speaker_state':'known' if matched else 'uncertain','memory_write':'temporary',
                    'speaker_id':world.key if actual else None,'speaker_name':name,
                    'recognition':'local_guest' if matched else 'declared_guest' if name else 'unassigned',
                    'speaker_scope':'call/shared','separated_transcripts':[]}
            c.response_cache[req.turn_id]=result
            while len(c.response_cache)>32:c.response_cache.pop(next(iter(c.response_cache)))
            return result
        return await shared_task(c,req.turn_id,answer_shared)

    @app.post("/api/dialogue")
    async def talk(req: Turn):
        c = active(req.call_id)
        if req.turn_id in c.shared_inputs:raise HTTPException(409,'Utilisez un nouvel identifiant de parole.')
        if overlap is not None:
            digest=hashlib.sha256(pcm(req.audio,3200)).hexdigest()
            previous=c.overlap_inputs.setdefault(req.turn_id,digest)
            if previous!=digest:raise HTTPException(409,'Cet identifiant de parole est déjà utilisé.')
            while len(c.overlap_inputs)>64:c.overlap_inputs.pop(next(iter(c.overlap_inputs)))
        queued_at=time.perf_counter()
        if c.phase=="sonnerie":
            raise HTTPException(409,"Décrochez avant de parler.")
        async def run():
            async with c.busy:
                elapsed(c,req.turn_id,'queue_wait_ms',queued_at)
                active(c.id)
                if req.turn_id in c.cache:
                    return c.cache[req.turn_id]
                c.turn_id=req.turn_id
                c.phase="transcription"
                debut = time.monotonic()
                try:
                    emit('turn.start',phase='transcription')
                    result = await dialogue(c,req)
                    result['conversation_speaker']=c.focus.snapshot()
                    emit('metric',name='server_response_ms',ms=(time.monotonic()-debut)*1000)
                    elapsed(c,req.turn_id,'turn_total_ms',debut)
                    trace.event('turn.done',call_id=c.id,turn_id=req.turn_id,epoch=c.epoch,speaker_id=c.worlds.active)
                    if result.get('recall_ms') is not None: emit('metric',name='recall_ms',ms=result['recall_ms'])
                    c.cache[req.turn_id]=result
                    if len(c.cache)>30:
                        c.cache.pop(next(iter(c.cache)))
                    return result
                except (ErreurGeneration, ErreurMemoire, asyncio.CancelledError) as exc:
                    if isinstance(exc,asyncio.CancelledError) and c.voice_check:
                        c.voice_check.cancel();c.voice_check=None
                        c.sample.clear();c.voiced_frames=0;c.frozen=False
                    if isinstance(exc,asyncio.CancelledError):c.fil.discard(req.turn_id);c.naming.cancel(req.turn_id)
                    logging.getLogger("uvicorn.error").warning(
                        "Appel local %s phase=%s issue=%s duree_ms=%d",
                        time.strftime("%Y-%m-%d %H:%M:%S"), c.phase, type(exc).__name__,
                        round((time.monotonic()-debut)*1000),
                    )
                    raise
                finally:
                    wake_writer.set()
                    if call is c and c.phase!="termine":
                        c.phase="ecoute"
                        c.turn_id=None
        task = c.turns.get(req.turn_id)
        if task is None:
            task = asyncio.create_task(run())
            c.turns[req.turn_id] = task
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            raise HTTPException(409,"La parole a été rendue à l’interlocuteur.") from None
        finally:
            if task.done() and c.turns.get(req.turn_id) is task:
                c.turns.pop(req.turn_id,None)

    @app.post("/api/interrupt")
    async def interrupt(req: Interrupt):
        c = active(req.call_id)
        if req.turn_id and req.turn_id in c.live_sessions:
            c.live_sessions[req.turn_id]['cancelled']=True
            if c.live_scan and not c.live_scan.done() and c.live_scan.get_name()=='speaker_'+req.turn_id:c.live_scan.cancel()
            for key in list(c.live_cache):
                if key[0]==req.turn_id:c.live_cache.pop(key,None)
        if req.turn_id:c.fil.discard(req.turn_id);c.naming.cancel(req.turn_id)
        if req.turn_id and c.turn_id==req.turn_id and c.voice_check:
            c.voice_check.cancel();c.voice_check=None
            c.sample.clear();c.voiced_frames=0;c.frozen=False
        if req.turn_id and (task := c.turns.get(req.turn_id)):
            task.cancel()
            supervision.event('turn.cancelled',call_id=c.id,turn_id=req.turn_id)
        if req.turn_id and (task := c.audio_tasks.get(req.turn_id)): task.cancel()
        if req.turn_id:c.voice_prefetch.pop(req.turn_id,None)
        if req.turn_id and (task := c.observations.pop(req.turn_id,None)):task.cancel()
        for task in c.speech_tasks.get(req.turn_id or 'greeting',set()).copy(): task.cancel()
        return {"ok":True}

    @app.post("/api/voice")
    @app.post("/api/turn")
    async def retired():
        raise HTTPException(410,"Rechargez le téléphone pour utiliser le consentement et le dialogue de cette version.")

    @app.post("/api/hangup")
    async def hangup(req: Hangup):
        nonlocal pending_callback
        if call and call.id == req.call_id:
            if req.callback and call.phase!='termine':pending_callback=shared_continuation(call)
            elif not req.callback:pending_callback=None
            stop(call)
            return {"ok":True,"callback":bool(req.callback and pending_callback is not None)}
        return {"ok":True,"callback":False}

    @app.post("/api/forget")
    async def forget():
        nonlocal call,pending_callback
        pending_callback=None
        stop(call)
        call = None
        await continuity.close()
        async with profile_lock:
            await memory.forget()
            journal.forget()
        summary={'enabled':call_memory is not None,'scope':'known_calls_current_process',
                 'requested':0,'confirmed':0,'failed':0,'skipped':0}
        if call_memory is not None:
            for identity in tuple(known_call_memories):
                summary['requested']+=1
                try:
                    if not call_memory.status(identity).get('known'):
                        summary['skipped']+=1;known_call_memories.discard(identity);continue
                    confirmed=await asyncio.wait_for(call_memory.forget(identity),4)
                except Exception:confirmed=False
                if confirmed:
                    summary['confirmed']+=1;known_call_memories.discard(identity)
                else:summary['failed']+=1
        return {'ok':summary['failed']==0,'owner_forgotten':True,'call_memory':summary}

    @app.post("/api/say")
    async def say(req: Speech, request:Request):
        c=active(req.call_id) if req.call_id else None
        tid=req.turn_id or 'greeting'
        task=asyncio.create_task(synthesize(c,req.text,req.ton))
        if c: c.speech_tasks.setdefault(tid,set()).add(task)
        try:
            return Response(await task,media_type='audio/wav')
        except asyncio.CancelledError:
            raise HTTPException(409,'Lecture audio annulée.') from None
        finally:
            if c:
                c.speech_tasks.get(tid,set()).discard(task)
                if not c.speech_tasks.get(tid): c.speech_tasks.pop(tid,None)

    @app.post('/api/delivered')
    async def delivered(req:Delivered):
        c=active(req.call_id)
        accepted=c.fil.delivered(req.segment_id)
        trace.event('context.append',call_id=c.id,epoch=c.epoch,played=int(accepted),method='shared_call')
        return {'ok':accepted,'call_context':c.fil.snapshot()}

    @app.post("/api/say/stream")
    async def say_stream(req: Speech):
        c=active(req.call_id) if req.call_id else None
        tid=req.turn_id or 'greeting'
        queue=asyncio.Queue(maxsize=8)
        ready=asyncio.get_running_loop().create_future()
        async def produce():
            started=time.perf_counter()
            language_token=CALL_LANGUAGE.set(c.language if c else 'fr')
            try:
                if hasattr(voice,'flux'):
                    async with aclosing(voice.flux(req.text,req.ton)) as audio:
                        async for pcm in audio:
                            if not ready.done():
                                if c:elapsed(c,tid,'tts_server_first_chunk_ms',started)
                                ready.set_result(True)
                            await queue.put(struct.pack('!I',len(pcm))+pcm)
                else:
                    data=await synthesize(c,req.text,req.ton)
                    with wave.open(io.BytesIO(data),'rb') as wav:
                        if wav.getparams()[:3]!=(1,2,24000):raise RuntimeError('Format vocal invalide.')
                        while pcm:=wav.readframes(2048):
                            if not ready.done(): ready.set_result(True)
                            await queue.put(struct.pack('!I',len(pcm))+pcm)
                if not ready.done():ready.set_result(False)
                await queue.put(struct.pack('!I',0))
            except asyncio.CancelledError:
                if not ready.done():ready.cancel()
                raise
            except Exception as exc:
                supervision.event('tts.error',call_id=c.id if c else None,turn_id=tid,
                                  code=exc.code if isinstance(exc,ErreurVoix) else 'tts_unavailable')
                if not ready.done():ready.set_result(False)
                # Explicit error frame: a truncated phrase must not look complete.
                await queue.put(struct.pack('!I',0xffffffff))
            finally:CALL_LANGUAGE.reset(language_token)
        task=asyncio.create_task(produce())
        if c:c.speech_tasks.setdefault(tid,set()).add(task)
        def detach():
            if c:
                c.speech_tasks.get(tid,set()).discard(task)
                if not c.speech_tasks.get(tid):c.speech_tasks.pop(tid,None)
        try:
            if not await ready:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
                detach()
                raise HTTPException(503,'La voix est temporairement indisponible.')
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            detach()
            raise HTTPException(409,'Lecture audio annulée.') from None
        async def body():
            try:
                while True:
                    # Interruption can cancel a producer blocked on backpressure.
                    if task.cancelled():return
                    if task.done() and queue.empty():
                        break
                    if not queue.empty():
                        frame=queue.get_nowait()
                        yield frame
                        if len(frame)==4:return
                        continue
                    get=asyncio.create_task(queue.get())
                    try:
                        await asyncio.wait((get,task),return_when=asyncio.FIRST_COMPLETED)
                        if task.cancelled():return
                        if not get.done():
                            get.cancel()
                            await asyncio.gather(get,return_exceptions=True)
                            continue
                        frame=get.result()
                    finally:
                        if not get.done():
                            get.cancel()
                            await asyncio.gather(get,return_exceptions=True)
                    yield frame
                    if len(frame)==4:return
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
                detach()
        return StreamingResponse(body(),media_type='application/octet-stream',headers={
            'X-Audio-Protocol':'pcm16le-framed','X-Audio-Sample-Rate':'24000','X-Accel-Buffering':'no'})

    def record(c,tid,kind,data):
        if kind=='metric': supervision.measure(data.get('name','unknown'),data.get('ms'))
        elif kind=='usage':
            supervision.usage['requests']+=1
            for k in ('prompt_tokens','completion_tokens'): supervision.usage[k]+=data.get(k,0)
        supervision.event(kind,call_id=c.id,turn_id=tid,epoch=c.epoch,**data)

    @app.get('/api/supervision')
    async def inspect():
        out=supervision.snapshot()
        out['overlap']={**overlap_status(),'last_analysis':dict(call.overlap_state) if call else {}}
        out['live_speakers']={'participants':call.voice_bank.view(),'progress':call.live_progress,
                              'analysing':bool(call.live_scan and not call.live_scan.done())} if call else {}
        out['voice_progress']=list(call.live_progress) if call else []
        out['conversation_monitor']=call.monitor.snapshot() if call else {}
        out['conversation_speaker']=call.focus.snapshot() if call else {}
        out['trace']=trace.snapshot(call.id) if call else []
        out['trace_write_failures']=trace.write_failures
        out['call_context']=call.fil.snapshot() if call else {}
        out['call_threads']=call.fil.threads(max_quotes=4) if call else []
        last_words=next((row['text'] for row in reversed(call.fil.context()) if row['role']=='user'),'') if call else ''
        out['call_dossiers']=call.dossiers.context(last_words) if call else []
        out['dossier_state']=call.dossiers.snapshot() if call else {}
        out['call_memory']=call_memory_status(call)
        out['speaker_updates']=list(call.speaker_updates.values()) if call and call.phase!='termine' else []
        out['voice_tracking']={**call.voice_tracking,
            'native_pending':any(not t.done() for t in call.native_checks.values())} if call and call.phase!='termine' else {}
        rows=journal.run("SELECT sent,confirmed,COUNT(*) FROM turns WHERE heard!='' GROUP BY sent,confirmed")
        out['events']=[ev for ev in out['events'] if call and ev.get('call_id')==call.id and ev.get('epoch')==call.epoch]
        out['writes']={'queued':sum(n for sent,_,n in rows if not sent),
                       'accepted':sum(n for sent,ok,n in rows if sent and ok==0),
                       'confirmed':sum(n for _,ok,n in rows if ok==1),
                       'failed':sum(n for _,ok,n in rows if ok==-1)}
        out['call']={'id':call.id,'conversation_id':call.conversation_id,'shared_continuation':call.shared_continuation,'phase':call.phase,'identity':call.identity,'language':call.language,'language_source':call.language_source,'epoch':call.epoch,'speaker_id':call.worlds.active,'recognition':call.recognition,'topics':call.worlds.topics,'speakers':([{'speaker_id':'owner','declared_name':call.contact,'persistent':True,'scope':'person/private','active':call.worlds.active=='owner'}] if call.owner_profile else [])+call.worlds.view()} if call else None
        return out

    @app.get('/api/trace')
    async def download_trace(call_id:str):
        if not call or call.id!=call_id:raise HTTPException(404,'Appel introuvable.')
        trace.flush()
        return JSONResponse({'events':trace.snapshot(call.id),'write_failures':trace.write_failures},
            headers={'Content-Disposition':'attachment; filename="luma-call-trace.json"'})

    @app.post('/api/metrics')
    async def metric(req:Request):
        obj=await req.json();c=active(obj.get('call_id'))
        allowed={'first_sound_ms','barge_in_ms','speech_end_to_first_sound_ms','tts_first_chunk_ms'}
        name=obj.get('name'); ms=obj.get('ms')
        if name not in allowed or type(ms) not in (int,float) or not 0<=ms<300000:
            raise HTTPException(422,'Mesure invalide')
        supervision.measure(name,ms)
        supervision.event('client.metric',call_id=c.id,name=name,ms=round(ms,1))
        return {'ok':True}

    @app.post('/api/dialogue/stream')
    async def streamed_talk(req:Turn):
        c=active(req.call_id); epoch=c.epoch
        started=time.perf_counter();generation_at=None;first_sentence=False
        queue=asyncio.Queue(maxsize=256)
        def sink(kind,data):
            nonlocal first_sentence,generation_at
            if call is not c or c.phase=='termine': return
            if kind=='generation.start':generation_at=time.perf_counter()
            if kind=='speaker':data={**data,'conversation_speaker':c.focus.snapshot()}
            if kind=='sentence':
                c.streamed_turns[req.turn_id]=True
                while len(c.streamed_turns)>40:c.streamed_turns.pop(next(iter(c.streamed_turns)))
                data={**data,'segment_id':c.fil.propose(req.turn_id,data['text'])}
                if not first_sentence:
                    first_sentence=True
                    elapsed(c,req.turn_id,'call_first_sentence_ms',started)
                    if generation_at:elapsed(c,req.turn_id,'llm_first_sentence_ms',generation_at)
            record(c,req.turn_id,kind,data)
            if kind in ('sentence','speaker','transcript','separated_transcripts'):
                queue.put_nowait({'type':kind,**data,**({'turn_id':req.turn_id} if kind=='separated_transcripts' else {})})
        async def produce():
            token=EMIT.set(sink)
            try:
                result=await talk(req)
                await queue.put({'type':'result',**result})
            except asyncio.CancelledError: raise
            except Exception as exc:
                detail=exc.detail if isinstance(exc,HTTPException) else str(exc) if isinstance(exc,RuntimeError) else 'Erreur du dialogue.'
                record(c,req.turn_id,'turn.error',{'error':detail,'code':getattr(exc,'code',type(exc).__name__)})
                await queue.put({'type':'error','detail':detail,'code':'generation_indisponible' if isinstance(exc,ErreurGeneration) else 'dialogue_error'})
            finally:
                EMIT.reset(token)
                await queue.put(None)
        async def events():
            task=asyncio.create_task(produce())
            try:
                while True:
                    item=await queue.get()
                    if item is None: break
                    yield 'data: '+json.dumps(item,ensure_ascii=False)+'\n\n'
            finally:
                task.cancel()
                if req.turn_id in c.turns: c.turns[req.turn_id].cancel()
                with suppress(asyncio.CancelledError): await task
        return StreamingResponse(events(),media_type='text/event-stream',headers={'X-Accel-Buffering':'no'})

    @app.websocket('/api/audio')
    async def audio(ws:WebSocket):
        host=ws.headers.get('host',''); origin=ws.headers.get('origin')
        if not re.fullmatch(r'(127\.0\.0\.1|localhost)(:\d{1,5})?',host) or origin!='http://'+host:
            await ws.close(code=1008);return
        await ws.accept()
        c=None;helper=None;tid=None;pending=None;epoch=None;stream_audio=bytearray();last_voice_scan=0;last_local_scan=0;last_overlap_scan=0
        try:
            obj=await asyncio.wait_for(ws.receive_json(),3)
            c=active(obj.get('call_id'));tid=obj.get('turn_id','');epoch=c.epoch
            if c.phase=='sonnerie' or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',tid) or len(c.audio_tasks)>=2:
                await ws.close(code=1008);return
            if tid in c.live_sessions:
                await ws.close(code=1008);return
            session=new_live_session(c,tid);token=session['token']
            c.audio_tasks[tid]=asyncio.current_task()
            pending=asyncio.get_running_loop().create_future();c.transcripts[tid]=pending
            last_prefetch=0
            async def partial(text,final):
                nonlocal last_prefetch
                if call is not c or c.phase=='termine' or c.epoch!=epoch: return
                await ws.send_json({'type':'transcript','text':text,'final':final})
                supervision.event('stt.final' if final else 'stt.partial',call_id=c.id,turn_id=tid,epoch=c.epoch,text=text)
                # Anticipation is held inside this profile and never reaches the model before voice verification.
                c.live_partial[tid]=text[:1500]
                while len(c.live_partial)>8:c.live_partial.pop(next(iter(c.live_partial)))
                if handoff_cue(text):
                    session['handoff_announced']=True
                    observe_focus(c,text=text)
                    c.monitor.announce(c.id,text,c.worlds.active);invalidate_personal_preview(c)
                if time.monotonic()-last_prefetch>1 and start_personal_prefetch(c,tid,text):
                    last_prefetch=time.monotonic()
            language_token=CALL_LANGUAGE.set(c.language)
            try:
                helper=TranscriptionFlux(partial);await helper.start()
            finally:CALL_LANGUAGE.reset(language_token)
            async with asyncio.timeout(25):
                while True:
                    msg=await ws.receive()
                    if msg['type']=='websocket.disconnect': break
                    if msg.get('bytes') is not None:
                        if call is not c or c.phase=='termine' or session.get('cancelled'):break
                        if c.epoch!=epoch:
                            invalidate_personal_preview(c,tid);epoch=c.epoch
                        if len(stream_audio)+len(msg['bytes'])>800000:break
                        await helper.feed(msg['bytes'])
                        stream_audio.extend(msg['bytes'])
                        c.live_sessions[tid]['samples']=len(stream_audio)//2
                        if overlap is not None and len(stream_audio)-last_overlap_scan>=32000:
                            start=max(0,len(stream_audio)-96000)
                            start-=start%2
                            if schedule_live(c,tid,token,bytes(stream_audio[start:]),session['base_ms']+start//32,ws):
                                last_overlap_scan=len(stream_audio)
                        previous=c.observations.get(tid)
                        if overlap is None and len(stream_audio)-last_local_scan>=16000 and (previous is None or previous.done()):
                            last_local_scan=len(stream_audio)
                            local_clip,local_frames=useful_speech(bytes(stream_audio[-64000:]))
                            if local_frames>=35:
                                async def scan(payload):
                                    vector=await observe_voice(c,payload,tid)
                                    if call is c and c.phase!='termine' and c.epoch==epoch:
                                        snapshot=track_voice(c,vector,tid,True)
                                        candidate=snapshot['candidate']
                                        world=c.worlds.guests.get(candidate)
                                        name=c.contact if candidate=='owner' else world.name if world else None
                                        score=next((r['score'] for r in snapshot['candidates'] if r['speaker_id']==candidate),None)
                                        try:
                                            await ws.send_json({'type':'speaker_hint','turn_id':tid,
                                                'speaker_id':candidate,'name':name,'score':score,
                                                'provisional':True,'margin':snapshot['margin']})
                                        except (RuntimeError,WebSocketDisconnect):pass
                                        if snapshot['candidate']!='owner' and c.resume_read:
                                            c.resume_read.cancel();c.resume_read=None
                                    return vector
                                c.observations[tid]=asyncio.create_task(scan(local_clip))
                                background_reads.add(c.observations[tid]);c.observations[tid].add_done_callback(finished_read)
                        if (overlap is None and c.reprise and tid not in c.voice_prefetch and
                                len(stream_audio)-last_voice_scan>=16000):
                            last_voice_scan=len(stream_audio)
                            sample,frames=useful_speech(bytes(stream_audio[-MAX_SAMPLE:]))
                            if frames>=150 and len(sample)>=96000:
                                state=await memory.readiness()
                                if state.get('enrolled') and state.get('profile'):
                                    task=native_check(c,sample,state['profile'],tid)
                                    c.voice_prefetch[tid]=(task,state['profile'],epoch,hashlib.sha256(sample).hexdigest())
                                    supervision.event('speaker.prefetch',call_id=c.id,turn_id=tid,epoch=epoch,sample_ms=round(len(sample)/32))
                    elif msg.get('text'):
                        command=json.loads(msg['text'])
                        if command.get('type')=='end':
                            text=await helper.finish()
                            if not pending.done(): pending.set_result(text)
                            return
        except (WebSocketDisconnect,HTTPException,RuntimeError,ValueError,TimeoutError): pass
        finally:
            if pending and not pending.done(): pending.set_result('')
            if helper: await helper.close()
            if c and tid:
                c.audio_tasks.pop(tid,None)
                # Keep the final future for the HTTP turn, bounded to avoid stale socket entries.
                while len(c.transcripts)>5: c.transcripts.pop(next(iter(c.transcripts)),None)
            with suppress(RuntimeError): await ws.close()

    return app
