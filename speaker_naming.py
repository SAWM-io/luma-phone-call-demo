"""Bounded ask-once call-local names; never speaker verification or authority."""
from dataclasses import dataclass, field
import math
import re
import time


QUESTIONS={
    'en':'What should I call you?',
    'fr':'Comment souhaitez-vous que je vous appelle ?',
}
_SID=re.compile(r'speaker_[A-Za-z0-9][A-Za-z0-9_-]{0,87}')
_PLACEHOLDERS={'speaker_unknown','speaker_uncertain','speaker_pending','speaker_candidate','speaker_owner'}


def _spoken(text):
    return ' '.join(text.replace('’',"'").split()).casefold()


@dataclass
class _Voice:
    known:bool=False
    asked:bool=False
    attempts:int=0
    retry_at:float|None=None
    pending:str|None=None
    questions:dict=field(default_factory=dict)


class SpeakerNaming:
    """One heard question per stable voice, with one delayed unheard retry.

    The caller supplies readiness and software playback acknowledgements. No
    name, readiness flag or method here grants identity or private-memory access.
    Instances belong to one physical call; clear them when that call ends.
    """
    def __init__(self,*,clock=time.monotonic,max_voices=8):
        if not callable(clock) or type(max_voices) is not int or not 1<=max_voices<=8:
            raise ValueError('A clock and a voice bound from one to eight are required.')
        self._clock=clock;self.max_voices=max_voices;self.clear()

    def clear(self):
        self._voices={};self._turns={}

    @staticmethod
    def _valid_sid(sid):
        return (isinstance(sid,str) and _SID.fullmatch(sid) is not None
                and sid not in _PLACEHOLDERS and not sid.startswith('speaker_candidate_'))

    @staticmethod
    def _valid_turn(turn):
        return isinstance(turn,str) and 1<=len(turn)<=160 and '\x00' not in turn

    def _voice(self,sid):
        voice=self._voices.get(sid)
        if voice is None and len(self._voices)<self.max_voices:
            voice=_Voice();self._voices[sid]=voice
        return voice

    def reserve(self,speaker_id,turn_id,*,ready,name=None,language='fr',suppressed=False):
        if not self._valid_sid(speaker_id):return None
        if isinstance(name,str) and name.strip():
            self.declared(speaker_id);return None
        if ready is not True or suppressed or not self._valid_turn(turn_id) or turn_id in self._turns:
            return None
        now=self._clock()
        if type(now) not in (int,float) or not math.isfinite(now):return None
        voice=self._voice(speaker_id)
        if voice is None or voice.known or voice.asked or voice.attempts>=2:return None
        if voice.attempts and now<voice.retry_at:return None
        # This first deadline never moves on repeats, cancellation, failure or
        # a later pending reservation. Only one unheard retry is possible.
        if voice.retry_at is None:voice.retry_at=now+12.0
        question=QUESTIONS['en' if language=='en' else 'fr']
        voice.attempts+=1;voice.pending=turn_id;voice.questions[turn_id]=question
        self._turns[turn_id]=speaker_id
        return question

    def delivered(self,turn_id,text):
        if not self._valid_turn(turn_id) or not isinstance(text,str) or len(text)>65536:return False
        sid=self._turns.get(turn_id);voice=self._voices.get(sid)
        if voice is None or voice.pending!=turn_id or voice.known or voice.asked:return False
        question=voice.questions.get(turn_id)
        if question is None or _spoken(question) not in _spoken(text):return False
        voice.asked=True;voice.pending=None
        return True

    def cancel(self,turn_id):
        if not self._valid_turn(turn_id):return False
        sid=self._turns.get(turn_id);voice=self._voices.get(sid)
        if voice is None or voice.pending!=turn_id:return False
        voice.pending=None
        return True

    def heard(self,speaker_id):
        voice=self._voices.get(speaker_id) if self._valid_sid(speaker_id) else None
        return bool(voice and voice.asked)

    def declared(self,speaker_id):
        if not self._valid_sid(speaker_id):return False
        voice=self._voice(speaker_id)
        if voice is None:return False
        voice.known=True;voice.pending=None
        return True
