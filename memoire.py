"""Adaptateur serveur Basira pour une démonstration vocale individuelle."""
import asyncio
from contextlib import contextmanager
import fcntl
from functools import lru_cache
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import uuid
import httpx
from datetime import datetime, time as datetime_time, timedelta
from zoneinfo import ZoneInfo
from temps_reel import MemoryRouter
from contexte_appel import historical_request

SDK_SHA = "2a49eb7c2af6a4e47ff29ba22a7f1bc48364f389209f1b983a02cce5bef30162"
KIT = Path("output/basira-rapide-20261204/deploiement-mini-gh-r1/site/basira_client.py")
ENTITY = re.compile(r"ent_[0-9a-f]{32}")
JOB = re.compile(r"job_[0-9a-f]{32}")
EVIDENCE = re.compile(r"ev_[0-9a-f]{32}")
RECALL_LIMIT = 10


class ErreurMemoire(RuntimeError):
    """Message affichable, sans corps HTTP, jeton, extrait ni identifiant."""


class ConfirmationDefinitive(ErreurMemoire):
    """Ce reçu ne pourra pas confirmer le dépôt de ce profil."""


def _indices_preuve(row):
    indices = {}
    for field, label in (("score", "pertinence"), ("confidence", "confiance_assertion")):
        value = row.get(field)
        if type(value) in (int, float) and 0 <= value <= 1:
            indices[label] = value
    status = row.get("status")
    if status in ("observed", "reported", "inferred", "indeterminate"):
        indices["statut"] = status
    if type(row.get("corroborated")) is bool:
        indices["corroboree"] = row["corroborated"]
    count = row.get("independent_provenances")
    if type(count) is int and 0 <= count <= 1_000_000:
        indices["provenances_independantes"] = count
    return indices


