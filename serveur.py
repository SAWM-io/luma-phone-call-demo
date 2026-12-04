"""Ligne vocale locale SAWM, une seule conversation active par Mac."""
import asyncio
import base64
import binascii
from contextlib import asynccontextmanager, closing, suppress
from dataclasses import dataclass, field
import logging
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from memoire import ConfirmationDefinitive, ErreurMemoire, Memoire
from modele import ErreurGeneration, Modele
from voix_luma import VoixLuma
from identite import CONTACT_EXEMPLE, identite_declaree, simple
from expression import Ton, hesitation, refus_net
import numpy as np
import experience_luma

HERE = Path(__file__).resolve().parent
DEFAULT_STATE = Path.home() / "Library/Application Support/SAWM/Appel local"
RESUME = "Retrouve le dernier échange sur la lampe Luma, les besoins exprimés, le budget et la question restée ouverte."
RECALL_WAIT_SECONDS = 2.5
LATE_RECALL_SECONDS = 15.0
MEMORY_WORDS = re.compile(r"\b(?:souvi\w*|rappell\w*|rappel|derniere? fois|preceden\w*|deja|repren\w*|on en etait|je (?:vous|t')?\s*avais dit|mon budget|ma preference)\b")
CONSEIL = re.compile(r"\b(?:comment|conseill\w*|sugger\w*|propos\w*|recommand\w*|idees?|choisir|j'hesite|j'aimerais|j'aurais besoin|je cherche|je prefere|qui (?:me |m')?(?:irait|conviendrait)|qu'en pensez-vous)\b")


class Ref(BaseModel):
    call_id: str = Field(min_length=1, max_length=80)


class Answer(Ref):
    consent: bool = False


class Interrupt(Ref):
    turn_id: str | None = Field(default=None, max_length=100)


class Turn(Ref):
    interruption: bool = False
    audio: str = Field(min_length=4, max_length=4_054_000)
    turn_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")


class Hangup(Ref):
    callback: bool = False


class Speech(BaseModel):
    ton: Ton = "chaleureux"
    text: str = Field(min_length=1, max_length=2200)


@dataclass
class Call:
    id: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    phase: str = "sonnerie"
    profile: str = ""
    contact: str = CONTACT_EXEMPLE
    reprise: bool = False
    needs_consent: bool = True
    consent: bool = False
    identity: str = "pending"
    name: str | None = None
    resume_due: bool = False
    resume_read: asyncio.Task | None = None
    voice_check: asyncio.Task | None = None
    read_subject: str = ""
    read_started: float = 0.0
    asked_name: bool = False
    asked_owner: bool = False
    confirmation_due: bool = False
    last_tone: Ton = "chaleureux"
    waiting_line: str | None = None
    turn_id: str | None = None
    recall_context: dict | None = None
    turns_since_recall: int = 0
    frozen: bool = False
    voiced_frames: int = 0
    sample: bytearray = field(default_factory=bytearray)
    current: list = field(default_factory=list)
    cache: dict = field(default_factory=dict)
    turns: dict = field(default_factory=dict)
    busy: asyncio.Lock = field(default_factory=asyncio.Lock)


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
            db.execute("CREATE TABLE IF NOT EXISTS lignes (poste TEXT PRIMARY KEY, contact TEXT NOT NULL, profil TEXT)")
            experience_luma.preparer(db)
            if not db.execute("SELECT 1 FROM lignes WHERE poste=?", (POSTE,)).fetchone():
                nom = (os.getenv("SAWM_APPEL_CONTACT") or "").strip() or CONTACT_EXEMPLE
                if len(nom) > 60 or not re.fullmatch(r"[^\W\d_]+(?:[ ’'\-][^\W\d_]+)*", nom):
                    raise ValueError("SAWM_APPEL_CONTACT doit contenir un prénom de 60 caractères au maximum.")
                db.execute("INSERT OR IGNORE INTO lignes(poste, contact) VALUES (?,?)", (POSTE, nom))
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
            db.execute("UPDATE turns SET sent=1 WHERE rowid=? AND profile=?", (row,profile))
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


