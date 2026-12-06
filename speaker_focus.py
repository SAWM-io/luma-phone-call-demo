"""Call-local conversational focus, never biometric or private-memory proof.

A clean inconclusive sample may keep an already recognized name. Original-audio
uncertainty pauses association; positive handoff/change evidence clears it. No
audio, voice vectors, transcript, profile or durable state is retained here.
"""
from collections import OrderedDict
import math
import re


CHALLENGER_SCORE=.80
CHALLENGER_MARGIN=.10
DIFFERENT_SCORE=.20
_SID=re.compile(r'speaker_[A-Za-z0-9][A-Za-z0-9_-]{0,87}')
_PLACEHOLDERS={'speaker_unknown','speaker_uncertain','speaker_pending','speaker_candidate','speaker_owner'}


def _sid(value):
    return (value=='owner' or isinstance(value,str) and _SID.fullmatch(value) is not None
            and value not in _PLACEHOLDERS and not value.startswith('speaker_candidate_'))


def _score(value):
    return value if type(value) in (float,int) and math.isfinite(value) and -1<=value<=1 else None


class SpeakerFocus:
    """Use a fresh instance per call and confirm only controller-validated proof.

    ``verified`` means an existing exact clean recognition decision supplied by
    the controller; a guest confirmation is still call-local. Every returned
    state explicitly denies private authority, including confirmed owner focus.
    """
    def __init__(self):self.clear()

    def clear(self):
        self._revision=getattr(self,'_revision',0)+1
        self._speaker=None;self._label=None;self._kind=None
        self._guests=OrderedDict();self._confirmed=False;self._association=False
        self._pending=False;self._reason='new_call'

    reset=clear

    def _drop(self,reason):
        self._speaker=None;self._label=None;self._kind=None
        self._confirmed=False;self._association=False;self._pending=True;self._reason=reason

    def confirm(self,speaker_id,name,*,verified=False,exact=False,raw_status='clean'):
        if raw_status!='clean':return self.observe(raw_status=raw_status)
        if (verified is not True or exact is not True or not _sid(speaker_id)
                or not isinstance(name,str) or not name.strip() or len(name)>100 or '\x00' in name):
            return self.snapshot()
        self._revision+=1
        self._speaker=speaker_id;self._label=name.strip()
        self._kind='owner' if speaker_id=='owner' else 'guest'
        self._confirmed=True;self._association=True;self._pending=False;self._reason='confirmed'
        if self._kind=='guest':
            self._guests[speaker_id]=self._label;self._guests.move_to_end(speaker_id)
            while len(self._guests)>8:self._guests.popitem(last=False)
        return self.snapshot()

    def observe(self,*,raw_status='clean',candidate_sid=None,candidate_score=None,focus_score=None,
                handoff=False,contradiction=False):
        self._revision+=1
        if handoff:self._drop('handoff');return self.snapshot()
        if contradiction:self._drop('contradictory_identity');return self.snapshot()
        if raw_status=='overlap':self._drop('raw_overlap');return self.snapshot()
        if raw_status!='clean':
            # Missing/uncertain raw analysis proves no change of person. Keep
            # the visible last-recognized name, but associate no new words.
            self._association=False;self._pending=True
            self._reason='raw_uncertain' if raw_status=='uncertain' else 'raw_unavailable'
            return self.snapshot()
        current=_score(focus_score);challenger=_score(candidate_score)
        if self._speaker is not None and current is not None and current<=DIFFERENT_SCORE:
            self._drop('strong_different');return self.snapshot()
        if (self._speaker is not None and _sid(candidate_sid) and candidate_sid!=self._speaker
                and challenger is not None and current is not None
                and challenger>=CHALLENGER_SCORE and challenger-current>=CHALLENGER_MARGIN):
            # Strong candidate evidence is a barrier, not permission to install
            # the challenger. Its own exact clean confirmation is still needed.
            self._drop('strong_challenger');return self.snapshot()
        self._pending=True
        self._reason='weak_observation' if self._speaker and self._association else 'awaiting_confirmation'
        return self.snapshot()

    def snapshot(self):
        return {'speaker_id':self._speaker,'label':self._label,'kind':self._kind,'revision':self._revision,
                'confirmed_for_call':self._confirmed,'confirmation_pending':self._pending,
                'association_allowed':bool(self._speaker and self._association),
                'private_authorized':False,'identity_authorization':False,'reason':self._reason,
                'guest_count':len(self._guests),'score_kind':'cosine_similarity',
                'calibrated_probability':False}