def _contexte_rappel(result, space, entity, *, limit=RECALL_LIMIT):
    if (not isinstance(result, dict) or result.get("schema") not in ("basira-evidence/v1","basira-tsst-evidence/v1")
            or result.get("memory_space_id") != space or result.get("entity_id") != entity):
        raise ErreurMemoire("Basira n’a pas confirmé le périmètre du rappel.")
    rows = result.get("evidence")
    if not isinstance(rows, list) or len(rows) > limit:
        raise ErreurMemoire("Basira a renvoyé une réponse de rappel incomplète.")
    excerpts, proofs, sources, claims, seen = [], [], [], {}, {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("entity_id", entity) != entity or row.get("memory_space_id", space) != space:
            raise ErreurMemoire("Basira n’a pas confirmé le périmètre du rappel.")
        excerpt = row.get("excerpt")
        if not isinstance(excerpt, str) or not excerpt.strip():
            continue
        identity = row.get("evidence_id")
        valid_id = isinstance(identity, str) and EVIDENCE.fullmatch(identity)
        text = excerpt.strip()[:1600]
        when=row.get('event_time') or row.get('knowledge_time')
        if isinstance(when,(str,int,float)):
            text='[Épisode : '+str(when)[:50]+'] '+text
        if valid_id:
            signature = (excerpt, row.get("integrity_verified") is True)
            if identity in seen:
                if seen[identity] != signature:
                    raise ErreurMemoire("Basira a renvoyé deux preuves contradictoires sous la même référence.")
                continue
            seen[identity] = signature
        if not valid_id or row.get("integrity_verified") is not True:
            continue
        excerpts.append(text)
        sources.append({"id": identity, "texte": text, **({'event_time':when} if when is not None else {})})
        pos = len(excerpts)
        fields = _indices_preuve(row)
        if fields:
            proofs.append({"extrait": pos, **fields})
        # A shared declared key is observable. The public source reference only
        # hashes status, page and section, so equality cannot identify a source.
        claim = row.get("claim_key")
        revision = row.get("revision")
        if isinstance(claim, str) and 1 <= len(claim) <= 128 and claim.strip() and type(revision) is int and revision > 0:
            claims.setdefault(claim, []).append(pos)
    indices = {}
    if proofs:
        indices["preuves"] = proofs
    links = [{"type": "meme_cle_assertion", "extraits": positions}
             for positions in claims.values() if len(positions) > 1]
    if links:
        indices["liens"] = links
    return {"extraits": excerpts, "indices": indices, "sources": sources}


def _job_status(receipt, job, space, entity):
    if (not isinstance(receipt, dict) or receipt.get("job_id") != job or receipt.get("entity_id") != entity
            or receipt.get("memory_space_id", space) != space):
        raise ConfirmationDefinitive("Basira n’a pas confirmé le périmètre du dépôt.")
    status = receipt.get("status")
    if status == "dead_letter":
        raise ConfirmationDefinitive("Basira a signalé l’échec définitif du dépôt.")
    if status not in ("pending", "processing", "completed"):
        raise ErreurMemoire("Basira a renvoyé un statut de dépôt inconnu.")
    return status


@lru_cache(maxsize=1)
def _sdk():
    here = Path(__file__).resolve().parent
    options = [here / "basira_client.py", Path.cwd() / KIT, *[d / KIT for d in here.parents],
               Path.home() / "Documents/3xai" / KIT]
    if os.environ.get("SAWM_BASIRA_SDK"):
        options = [Path(os.environ["SAWM_BASIRA_SDK"]).expanduser()]
    for file in options:
        if file.is_file() and hashlib.sha256(file.read_bytes()).hexdigest() == SDK_SHA:
            spec = importlib.util.spec_from_file_location("sawm_basira_sdk_121", file)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            return module
    raise ErreurMemoire("SDK vocal Basira 1.2.1 introuvable ou empreinte différente.")


def _config():
    explicit = os.getenv("SAWM_BASIRA_CONFIG")
    file = Path(explicit or "~/.config/longmemeval/basira.json").expanduser()
    cfg = {}
    if explicit or (file.is_file() and not os.getenv("SAWM_BASIRA_SPACE_ID")):
        if not file.is_file() or file.stat().st_mode & 0o077:
            raise ErreurMemoire("Le fichier de configuration Basira doit exister et être privé (mode 0600).")
        try:
            cfg = json.loads(file.read_bytes())
        except (OSError, ValueError):
            raise ErreurMemoire("Le fichier de configuration Basira est illisible.") from None
    if not isinstance(cfg, dict):
        raise ErreurMemoire("Configuration Basira invalide.")
    space = os.getenv("SAWM_BASIRA_SPACE_ID") or cfg.get("space_id")
    shared = os.getenv("SAWM_BASIRA_API_KEY") or cfg.get("api_key")
    read = os.getenv("SAWM_BASIRA_READ_KEY") or cfg.get("read_key") or shared
    write = os.getenv("SAWM_BASIRA_WRITE_KEY") or cfg.get("write_key") or shared
    if not all(isinstance(v, str) and v.strip() for v in (space, read, write)):
        raise ErreurMemoire("Configurer l’espace et la clé de service Basira, ou les deux clés de lecture et d’écriture.")
    return space, read, write


@lru_cache(maxsize=1)
def _transport():
    # The official SDK accepts a shared HTTPX pool; each SDK wrapper retains its own credentials.
    return httpx.Client(limits=httpx.Limits(max_connections=8,max_keepalive_connections=4,keepalive_expiry=40))


def close_transport():
    if _transport.cache_info().currsize:
        _transport().close();_transport.cache_clear()


@contextmanager
def _client(space, key):
    instance = _sdk().BasiraClient(space, key, http_client=_transport())
    try:
        yield instance
    finally:
        instance.close()


def _backend(state):
    if state and state["phase"] != "retired":
        # The initial format only had remote templates.
        name = state.get("voice_backend", "remote")
    else:
        name = "remote"
    if name not in ("local", "remote"):
        raise ErreurMemoire("Le moteur vocal choisi est inconnu.")
    return name


def _voice(root, state):
    try:
        from voix_locale import VoixLocale
    except ImportError:
        raise ErreurMemoire("Le moteur vocal local est indisponible.") from None
    return VoixLocale(root / "voix" / (state["run"] if state and "run" in state else "verification"))


def _audio(pcm):
    if not isinstance(pcm, bytes) or len(pcm) % 2 or not 96000 <= len(pcm) <= 960000:
        raise ErreurMemoire("Enregistrer de 3 à 30 secondes de PCM mono 16 bits à 16 kHz.")


def _safe_error(exc):
    if isinstance(exc, ErreurMemoire):
        return exc
    if type(exc).__name__ == "SignalInsuffisant":
        return ErreurMemoire("Le signal vocal est insuffisant. Réessayer avec une nouvelle prise, dans le calme.")
    if type(exc).__name__ == "MoteurIndisponible":
        return ErreurMemoire("Le moteur vocal local est indisponible.")
    if getattr(exc, "code", "") == "voice_engine_unavailable":
        return ErreurMemoire("Le moteur vocal distant de Basira est indisponible.")
    status = getattr(exc, "status", None)
    if status == 403:
        return ErreurMemoire("Accès Basira refusé. Vérifier les droits de la clé et de l’entité (ACL v2).")
    if status == 401:
        return ErreurMemoire("La clé de service Basira a été refusée.")
    if status == 402:
        return ErreurMemoire("Le compte Basira ne dispose pas de crédits suffisants.")
    if status == 422 and getattr(exc, "code", "") == "voice_audio_unusable":
        return ErreurMemoire("Le signal vocal est insuffisant. Réessayer avec une nouvelle prise, dans le calme.")
    if status == 422:
        return ErreurMemoire("Basira a refusé le format de la demande ou le signal vocal.")
    if isinstance(exc, TimeoutError):
        return ErreurMemoire("Délai Basira dépassé. Le traitement peut être encore en cours.")
    return ErreurMemoire("Opération Basira indisponible" + (f" (HTTP {status})." if isinstance(status, int) else "."))


class Memoire:
    """Une entité dédiée par profil local. L'appelant vérifie la session avant recall/remember."""
    def __init__(self, state_dir: Path):
        self.root = Path(state_dir) / "basira"
        self.file = self.root / "profil.json"

    def _read(self):
        if not self.file.is_file():
            return None
        state = json.loads(self.file.read_bytes())
        if not isinstance(state, dict) or state.get("version") != 1:
            raise ErreurMemoire("Le profil de mémoire est illisible.")
        if state.get("phase") not in {"creating", "enrolling", "active", "forgetting", "retired"}:
            raise ErreurMemoire("Phase du profil de mémoire inconnue.")
        if state["phase"] != "retired" and not re.fullmatch(r"[0-9a-f]{32}", str(state.get("run", ""))):
            raise ErreurMemoire("L’identifiant du profil vocal est invalide.")
        return state

    def _save(self, state):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.root, delete=False) as buf:
            tmp = Path(buf.name)
            try:
                json.dump(state, buf, separators=(",", ":"))
                buf.flush()
                os.fsync(buf.fileno())
                os.replace(tmp, self.file)
            finally:
                tmp.unlink(missing_ok=True)
        fd = os.open(self.root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _run(self, method, *args):
        try:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Atomic profile files provide a stable read snapshot. A cloud write can hold
            # the mutation lock for seconds; read-only audio tasks must not wait for it.
            if method in ('identify','recall'):
                snapshot=self._read()
                if not snapshot or not snapshot.get('cleanup_local'):
                    space,read,_write=_config()
                    binding=hashlib.sha256(space.encode()).hexdigest()
                    if snapshot and snapshot['space']!=binding:
                        raise ErreurMemoire('Ce profil appartient à un autre espace Basira.')
                    before=(snapshot.get('run'),snapshot.get('entity'),snapshot.get('phase')) if snapshot else None
                    with _client(space,read) as client:
                        result=getattr(self,'_'+method)(client,snapshot,binding,*args)
                    after=self._read()
                    current=(after.get('run'),after.get('entity'),after.get('phase')) if after else None
                    if before!=current:
                        raise ErreurMemoire('Le profil a changé pendant la lecture. Résultat écarté.')
                    return result
            fd = os.open(self.root / "operation.lock", os.O_RDWR | os.O_CREAT, 0o600)
            with os.fdopen(fd, "r+") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                state = self._read()
                voice = _backend(state)
                if method == "forget" and voice == "local" and not state.get("migration_key"):
                    return self._forget(None, state, None)
                if method == "identify" and voice == "local":
                    return False
                space, read, write = _config()
                binding = hashlib.sha256(space.encode()).hexdigest()
                if state and state["space"] != binding:
                    raise ErreurMemoire("Ce profil appartient à un autre espace Basira.")
                key = read if method in ("identify", "recall") else write
                if method in ("recall", "identify"):
                    if method == "identify" and state and state.get("cleanup_local"):
                        self._clear_local(state)
                    before = (state.get("run"), state.get("entity"), state.get("phase")) if state else None
                    fcntl.flock(lock, fcntl.LOCK_UN)
                    with _client(space, key) as client:
                        result = getattr(self, "_" + method)(client, state, binding, *args)
                    after = self._read()
                    current = (after.get("run"), after.get("entity"), after.get("phase")) if after else None
                    if before != current:
                        raise ErreurMemoire("Le profil a changé pendant la lecture. Résultat écarté.")
                    return result
                with _client(space, key) as client:
                    return getattr(self, "_" + method)(client, state, binding, *args)
        except Exception as exc:
            raise _safe_error(exc) from None

    async def readiness(self):
        def check():
            can_forget = False
            backend = "remote"
            migration = False
            try:
                state = self._read()
                can_forget = bool(state and state["phase"] != "retired")
                backend = _backend(state)
                migration = backend == "local" and state["phase"] != "forgetting"
                space, read, write = _config()
                with _client(space, read), _client(space, write):
                    if state and state["space"] != hashlib.sha256(space.encode()).hexdigest():
                        raise ErreurMemoire("Ce profil appartient à un autre espace Basira.")
                active = bool(state and state.get("phase") == "active" and backend == "remote")
                if migration:
                    voice = _voice(self.root, state)
                    if not voice.ready() or not voice.enrolled():
                        raise ErreurMemoire("L’ancien profil vocal local est illisible. Retirez-le avant une nouvelle inscription.")
                return {"ok": True, "enrolled": active, "can_forget": can_forget, "voice_backend": backend,
                        "migration": migration, "profile": state["run"] if active else None,
                        "detail": "Cette empreinte est sur ce Mac. Votre accord est nécessaire pour l’inscrire dans Basira."
                                  if migration else "Voix gérée par Basira."}
            except Exception as exc:
                return {"ok": False, "enrolled": False, "can_forget": can_forget, "voice_backend": backend,
                        "migration": migration, "profile": None, "detail": str(_safe_error(exc))}
        return await asyncio.to_thread(check)

    async def enroll(self, pcm: bytes) -> None:
        _audio(pcm)
        await asyncio.to_thread(self._run, "enroll", pcm)

    def _ensure_entity(self, client, state):
        if not state.get("entity"):
            run = state["run"]
            receipt = client.create_entity("personnage", "Appel SAWM " + run, idempotency_key="sawm-personne-" + run)
            entity = receipt.get("entity_id")
            if not isinstance(entity, str) or not ENTITY.fullmatch(entity):
                raise ErreurMemoire("Basira n’a pas confirmé la création de l’entité.")
            state["entity"] = entity
            self._save(state)

    def _publish_voice(self, client, state, pcm, key):
        receipt = client.voice_enroll(state["entity"], pcm, audio_format="pcm_s16le",
                                      sample_rate_hz=16000, idempotency_key=key)
        samples = (receipt.get("voiceprint") or {}).get("samples")
        if receipt.get("entity_id") != state["entity"] or type(samples) is not int or samples < 1:
            raise ErreurMemoire("Basira n’a pas confirmé l’enregistrement de la voix.")

    @staticmethod
    def _sample(state, pcm):
        return hmac.new(bytes.fromhex(state["run"]), pcm, hashlib.sha256).hexdigest()

    @staticmethod
    def _invalid_audio(exc):
        return getattr(exc, "status", None) == 422 and getattr(exc, "code", "") in {"voice_audio_unusable","invalid_voice_request"}

    def _enroll(self, client, state, binding, pcm):
        if _backend(state) == "local":
            raise ErreurMemoire("Confirmer la migration de l’ancien profil avant l’inscription dans Basira.")
        if not state or state["phase"] == "retired":
            state = {"version": 1, "voice_backend": "remote", "run": uuid.uuid4().hex, "space": binding,
                     "phase": "creating", "pending": {}}
            self._save(state)
        if state["phase"] == "forgetting":
            raise ErreurMemoire("Terminer l’oubli en cours avant un nouvel enregistrement.")
        sample = self._sample(state, pcm)
        if state.get("sample") and not hmac.compare_digest(state["sample"], sample):
            raise ErreurMemoire("Un extrait est déjà lié à ce profil. Oublier ce profil pour en créer un autre.")
        if state["phase"] == "active":
            return
        self._ensure_entity(client, state)
        if "enroll_key" not in state:
            # Recover the exact key used by older incomplete remote profiles.
            state["enroll_key"] = "sawm-voix-" + (state["run"] if state["phase"] == "enrolling" else sample)
        state.update(phase="enrolling", sample=sample)
        self._save(state)
        try:
            self._publish_voice(client, state, pcm, state["enroll_key"])
        except Exception as exc:
            if self._invalid_audio(exc):
                state.pop("sample")
                state.pop("enroll_key")
                state["phase"] = "creating"
                self._save(state)
            raise
        state["phase"] = "active"
        self._save(state)

    async def bind_voice(self, pcm: bytes) -> bool:
        """Migrate an earlier local-only template after explicit consent from the calling UI."""
        _audio(pcm)
        return await asyncio.to_thread(self._run, "bind_voice", pcm)

    def _bind_voice(self, client, state, binding, pcm):
        if not state or state["phase"] in ("retired", "forgetting") or _backend(state) != "local":
            raise ErreurMemoire("Aucune migration de voix locale n’est en attente.")
        voice = _voice(self.root, state)
        if not voice.enrolled() or not voice.identify(pcm):
            return False
        sample = self._sample(state, pcm)
        if state.get("migration_sample") and not hmac.compare_digest(state["migration_sample"], sample):
            raise ErreurMemoire("La demande précédente peut encore aboutir. Reprendre avec le même extrait ou retirer l’empreinte.")
        self._ensure_entity(client, state)
        state["migration_sample"] = sample
        state["migration_key"] = "sawm-migration-" + sample
        self._save(state)
        try:
            self._publish_voice(client, state, pcm, state["migration_key"])
        except Exception as exc:
            if self._invalid_audio(exc):
                del state["migration_sample"], state["migration_key"]
                self._save(state)
            raise
        # Publish remote authority first. A crash cannot strand an entity or enroll twice.
        state.update(phase="active", voice_backend="remote", cleanup_local=True, sample=sample)
        state["enroll_key"] = state.pop("migration_key")
        state.pop("migration_sample", None)
        self._save(state)
        self._clear_local(state)
        return True

    def _clear_local(self, state):
        voice = _voice(self.root, state)
        voice.forget()
        if voice.enrolled():
            raise ErreurMemoire("Le retrait de l’ancienne empreinte locale reste à confirmer.")
        state.pop("cleanup_local", None)
        self._save(state)

    async def identify(self, pcm: bytes) -> bool:
        _audio(pcm)
        return await asyncio.to_thread(self._run, "identify", pcm)

    async def identify_detail(self, pcm: bytes) -> dict:
        _audio(pcm)
        return await asyncio.to_thread(self._run,'identify',pcm,True)

    def _identify(self, client, state, binding, pcm, details=False):
        if not state or state["phase"] != "active":
            return {'accepted':False,'decision':'unknown','score':None} if details else False
        if _backend(state) != "remote":
            return {'accepted':False,'decision':'unknown','score':None} if details else False
        if state.get("cleanup_local"):
            self._clear_local(state)
        result = client.voice_identify(pcm, [state["entity"]], channel="wideband",
                                       audio_format="pcm_s16le", sample_rate_hz=16000)
        accepted=result.get('decision')=='match' and result.get('entity_id')==state['entity']
        if details:
            score=result.get('score')
            return {'accepted':accepted,'decision':'match' if accepted else 'unknown',
                    'score':score if type(score) in (float,int) and -1<=score<=1 else None}
        return accepted

    def _require_active(self, state):
        if not state or state["phase"] != "active" or _backend(state) != "remote":
            raise ErreurMemoire("Enregistrer la voix dans Basira avant d’utiliser sa mémoire.")

    async def recall(self, query: str) -> list[str]:
        return (await self.recall_context(query))["extraits"]

    async def recall_context(self, query: str) -> dict:
        """Rappel de l’entité active. Les positions des indices commencent à un."""
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 8192:
            raise ErreurMemoire("La recherche doit comporter de 1 à 8 192 caractères.")
        return await asyncio.to_thread(self._run, "recall", query.strip())

    def _recall(self, client, state, binding, query):
        self._require_active(state)
        entity = state.get("entity")
        if not isinstance(entity, str) or not ENTITY.fullmatch(entity):
            raise ErreurMemoire("Le profil de mémoire ne contient aucune entité valide.")
        # Pending deposits are observed by the outbox worker, never awaited on the audio path.
        # The local journal supplies the latest turns while Cloud ingestion catches up.
        resuming=query.startswith('[REPRISE_APPEL]')
        query=query.removeprefix('[REPRISE_APPEL]').strip()
        request=query.split('Demande :',1)[-1]
        history_query=resuming or MemoryRouter.explicit(request) or historical_request(request)
        historical=re.search(r"\b(?:au|avant|flashback|savait le)\s+(20\d{2}-\d{2}-\d{2})\b",query,re.I)
        cutoff=None
        if historical:
            try:
                day=datetime.strptime(historical[1],'%Y-%m-%d').date()
                cutoff=int(datetime.combine(day,datetime_time.max,ZoneInfo(os.getenv('LUMA_TIMEZONE','Europe/Paris'))).timestamp()*1000)
            except ValueError: raise ErreurMemoire('Date historique invalide.') from None
        depth=320 if history_query else 80
        if cutoff is not None:
            result=client.flashback(query,entity_id=entity,limit=RECALL_LIMIT,as_of_knowledge_time_ms=cutoff)
        elif history_query:
            # Native ranked history, without the ten-item TSST cap. Each page stays scoped.
            result=client.recall_deep(query,entity_id=entity,depth=depth,max_pages=3)
        elif os.getenv("LUMA_RECALL_MODE","tsst") == "tsst":
            result = client.recall_tsst(query, entity_id=entity, limit=RECALL_LIMIT, timeout=2.3)
        else:
            result = client.recall(query, entity_id=entity, limit=RECALL_LIMIT)
        # Select a compact set after validating the entire native response, never before.
        cap=depth if cutoff is None and history_query else RECALL_LIMIT
        context=_contexte_rappel(result,client.space_id,entity,limit=cap)
        if cap>RECALL_LIMIT:
            terms=set() if resuming else set(MemoryRouter.terms(query.split(' — ',1)[0]))
            def rank(source):
                words=set(MemoryRouter.terms(source['texte']))
                return (len(terms & words),len(source['texte']))
            selected=sorted([s for s in context['sources'] if rank(s)[0]>0],key=rank,reverse=True)[:16] if terms else sorted(context['sources'],key=lambda s:str(s.get('event_time','')),reverse=True)[:16]
            context['sources']=selected
            context['extraits']=[s['texte'] for s in selected]
            context['indices']={'couverture':{'examined':len(result.get('evidence',[])),
                'selected':len(selected),'topic_terms':list(terms),'has_more':bool(result.get('has_more') or result.get('beyond_depth'))}}

        if cutoff is not None:
            context['indices']['historique']={'as_of_knowledge_time_ms':cutoff,'timezone':os.getenv('LUMA_TIMEZONE','Europe/Paris')}
        return context

    async def remember(self, user: str, assistant: str, turn_id: str) -> str:
        if not all(isinstance(x, str) and x.strip() for x in (user, turn_id)) or not isinstance(assistant,str):
            raise ErreurMemoire("Le tour doit avoir un identifiant, une question et une réponse.")
        return await asyncio.to_thread(self._run, "remember", user, assistant, turn_id)

    def _remember(self, client, state, binding, user, assistant, turn_id):
        self._require_active(state)
        entity = state.get("entity")
        if not isinstance(entity, str) or not ENTITY.fullmatch(entity):
            raise ErreurMemoire("Le profil de mémoire ne contient aucune entité valide.")
        turn = "appel-" + hmac.new(bytes.fromhex(state["run"]), turn_id.encode(), hashlib.sha256).hexdigest()
        if assistant:
            result = client.remember_turn(entity, turn_id=turn, user_message=user, assistant_message=assistant,
                                          track_relations=False)
        else:
            result = client.remember(entity,user,event_id=turn+':user',kind='message',role='user')
        job = result.get("job_id")
        if not isinstance(job, str) or not JOB.fullmatch(job):
            raise ErreurMemoire("Basira n’a pas confirmé la réception de ce tour.")
        _job_status(result, job, client.space_id, entity)
        state["pending"][turn] = job
        self._save(state)
        return job

    async def confirm_job(self, job: str, *, profile: str) -> bool:
        """Sonde le reçu une fois avec la clé de lecture ; le worker décide de la prochaine tentative."""
        if not isinstance(job, str) or not JOB.fullmatch(job):
            raise ConfirmationDefinitive("La référence du dépôt est invalide.")
        return await asyncio.to_thread(self._confirm_job, job, profile)

    def _job_owner(self, state, profile, binding):
        if not state or state.get("phase") in ("retired", "forgetting") or state.get("run") != profile:
            raise ConfirmationDefinitive("Le dépôt appartient à un profil retiré ou remplacé.")
        self._require_active(state)
        entity = state.get("entity")
        if state["space"] != binding or not isinstance(entity, str) or not ENTITY.fullmatch(entity):
            raise ConfirmationDefinitive("Ce dépôt ne correspond pas au profil actif.")
        return entity

    def _confirm_job(self, job, profile):
        try:
            space, read, _ = _config()
            binding = hashlib.sha256(space.encode()).hexdigest()
            entity = self._job_owner(self._read(), profile, binding)
            with _client(space, read) as client:
                client.max_retries = 0
                receipt = client.job(job)
            state = self._read()
            if self._job_owner(state, profile, binding) != entity:
                raise ConfirmationDefinitive("Le profil a changé pendant la lecture du reçu.")
            completed = _job_status(receipt, job, space, entity) == "completed"
            if completed and job in state["pending"].values():
                self._clear_confirmed_job(job, profile, binding)
            return completed
        except Exception as exc:
            if getattr(exc, "status", None) in (404, 410) or getattr(exc, "code", None) == "job_not_found":
                raise ConfirmationDefinitive("Le reçu de dépôt a expiré ou est introuvable.") from None
            raise _safe_error(exc) from None

    def _clear_confirmed_job(self, job, profile, binding):
        # A concurrent enrollment or read owns its normal lock. It can drain
        # pending itself; confirming a receipt must never delay a conversation.
        with (self.root / "operation.lock").open("r+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            state = self._read()
            self._job_owner(state, profile, binding)
            pending = {turn: key for turn, key in state["pending"].items() if key != job}
            if len(pending) != len(state["pending"]):
                state["pending"] = pending
                self._save(state)

    async def forget(self) -> None:
        await asyncio.to_thread(self._run, "forget")

    def _forget(self, client, state, binding):
        if not state or state["phase"] == "retired":
            return
        state["phase"] = "forgetting"
        self._save(state)
        entity = state.get("entity")
        if entity and (_backend(state) == "remote" or state.get("migration_key")):
            result = client.voice_forget(entity)
            if result.get("entity_id") != entity or not isinstance((result.get("voiceprint") or {}).get("deleted"), bool):
                raise ErreurMemoire("Basira n’a pas confirmé le retrait de l’empreinte.")
        if _backend(state) == "local" or state.get("cleanup_local"):
            self._clear_local(state)
        self._save({"version": 1, "phase": "retired", "space": state["space"]})