def create_app(state_dir=None, memory=None, model=None):
    root = Path(state_dir or os.getenv("SAWM_APPEL_ETAT", DEFAULT_STATE))
    memory = memory if memory is not None else Memoire(root)
    model = model if model is not None else Modele()
    voice = VoixLuma()
    journal = Journal(root)
    call = None
    profile_lock = asyncio.Lock()
    wake_writer = asyncio.Event()
    avis_soumis = asyncio.Event()
    last_write_error = ""
    background_reads = set()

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
                    if not journal.run("SELECT 1 FROM turns WHERE sent=0 AND say!='' LIMIT 1"):
                        break
                    state = await memory.readiness()
                    profile = state.get("profile") if state.get("enrolled") else None
                    if not profile:
                        break
                    rows = journal.run("SELECT rowid,call_id,turn_id,heard,say FROM turns WHERE sent=0 AND say!='' AND profile=? ORDER BY rowid LIMIT 1", (profile,))
                    if not rows:
                        break
                    row, cid, tid, heard, say = rows[0]
                    try:
                        job = await memory.remember(heard, say, cid+"-"+tid)
                    except Exception:
                        last_write_error = "Écriture Basira en attente. Le tour est conservé sur ce Mac."
                        break
                    journal.submitted(row,profile,cid,tid,job)
                    avis_soumis.set()
                    last_write_error = ""

    async def appliquer_avis():
        while True:
            avis_soumis.clear()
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
                await asyncio.wait_for(avis_soumis.wait(), 3 if en_attente else 60)
            except TimeoutError:
                pass

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(writer())
        projection = asyncio.create_task(appliquer_avis())
        warm = asyncio.create_task(voice.prechauffer())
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
            await voice.close()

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
        return {"service":"sawm-appel-vocal-local","version":6}

    @app.get("/api/status")
    async def status():
        m, b = await asyncio.gather(model.readiness(), memory.readiness())
        return {"modele":m, "memoire":{"ok":b["ok"],"detail":last_write_error or b["detail"]},
                "enrolled":bool(b.get("enrolled")), "migration":bool(b.get("migration")),
                "needs_consent":not b.get("enrolled") or bool(b.get("migration")),
                "can_forget":bool(b.get("can_forget") or b.get("enrolled")),
                "voice_backend":b.get("voice_backend","remote"), "can_start":m["ok"] and b["ok"]}

    def active(cid):
        if not call or call.id != cid or call.phase == "termine":
            raise HTTPException(409, "Cet appel a pris fin.")
        return call

    def stop(c):
        if c:
            c.phase = "termine"
            c.profile = ""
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
    async def start():
        nonlocal call
        health = await status()
        if not health["can_start"]:
            raise HTTPException(503, "Un service est indisponible. Consultez les détails sur la page.")
        stop(call)
        call = Call(contact=journal.contact(),reprise=health["enrolled"] or health["migration"], needs_consent=health["needs_consent"])
        return {"call_id":call.id, "reprise":call.reprise, "enrolled":health["enrolled"],
                "needs_consent":call.needs_consent, "contact_name":call.contact, "poste":POSTE, "migration":health["migration"]}

    @app.post("/api/answer")
    async def answer(req: Answer):
        c = active(req.call_id)
        if c.needs_consent and not req.consent:
            raise HTTPException(403, "Votre accord est nécessaire pour enregistrer l’empreinte dans Basira.")
        c.consent = c.consent or req.consent
        if c.phase == "sonnerie":
            c.phase = "ecoute"
        return {"ok":True, "reprise":c.reprise, "ton":"chaleureux", "say":"" if c.reprise else
                f"Bonjour {c.contact}, c’est Luma, l’assistante IA. Vous avez une minute ?"}

    @app.get("/api/progress")
    async def progress(call_id: str):
        c = active(call_id)
        waiting = c.phase in ("rappel_memoire","inscription","identification","reponse") and c.waiting_line
        return {"phase":c.phase, "turn_id":c.turn_id,
                "attente":{"texte":c.waiting_line,"ton":"pensif"} if waiting else None}

    async def read_context(query):
        start = time.perf_counter()
        try:
            context = await memory.recall_context(query)
        except (ErreurMemoire, TimeoutError):
            return None, None
        return context, round((time.perf_counter()-start)*1000)

    async def resume_context(c, profile, query):
        def current():
            return (call is c and c.phase != "termine" and c.identity == "owner"
                    and c.profile == profile and c.resume_read is asyncio.current_task()
                    and time.monotonic()-c.read_started <= LATE_RECALL_SECONDS)
        # Keep the binding stable until an already dispatched SDK read ends, even
        # when the dialogue awaiting it was interrupted or the line was closed.
        async with profile_lock:
            if not current():
                return None, None
            result = await read_context(query)
            return result if current() else (None, None)

    def finished_read(task):
        background_reads.discard(task)
        if not task.cancelled():
            task.exception()

    async def retrieve(c, query, subject):
        c.phase = "rappel_memoire"
        profile = c.profile
        if c.resume_read is None:
            c.read_subject = subject
            c.read_started = time.monotonic()
            c.resume_read = asyncio.create_task(resume_context(c, profile, query))
            background_reads.add(c.resume_read)
            c.resume_read.add_done_callback(finished_read)
        try:
            result = await asyncio.wait_for(asyncio.shield(c.resume_read), RECALL_WAIT_SECONDS)
        except TimeoutError:
            result = None, None
        else:
            c.resume_read = None
        active(c.id)
        if not profile or c.identity != "owner" or c.profile != profile:
            raise HTTPException(409, "Le correspondant a changé.")
        return result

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
                accepted = await memory.identify(payload)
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
            c.identity = "owner"
            c.resume_due = c.reprise
            c.confirmation_due = added
        c.sample.clear()
        c.frozen = False
        c.voiced_frames = 0
        return bool(profile), added

    def guest(c, name):
        c.voice_check = None
        c.identity, c.name, c.profile = "guest", name, ""
        c.asked_name = not bool(name)
        c.frozen = False
        c.sample.clear()
        c.voiced_frames = 0
        c.current.clear()
        c.cache.clear()
        c.resume_due = False
        c.resume_read = None
        c.read_subject = ""
        c.recall_context = None
        c.turns_since_recall = 0
        c.last_tone = "chaleureux"
        if name:
            return f"Ah, je pensais avoir {c.contact} au téléphone. Bonjour {name} ! Moi, c’est Luma. Vous avez une minute ?"
        return f"Ah, je croyais parler à {c.contact} ! C’est Luma. À qui ai-je le plaisir de parler ?"

    def note(c, turn_id, heard, said):
        c.current.extend([{"role":"user","content":heard,"audience":"guest","turn":turn_id},
                          {"role":"assistant","content":said,"audience":"guest","turn":turn_id}])
        c.current[:] = c.current[-20:]

    async def dialogue(c, req):
        data = pcm(req.audio, 3200)
        heard = (await model.transcribe(data)).strip()
        active(c.id)
        clip, voiced = useful_speech(data) if c.identity == "pending" else (b"",0)
        brief_pickup = not heard and c.identity=="pending" and not c.current and 4 <= voiced < 55
        if not heard and not brief_pickup:
            raise HTTPException(422, "Je n’ai pas entendu. Vous pouvez reprendre ?")
        claim = identite_declaree(heard, c.contact, reponse_prenom=c.identity=="guest" and c.asked_name)
        ms, added, say = None, False, ""
        avis, preuves = None, ()
        ton = "chaleureux"
        if c.identity != "guest" and (claim["decision"]=="autre" or
              (c.asked_owner and re.fullmatch(r"non[\s.!?,]*",heard,re.I))):
            say = guest(c, claim["prenom"])
        elif c.identity == "guest":
            if c.reprise and claim["decision"] == "meme" and (c.asked_name or re.search(r"(?:je m'appelle|ici |moi c.est|c.est (?:bien )?moi)",heard,re.I)):
                # A verbal claim merely restarts verification. No access to the contact's history yet.
                c.identity, c.name, c.asked_name = "pending", None, False
                c.current.clear()
                c.cache.clear()
            elif claim["prenom"]:
                c.name, c.asked_name = claim["prenom"], False
        c.waiting_line = hesitation(heard, c.last_tone, c.waiting_line)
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
                except ErreurMemoire as exc:
                    if "nouvelle prise" in str(exc):
                        c.frozen=False
                        c.sample.clear()
                        c.voiced_frames=0
                    raise
                if not accepted:
                    say = guest(c, claim["prenom"] if claim["decision"]=="autre" else None)
            elif len(c.sample)>=MAX_SAMPLE:
                c.sample.clear()
                c.voiced_frames=0

        if c.identity == "owner":
            # Pending turns carry only this live caller's words and generic sales replies.
            for i in range(0,len(c.current)-1,2):
                a,b = c.current[i:i+2]
                if a["content"]:
                    journal.save(c.profile,c.id,a["turn"],a["content"],b["content"])
            if c.current:
                wake_writer.set()
            c.current.clear()
            history = journal.history(c.profile)
            journal.save(c.profile,c.id,req.turn_id,heard)
            words = simple(heard)
            previous_words = next((turn["content"] for turn in reversed(history) if turn["role"]=="user"), "")
            # A request for advice can benefit from a prior episode even without "do you remember".
            # A recent result supplies context for follow-ups; explicit requests always refresh it.
            refresh_advice = not added and CONSEIL.search(words) and previous_words and (
                c.recall_context is None or c.turns_since_recall >= 2)
            declined = refus_net(heard)
            resume = c.resume_due and not declined
            memory_request = MEMORY_WORDS.search(words)
            if c.resume_read and (time.monotonic()-c.read_started > LATE_RECALL_SECONDS or c.turns_since_recall >= 4):
                c.resume_read = None
            if memory_request and c.resume_read and c.resume_read.done() and c.resume_read.result()[0] is None:
                c.resume_read = None
            failed_read = False
            if declined:
                c.resume_read = None
            elif resume or memory_request or refresh_advice:
                query = RESUME+" "+heard if resume else heard
                if refresh_advice and not resume and not memory_request:
                    query = f"{heard}\nContexte de la demande : {previous_words[:300]}"
                if not resume and c.read_subject != words:
                    c.resume_read = None
                context, ms = await retrieve(c, query, words)
                failed_read = context is None
                c.recall_context = context or {}
                c.turns_since_recall = 0
            elif c.resume_read and c.resume_read.done():
                context, ms = c.resume_read.result()
                c.resume_read = None
                failed_read = context is None
                c.recall_context = context or {}
                c.turns_since_recall = 0
            elif c.resume_read:
                failed_read = True
            c.resume_due = False
            context = (c.recall_context or {}) if c.turns_since_recall < 4 else {}
            c.phase = "reponse"
            if ms is not None and context.get("sources"):
                c.waiting_line = hesitation(heard, c.last_tone, None, souvenir_retrouve=True)
            if failed_read and memory_request:
                say, ton = "Vous pouvez me redire le point qui compte pour vous ?", "pose"
            else:
                if failed_read:
                    history, context, resume = [], {}, False
                experience = None if failed_read else experience_luma.contexte(
                    journal.file,c.profile,c.id,req.turn_id,heard,context.get("sources",[]))
                rep = await model.expression(history, heard, context.get("extraits",[]), resume,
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
                say = (f"Allô, c’est Luma, je vous rappelle. Je parle bien à {c.contact} ?" if c.reprise else
                       f"Bonjour, c’est Luma, l’assistante IA pour la lampe de bureau. Je parle bien à {c.contact} ?")
                c.asked_owner = True
            elif not say and c.identity=="pending" and c.asked_owner and re.fullmatch(r"(?:oui|oui c.est moi|c.est moi|oui tout à fait)[.!?,\s]*",heard,re.I):
                c.asked_owner=False
                say = ("Je vous écoute, vous alliez me dire quelque chose ?" if c.reprise else
                       "Enchantée ! Dites-moi, où aimeriez-vous utiliser cette lampe ?")
            else:
                c.asked_owner = False
            if not say:
                c.phase = "reponse"
                rep = await model.expression(c.current, heard, [], False, name=c.name,
                                             guest=True, interruption=req.interruption,
                                             ton_precedent=c.last_tone)
                say, ton = rep.texte, rep.ton
            active(c.id)
            note(c,req.turn_id,heard,say)
        c.last_tone = ton
        return {"heard":heard,"say":say,"ton":ton,"identity":c.identity,"enrolled_now":added,"recall_ms":ms}

    @app.post("/api/dialogue")
    async def talk(req: Turn):
        c = active(req.call_id)
        if c.phase=="sonnerie":
            raise HTTPException(409,"Décrochez avant de parler.")
        async def run():
            async with c.busy:
                active(c.id)
                if req.turn_id in c.cache:
                    return c.cache[req.turn_id]
                c.turn_id=req.turn_id
                c.phase="transcription"
                debut = time.monotonic()
                try:
                    result = await dialogue(c,req)
                    c.cache[req.turn_id]=result
                    if len(c.cache)>30:
                        c.cache.pop(next(iter(c.cache)))
                    return result
                except (ErreurGeneration, ErreurMemoire, asyncio.CancelledError) as exc:
                    logging.getLogger("uvicorn.error").warning(
                        "Appel local %s phase=%s issue=%s duree_ms=%d",
                        time.strftime("%Y-%m-%d %H:%M:%S"), c.phase, type(exc).__name__,
                        round((time.monotonic()-debut)*1000),
                    )
                    raise
                finally:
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
        if req.turn_id and (task := c.turns.get(req.turn_id)):
            task.cancel()
        return {"ok":True}

    @app.post("/api/voice")
    @app.post("/api/turn")
    async def retired():
        raise HTTPException(410,"Rechargez le téléphone pour utiliser le consentement et le dialogue de cette version.")

    @app.post("/api/hangup")
    async def hangup(req: Hangup):
        if call and call.id == req.call_id:
            stop(call)
        return {"ok":True,"callback":req.callback}

    @app.post("/api/forget")
    async def forget():
        nonlocal call
        stop(call)
        call = None
        async with profile_lock:
            await memory.forget()
            journal.forget()
        return {"ok":True}

    @app.post("/api/say")
    async def say(req: Speech):
        return Response(await voice.synthese(req.text, req.ton),media_type="audio/wav")

    return app
