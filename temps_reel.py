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
    """L1 live context, L2 targeted recall, L3 explicit history. One prefetch per query."""
    @staticmethod
    def level(text):
        t=text.casefold()
        if re.search(r'\b(historique|chronologie|avant.hier|semaine dernière|mois dernier|flashback|en 20\d\d)\b',t): return 'L3'
        if len(t.split()) < 4 and not re.search(r'souvi|rappel|budget|préf',t): return 'L1'
        return 'L2'

    @staticmethod
    def compatible(first,second):
        a=MemoryRouter.subject(first);b=MemoryRouter.subject(second)
        return a.startswith(b) or b.startswith(a)

    @staticmethod
    def subject(text):
        return ' '.join(re.findall(r'[^\W_]+',text.casefold()))[:220]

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
