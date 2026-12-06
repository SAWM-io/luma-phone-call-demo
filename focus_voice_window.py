"""Bounded RAM-only candidate audio for a later native comparison.

The caller binds this instance to one call/profile/focus and supplies original
clean-take guards. An emitted concatenation is not exact proof for any earlier
utterance. This module never authorizes identity, learns a reference or does IO.
"""
from collections import OrderedDict
import hashlib
from itertools import islice
import math
import time


MIN_USEFUL_MS=700
EMIT_USEFUL_MS=3000
MIN_EMIT_BYTES=96000
MAX_BYTES=384000  # 12 seconds of PCM16 mono at 16 kHz, with no truncation.
MAX_CLIPS=6
TTL_SECONDS=20.0
MATCH=.66


def _vector(value):
    try:
        vector=tuple(float(x) for x in islice(value,513))
        if (1<=len(vector)<=512 and all(math.isfinite(x) for x in vector)
                and .999<sum(x*x for x in vector)<1.001):return vector
    except (TypeError,ValueError,OverflowError):pass
    return None


def _same(left,right):
    return len(left)==len(right) and sum(a*b for a,b in zip(left,right))>=MATCH


class FocusVoiceWindow:
    def __init__(self,*,clock=time.monotonic):
        if not callable(clock):raise ValueError('A monotonic clock is required.')
        self._clock=clock;self.clear()

    def _reset_window(self):
        self._clips=[];self._first=None;self._last=None
        self._started=None;self._useful_ms=0;self._bytes=0

    def clear(self):
        """Use on call/profile/focus change; discard audio and replay history."""
        self._reset_window();self._seen=OrderedDict()

    reset=clear

    def discard(self):
        """Discard current candidate audio, retaining bounded replay history."""
        self._reset_window()

    def _remember(self,digest):
        self._seen[digest]=True;self._seen.move_to_end(digest)
        while len(self._seen)>64:self._seen.popitem(last=False)

    def add(self,pcm,vector,*,useful_ms,pending,raw_status='clean',handoff=False,contradiction=False):
        usable_pcm=(isinstance(pcm,(bytes,bytearray)) and 0<len(pcm)<=MAX_BYTES and len(pcm)%2==0)
        digest=hashlib.sha256(pcm).hexdigest() if usable_pcm else None
        if pending is not True or raw_status!='clean' or handoff or contradiction:
            self._reset_window()
            if digest:self._remember(digest)
            return None
        checked=_vector(vector)
        try:now=self._clock()
        except Exception:now=None
        if (not usable_pcm or not any(pcm) or checked is None
                or type(useful_ms) not in (int,float) or not math.isfinite(useful_ms)
                or not MIN_USEFUL_MS<=useful_ms<=len(pcm)/32
                or type(now) not in (int,float) or not math.isfinite(now)):
            self._reset_window()
            if digest:self._remember(digest)
            return None
        if self._started is not None and (now<self._started or now-self._started>=TTL_SECONDS):
            self._reset_window();self._remember(digest);return None
        if digest in self._seen:return None
        self._remember(digest)
        if self._started is not None:
            if (not _same(checked,self._first) or not _same(checked,self._last)
                    or len(self._clips)>=MAX_CLIPS or self._bytes+len(pcm)>MAX_BYTES):
                # The incompatible/expired/current take cannot seed a new
                # window; a genuinely subsequent take must start it instead.
                self._reset_window();return None
        else:self._started=now;self._first=checked
        self._clips.append(bytes(pcm));self._last=checked
        self._useful_ms+=useful_ms;self._bytes+=len(pcm)
        if self._useful_ms>=EMIT_USEFUL_MS and self._bytes>=MIN_EMIT_BYTES:
            sample=b''.join(self._clips);self._reset_window();return sample
        return None

    def snapshot(self):
        try:now=self._clock()
        except Exception:now=None
        if self._started is not None and (type(now) not in (int,float) or not math.isfinite(now)
                or now<self._started or now-self._started>=TTL_SECONDS):self._reset_window()
        return {'clips':len(self._clips),'useful_ms':self._useful_ms,'pcm_bytes':self._bytes,
                'seen_count':len(self._seen),'candidate_only':True,'private_authorized':False}
