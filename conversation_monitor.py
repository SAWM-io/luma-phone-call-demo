"""Bounded per-call cost hints, never identity or private-memory authorization.

A single-speaker plan permits only a provisional same-active sentinel. The raw
mixture detector remains mandatory and final identity must rank all known
competitors. No voice template, audio, transcript or permanent identity lives here.
"""
from collections import OrderedDict
import math
import re
import time

MIN_VOICED_MS=700
STABLE_OBSERVATIONS=2
CONTINUITY_HOLD_SECONDS=2.
CONTINUITY_HOLD_MAX_MS=1400

_QUOTED=re.compile(r'"[^"\n]*"|«[^»]*»|“[^”]*”|(?<!\w)\x27(?:[^\x27\n]|(?<=\w)\x27(?=\w))+\x27(?!\w)')
_REPORTED=re.compile(r"\b(?:(?:he|she|they|you|we|i)\s+(?:said|says|told|asked)|"
                     r"(?:il|elle|on|tu|vous|je)\s+(?:(?:lui|leur|te|vous|nous)\s+)?(?:(?:a|as|ai|avait|avais)\s+)?(?:dit|demande|raconte)|"
                     r"example|exemple|quotation|citation)\b")
_HANDOFF=re.compile(
    r"\bje\s+(?:te|vous)\s+(?:passe|repasse)\b|"
    r"\bje\s+vais\s+(?:te|vous)\s+(?:presenter|passer)\b|"
    r"\bje\s+(?:passe|repasse|redonne|rends)\s+(?:le telephone|la main|la parole)\b|"
    r"\bje\s+(?:te|vous)\s+laisse\s+(?:la parole|avec)\b|"
    r"\b(?:i(?:\s+will|\s+am\s+going\s+to|'ll|'m\s+going\s+to)?|let\s+me)\s+"
    r"(?:hand\s+you\s+over|pass\s+you\s+(?:over|on)|put\s+you\s+through|"
    r"introduce\s+(?:you\s+to\s+)?(?:someone|another person|my colleague|my friend))\b|"
    r"\b(?:i'm|i am)\s+(?:handing|passing)\s+you\s+over\b|"
    r"\b(?:i(?:\s+am|'m)?|i(?:\s+will|'ll)|let\s+me)\s+"
    r"(?:pass(?:ing)?|hand(?:ing)?)\s+(?:the\s+)?phone\s+(?:over\s+)?to\b|"
    r"\b(?:someone else|another person|my colleague|my friend)\s+"
    r"(?:will|is going to|would like to|wants to)\s+(?:speak|talk|take over|join)\b|"
    r"\b(?:i'll|i will|let me)\s+(?:get|let)\s+someone else\s+(?:speak|talk|take over|on the phone)\b"
)
_NONPERSON=re.compile(r"^\s+(?:(?:un|une|le|la|mon|ma|mes|ce|cette|ces|notre|nos|votre|vos|the|a|an|my|our|your)\s+)?"
                      r"(?:(?:nouveau|nouvelle|nouveaux|nouvelles|new|latest)\s+)?"
                      r"(?:contrat|dossier|document|fichier|lien|message|numero|offre|proposition|projet|"
                      r"contract|document|file|link|message|number|offer|proposal|project)\b")


def handoff_cue(heard):
    """Only a direct current statement, not quoted/reported or negated speech."""
    if not isinstance(heard,str):return False
    text=_QUOTED.sub(' ',heard[:2000]).replace('’',"'")
    # Normalize only accents relevant to the small phrase vocabulary.
    text=text.casefold().translate(str.maketrans('àâéèêëîïôùûüç','aaeeeeiiouuuc'))
    for clause in re.split(r'[.!?;\n]|\b(?:but|mais)\b',text):
        for match in _HANDOFF.finditer(clause):
            prefix=clause[:match.start()]
            suffix=clause[match.end():]
            if _REPORTED.search(prefix):continue
            if re.search(r"\b(?:if|whether|si|can|could|should|would|may|est-ce que|est ce que)\s+(?:\w+\s+){0,4}$",prefix):continue
            if re.match(r"\s+(?:pas|plus|jamais|not|never)\b",suffix):continue
            if _NONPERSON.match(suffix):continue
            return True
    return False


