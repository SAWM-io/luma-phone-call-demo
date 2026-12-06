"""Call-scoped orchestration primitives. No provider keys or raw audio in telemetry."""
import asyncio
from collections import defaultdict, deque
from contextvars import ContextVar
import json
import re
import time
import os

def setting(name,default,lo=.1,hi=60):
    try: value=float(os.getenv(name,str(default)))
    except ValueError: value=default
    return max(lo,min(hi,value))

# A context variable keeps provider events attached to their own turn across tasks.
EMIT = ContextVar('luma_events', default=None)
EXTERNAL = ContextVar('luma_sources', default=())
SPEAKER = ContextVar('luma_speaker', default={})
CALL_CONTEXT = ContextVar('luma_call_context', default=())
CALL_THREADS = ContextVar('luma_call_threads', default=())
CALL_EVIDENCE = ContextVar('luma_shared_call_evidence', default=())
CALL_DOSSIERS = ContextVar('luma_call_dossiers', default={})
CALL_LANGUAGE = ContextVar('luma_call_language', default='fr')

def emit(kind, **data):
    sink = EMIT.get()
    if sink:
        sink(kind, data)

class Supervision:
    def __init__(self):
        self.events = deque(maxlen=240)
        self.samples = defaultdict(lambda: deque(maxlen=500))
        self.sequence = 0
        self.usage = {'prompt_tokens': 0, 'completion_tokens': 0, 'requests': 0}

    def event(self, kind, **data):
        self.sequence += 1
        row = dict(seq=self.sequence, type=kind, at_ms=round(time.time()*1000), **data)
        self.events.append(row)
        return row

    def measure(self, name, ms):
        if isinstance(ms, (int,float)) and 0 <= ms < 300000:
            self.samples[name].append(round(ms,1))

    def snapshot(self):
        def stats(values):
            v=sorted(values)
            def p(q): return v[min(len(v)-1, max(0, __import__('math').ceil(len(v)*q)-1))]
            return dict(n=len(v),p50=p(.5),p95=p(.95),p99=p(.99))
        return {'metrics':{k:stats(v) for k,v in self.samples.items() if v},
                'events':list(self.events), 'usage':dict(self.usage),
                'cost':None, 'cost_note':'Tarif fournisseur non configuré ; aucun coût estimé inventé.'}

class MemoryRouter:
    """Topic-aware episodic routing; history is different from a past knowledge cutoff."""
    STOP=set("a au aux avec ce ces cet cette de des du dans en et est le la les l un une d mon ma mes ton ta tes son sa ses notre nos votre vos leur leurs je tu il elle on nous vous ils elles me te se moi toi qui que quoi quel quelle quels quelles dont ou comme pour par sur sous pas ne plus bien alors bah oui non ca cela c parle parler parlait parlais avons avait avions ete etait ai as dit dire fois deja discussion discussions dialogue dialogues conversation conversations sujet sujets ancien anciens ancienne anciennes avant precedemment precedent precedente precedentes dernier derniere dernieres historique memoire souvenir souvenirs souviens souvient souvenez rappeler rappelle rappelles rappel rappels reprendre reprends reprenons retour retrouve retrouver retrouvons continuer continue tout tous toutes temps maintenant compte rends connais savoir sais sait peux peut veux voudrais demande demandais explique donne concernant rapport vis directement vraiment lieu lieux pays ville projet projets question questions parle souvenir rappel".split())
    HISTORY=__import__('re').compile(r"\b(?:souv(?:en|i)\w*|rappell\w*|rappel|memoire|ancien\w*|dernier\w*|preced\w*|historique|dialogues?|conversations?|discussions?|repren\w*|reprends?|on en etait|avais|avait|avions|parlait|parlais|hier|flashback)\b")

    @staticmethod
    def normalize(text):
        import unicodedata
        return ''.join(c for c in unicodedata.normalize('NFD',text.casefold().replace('’',"'")) if not unicodedata.combining(c))

    @staticmethod
    def terms(text):
        return [w for w in re.findall(r"[^\W_]+",MemoryRouter.normalize(text)) if len(w)>2 and w not in MemoryRouter.STOP and not re.match(r"(?:conseill|repren|reprend|continu|entend|ecout|propos|preferer|precis|discut|parler)",w) and w not in {"quelque","chose","fait","combien","salut","bonjour","quelqu","suis","sommes","etes","sont","accord","voila","ici"} and not w.isdigit()]

    @staticmethod
    def explicit(text):return bool(MemoryRouter.HISTORY.search(MemoryRouter.normalize(text)))

    @staticmethod
    def level(text):
        t=MemoryRouter.normalize(text)
        if MemoryRouter.explicit(text):return 'L3'
        if len(t.split())<4 and not MemoryRouter.terms(text):return 'L1'
        return 'L2'

    @staticmethod
    def compatible(first,second):
        a=set(MemoryRouter.terms(first));b=set(MemoryRouter.terms(second))
        if a or b:return bool(a and b and (a<=b or b<=a))
        return MemoryRouter.subject(first)==MemoryRouter.subject(second)

    @staticmethod
    def subject(text):return ' '.join(re.findall(r'[^\W_]+',MemoryRouter.normalize(text)))[:220]

    @staticmethod
    def query(text,previous='',resume=False):
        terms=MemoryRouter.terms(text)
        named=[w for w in re.findall(r'[^\W_]+',text) if w[:1].isupper() and MemoryRouter.normalize(w) in terms and MemoryRouter.normalize(w) not in {'luma','camille','bonjour','bonjour','salut'}]
        if resume and not named:return '[REPRISE_APPEL] '+text
        if terms:return ' '.join(dict.fromkeys(terms))+" — paroles, contraintes et décisions de nos échanges précédents. Demande : "+text
        if previous:
            return text+"\nDernier sujet évoqué : "+previous[:350]
        return text


class JsonSpeech:
    """Incremental JSON string decoder; never leaks JSON keys or the opinion annex to TTS."""
    def __init__(self):
        self.raw=''
        self.sent=0

    def add(self, delta, final=False):
        self.raw+=delta
        m=re.search(r'"texte"\s*:\s*"',self.raw)
        if not m: return []
        tail=self.raw[m.end():]
        text=''; complete=False; i=0
        while i<len(tail):
            c=tail[i]
            if c=='"': complete=True; break
            if c=='\\':
                if i+1>=len(tail): break
                n=tail[i+1]
                if n=='u':
                    if i+6>len(tail): break
                    try: text+=chr(int(tail[i+2:i+6],16))
                    except ValueError: break
                    i+=6;continue
                text+={'n':'\n','r':'\r','t':'\t','b':'','f':''}.get(n,n);i+=2;continue
            text+=c;i+=1
        rest=text[self.sent:]
        chunks=[]
        # Decimal amounts and abbreviations cannot end a speech chunk.
        for match in re.finditer(r'[!?…](?:\s+|$)|\.(?=\s+[A-ZÀ-Ü]|$)',rest):
            end=self.sent+match.end()
            part=text[self.sent:end].strip()
            if len(part)<12: continue
            chunks.append(part);self.sent=end
        if (complete or final) and text[self.sent:].strip():
            chunks.append(text[self.sent:].strip());self.sent=len(text)
        return chunks

async def deadline(coro, seconds, fallback=None):
    try:
        async with asyncio.timeout(seconds): return await coro
    except (TimeoutError, OSError): return fallback