def _identifier(value,limit=128):
    return isinstance(value,str) and 0<len(value)<=limit


class ConversationMonitor:
    def __init__(self,clock=None):
        self._clock=clock if clock is not None else time.monotonic
        self.reset()

    def reset(self,call_id=None):
        self.call_id=call_id if _identifier(call_id) else None
        self.active_sid=None;self._external_sid=None
        self.mode='discovering';self._raw='unknown';self._certain=False
        self._stable_sid=None;self._stable_count=0;self._seen=OrderedDict()
        self._weak_seen=OrderedDict();self._clear_hold()
        self._participants=OrderedDict();self._overlap_seen=False;self.reason='new_call'

    def _clear_hold(self):
        self._hold_started=None;self._hold_until=None;self._hold_observation=None

    def _suspend(self,reason):
        self.mode='switching' if self.active_sid or self._participants or self._overlap_seen else 'discovering'
        self._certain=False;self._stable_sid=None;self._stable_count=0;self._clear_hold();self.reason=reason

    def _expire_hold(self):
        if self._hold_until is None:return
        now=self._clock()
        if (type(now) not in (int,float) or not math.isfinite(now) or
                now<self._hold_started or now>=self._hold_until):self._suspend('continuity_hold_expired')

    def _remember_observation(self,observation_id,sid):
        if _identifier(observation_id,160):
            self._seen[observation_id]=sid;self._seen.move_to_end(observation_id)
            while len(self._seen)>64:self._seen.popitem(last=False)

    def _hold_weak(self,observation_id):
        valid_id=_identifier(observation_id,160)
        if self._hold_until is not None:
            if valid_id and observation_id==self._hold_observation:return True
            if valid_id:
                self._weak_seen[observation_id]=True
                while len(self._weak_seen)>64:self._weak_seen.popitem(last=False)
            self._suspend('second_inconclusive_observation')
            return False
        if (self.mode!='single' or not self._certain or
                valid_id and observation_id in self._weak_seen):return False
        now=self._clock()
        if type(now) not in (int,float) or not math.isfinite(now):return False
        self._hold_started=now;self._hold_until=now+CONTINUITY_HOLD_SECONDS
        self._hold_observation=observation_id if valid_id else None
        self._certain=False;self.reason='brief_continuity_hold'
        if valid_id:
            self._weak_seen[observation_id]=True;self._weak_seen.move_to_end(observation_id)
            while len(self._weak_seen)>64:self._weak_seen.popitem(last=False)
        return True

    def _select(self,call_id,active_sid=None):
        if not _identifier(call_id):self.reset();self.reason='invalid_call';return False
        if call_id!=self.call_id:self.reset(call_id)
        if active_sid is not None:
            if not _identifier(active_sid,100):self._suspend('invalid_active');self._raw='uncertain';return False
            if active_sid!=self._external_sid:
                self._external_sid=active_sid
                if self.active_sid and active_sid!=self.active_sid:self._suspend('active_changed')
                self.active_sid=active_sid
        return True

    def _remember(self,sid):
        self._participants[sid]=True;self._participants.move_to_end(sid)
        while len(self._participants)>8:self._participants.popitem(last=False)

    def snapshot(self):
        self._expire_hold()
        single=self.mode=='single' and self._certain and self._raw=='clean'
        return {'mode':self.mode,'active_sid':self.active_sid,
                'detect_raw':True,'raw_mixture_guard':True,
                'separate':self._raw=='overlap','compare_active_only':single,'compare_all':not single,
                'sentinel_provisional':True,'embed_clean_only':True,
                'final_compare_all':True,'private_authorized':False,
                'continuity_hold':self._hold_until is not None,
                'participant_count':max(len(self._participants),2 if self._overlap_seen else 0),
                'stable_observations':self._stable_count,'reason':self.reason}

    def plan(self,call_id,active_sid=None):
        self._select(call_id,active_sid)
        return self.snapshot()

    def announce(self,call_id,heard,active_sid=None):
        if self._select(call_id,active_sid) and handoff_cue(heard):self._suspend('announced_handoff')
        return self.snapshot()

    def observe_raw(self,call_id,status,active_sid=None):
        if not self._select(call_id,active_sid):return self.snapshot()
        self._raw=status if isinstance(status,str) and status in {'clean','overlap','uncertain','unavailable'} else 'uncertain'
        if self._raw=='overlap':
            self._suspend('positive_overlap');self.mode='multiple';self._overlap_seen=True
        elif self._raw!='clean':self._suspend('raw_'+self._raw)
        return self.snapshot()

    def observe(self,call_id,active_sid=None,*,overlap_status='unknown',candidate_sid=None,
                voice_decision='unknown',confident=False,heard='',voiced_ms=0,
                observation_id=None,native_verified=False,heard_is_current=True):
        self.observe_raw(call_id,overlap_status,active_sid)
        if self._raw!='clean':return self.snapshot()
        if heard_is_current is True and handoff_cue(heard):
            self._suspend('announced_handoff');return self.snapshot()
        if candidate_sid is not None and not _identifier(candidate_sid,100):
            self._suspend('invalid_candidate');return self.snapshot()
        if not isinstance(voice_decision,str):voice_decision='unknown'
        duration_ok=type(voiced_ms) in (int,float) and math.isfinite(voiced_ms) and voiced_ms>=MIN_VOICED_MS
        sid=candidate_sid if _identifier(candidate_sid,100) else self.active_sid
        proven_native=native_verified is True and confident is True and voice_decision!='ambiguous'
        usable=(duration_ok and confident is True and sid is not None and
                (voice_decision in {'same','different'} or proven_native))
        if not usable:
            brief=(type(voiced_ms) in (int,float) and math.isfinite(voiced_ms)
                   and 0<voiced_ms<=CONTINUITY_HOLD_MAX_MS)
            if (brief and voice_decision in {'same','unknown'} and
                    (candidate_sid is None or candidate_sid==self.active_sid)):
                if self._hold_weak(observation_id):return self.snapshot()
                if self.reason=='second_inconclusive_observation':return self.snapshot()
            self._suspend('different_voice' if voice_decision=='different' else 'voice_uncertain')
            return self.snapshot()
        if voice_decision=='different' or sid!=self.active_sid:
            self._suspend('different_voice');self.active_sid=sid
        duplicate=observation_id in self._seen if _identifier(observation_id,160) else False
        if duplicate and self._seen[observation_id]!=sid:
            self._suspend('observation_conflict');return self.snapshot()
        if self._hold_until is not None:
            # Prior evidence only keeps the focus label. A replay cannot repair
            # uncertainty, extend the deadline, or confer identity authority.
            fresh=_identifier(observation_id,160) and not duplicate and observation_id not in self._weak_seen
            if not fresh and not(proven_native and observation_id is None):return self.snapshot()
            self._clear_hold();self._certain=True;self.mode='single';self._stable_sid=sid
            self._stable_count=min(STABLE_OBSERVATIONS,max(1,self._stable_count+1))
            self.reason='clean_continuity_recovered';self._remember(sid)
            self._remember_observation(observation_id,sid)
            return self.snapshot()
        if self._stable_sid!=sid:self._stable_sid=sid;self._stable_count=0
        if proven_native:
            self._stable_count=max(1,self._stable_count);self._certain=True;self.mode='single'
            self.reason='native_clean_observation';self._remember(sid)
        else:
            independent=_identifier(observation_id,160) and not duplicate
            if independent:self._stable_count=min(STABLE_OBSERVATIONS,self._stable_count+1)
            elif observation_id is None and self._stable_count==0:self._stable_count=1
            if self._stable_count>=STABLE_OBSERVATIONS:
                self.mode='single';self._certain=True;self.reason='stable_clean_voice';self._remember(sid)
            else:self._certain=False;self.reason='collecting_clean_voice'
        self._remember_observation(observation_id,sid)
        return self.snapshot()
