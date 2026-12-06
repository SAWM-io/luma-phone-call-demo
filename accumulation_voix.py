"""Bounded, ephemeral within-call voice fragments. Never private identity proof."""
from collections import OrderedDict
from dataclasses import dataclass,field
import hashlib
from itertools import islice
import math
import secrets

MATCH=.70
GUEST_MATCH=.66
DIFFERENT=.38
MARGIN=.06
MIN_MS=700
READY_MS=2000
MAX_PCM=384000
NATIVE_REFERENCE_MATCH=.995


def _vector(value):
    try:
        value=tuple(float(x) for x in islice(value,513))
        if 1<=len(value)<=512 and all(math.isfinite(x) for x in value) and .999<sum(x*x for x in value)<1.001:return value
    except (TypeError,ValueError,OverflowError):pass
    return None


def _score(vector,refs):
    scores=[sum(a*b for a,b in zip(vector,ref)) for ref in refs if len(vector)==len(ref)]
    return max(scores) if scores else None


def _union(intervals):
    out=[]
    for start,end in sorted(intervals):
        if out and start<=out[-1][1]:out[-1]=(out[-1][0],max(end,out[-1][1]))
        else:out.append((start,end))
    return out


def _subtract(intervals,covered):
    out=[]
    for start,end in intervals:
        pieces=[(start,end)]
        for left,right in covered:
            after=[]
            for a,b in pieces:
                if right<=a or left>=b:after.append((a,b))
                else:
                    if a<left:after.append((a,left))
                    if right<b:after.append((right,b))
            pieces=after
        out.extend(pieces)
    return out


@dataclass
class _Voice:
    key:str
    canonical:tuple
    refs:list
    candidate_id:str|None=None
    name:str|None=None
    coverage:list=field(default_factory=list)
    unique_ms:float=0.
    observations:int=0
    pcm:bytearray=field(default_factory=bytearray)

    @property
    def ready(self):return self.unique_ms>=READY_MS and self.observations>=2


class VoiceAccumulator:
    """Controller supplies original-time, quality-screened mono16k PCM tracks.

    Pair results preserve input order, but allocation is content-sorted. A known
    owner is reported only as candidate_id='owner': no alias, audio or template
    is collected for it. Candidate IDs never confer authorization.
    """
    def __init__(self):self.clear()

    def clear(self):
        if hasattr(self,'_voices'):
            for voice in self._voices.values():voice.pcm.clear();voice.refs.clear();voice.coverage.clear()
        self._voices={};self._candidates={};self._seen={};self._receipts=OrderedDict();self._owner_guards=[]
        self._prefix=secrets.token_hex(4);self._serial=0

    def _owner_reference(self,vector):
        score=_score(vector,self._owner_guards)
        return score is not None and score>=NATIVE_REFERENCE_MATCH

    def _safe_candidate_refs(self,key,refs):
        if key=='owner' or not refs:return refs
        # Candidate order is canonical first. Never turn its auxiliary owner
        # variant into another guest's canonical when an old list is replayed.
        if self._owner_reference(refs[0]):return ()
        return tuple([refs[0]]+[ref for ref in refs[1:] if not self._owner_reference(ref)])

    def _drop_voice_evidence(self,key):
        self._seen={digest:sid for digest,sid in self._seen.items() if sid!=key}
        self._receipts=OrderedDict((receipt,sid) for receipt,sid in self._receipts.items() if sid!=key)

    def forget_owner_reference(self,vector):
        """Revoke guest evidence matching one exact native-verified owner take.

        The controller must supply a vector from that fully verified clean
        take. This only repairs call-local candidates; it never grants private
        identity. A contaminated real guest keeps its fixed canonical and
        declared name, but must collect entirely fresh independent fragments.
        """
        result={'removed_speaker_ids':[],'reset_speaker_ids':[],'removed_references':0}
        vector=_vector(vector)
        if vector is None:return result
        if not self._owner_reference(vector):
            self._owner_guards=([self._owner_guards[0]]+self._owner_guards[1:][-2:]+[vector]
                                if self._owner_guards else [vector])
        for key,voice in list(self._voices.items()):
            canonical=_score(vector,[voice.canonical])
            auxiliary=_score(vector,voice.refs[1:])
            if canonical is not None and canonical>=NATIVE_REFERENCE_MATCH:
                result['removed_speaker_ids'].append(key)
                result['removed_references']+=len(voice.refs)
                voice.pcm.clear();voice.refs.clear();voice.coverage.clear()
                voice.unique_ms=0.;voice.observations=0
                self._drop_voice_evidence(key);del self._voices[key]
            elif auxiliary is not None and auxiliary>=NATIVE_REFERENCE_MATCH:
                result['reset_speaker_ids'].append(key)
                result['removed_references']+=len(voice.refs)-1
                voice.refs=[voice.canonical]
                voice.pcm.clear();voice.coverage.clear();voice.unique_ms=0.;voice.observations=0
                self._drop_voice_evidence(key)
        self._candidates={key:safe for key,refs in self._candidates.items()
                          if (safe:=self._safe_candidate_refs(key,refs))}
        return result

    def set_candidates(self,items):
        candidates={}
        for item in islice(items,9):
            if not isinstance(item,dict):continue
            key=item.get('speaker_id')
            if not isinstance(key,str) or not(key=='owner' or key.startswith('speaker_')):continue
            refs=item.get('references',item.get('refs'))
            if refs is None:refs=[item.get('vector')]
            refs=[v for x in islice(refs,4) if (v:=_vector(x)) is not None]
            refs=self._safe_candidate_refs(key,refs)
            if refs:candidates[key]=tuple(refs)
        self._candidates=candidates

    def _update(self,voice=None,status=None,*,candidate_id=None,reason=None):
        out={'speaker_id':voice.key if voice else None,
             'candidate_id':voice.candidate_id if voice else candidate_id,
             'status':status or ('ready' if voice and voice.ready else 'collecting'),
             'ready':bool(voice and voice.ready),'name':voice.name if voice else None,
             'unique_ms':round(voice.unique_ms) if voice else 0,
             'voicefragments_ms':round(voice.unique_ms) if voice else 0,
             'observations':voice.observations if voice else 0}
        if reason:out['reason']=reason
        return out

    def _prepare(self,item,start,end,pair):
        if not isinstance(item,dict):return None
        if item.get('quality')!=('separated' if pair else 'clean'):return None
        if any(item.get(k) is True for k in ('mixed','uncertain','ambiguous')):return None
        if item.get('quality_ok') is False or item.get('separation_ok') is False:return None
        vector=_vector(item.get('vector'));pcm=item.get('pcm');voiced=item.get('voiced_ms')
        if vector is None or not isinstance(pcm,bytes) or not 22400<=len(pcm)<=MAX_PCM or len(pcm)%2:return None
        if type(voiced) not in (int,float) or not math.isfinite(voiced) or not MIN_MS<=voiced<=end-start+20:return None
        if voiced>len(pcm)/32+20 or not any(pcm):return None
        digest=hashlib.sha256(pcm).hexdigest()
        if item.get('source_digest')!=digest:return None
        spans=item.get('useful_intervals')
        if spans is None:spans=[(start,end)];ratio=min(1.,voiced/(end-start))
        else:
            if not isinstance(spans,(list,tuple)) or not 1<=len(spans)<=64:return None
            normalized=[]
            for span in spans:
                if not isinstance(span,(list,tuple)) or len(span)!=2:return None
                a,b=span
                if any(type(x) not in (int,float) or not math.isfinite(x) for x in (a,b)):return None
                if not start<=a<b<=end:return None
                normalized.append((a,b))
            spans=_union(normalized);duration=sum(b-a for a,b in spans)
            if not MIN_MS<=duration<=voiced+20:return None
            ratio=1.
        known=item.get('known_speaker_id')
        if known is not None and (not isinstance(known,str) or not(known=='owner' or known.startswith('speaker_'))):return None
        return {'vector':vector,'pcm':pcm,'digest':digest,'spans':spans,'ratio':ratio,'known':known,
                'start':start,'end':end,'source_digest':digest}

    def _rank(self,vector):
        groups={key:refs for key,refs in self._candidates.items()}
        if self._owner_guards:groups['owner']=tuple(groups.get('owner',()))+tuple(self._owner_guards)
        for voice in self._voices.values():
            identity=voice.candidate_id or voice.key
            groups[identity]=tuple(groups.get(identity,()))+tuple(voice.refs)
        rows=[(score,key) for key,refs in groups.items() if (score:=_score(vector,refs)) is not None]
        return sorted(rows,key=lambda x:(-x[0],x[1]))

    def _proposal(self,item):
        known=item['known']
        if known=='owner':return 'owner',None
        rows=self._rank(item['vector'])
        threshold=MATCH if rows and rows[0][1]=='owner' else GUEST_MATCH
        if rows and rows[0][0]>=threshold and (len(rows)==1 or rows[0][0]-rows[1][0]>=MARGIN):
            identity=rows[0][1]
            if known and identity!=known:return None,'candidate_conflict'
            return identity,None
        if rows and rows[0][0]>DIFFERENT:return None,'ambiguous_voice'
        # A supplied guest hint is from the controller's strong comparison, not
        # from a stated name. It still cannot bypass an ambiguous bank comparison.
        return known or '__new__',None

    def _voice(self,identity,item):
        if identity!='__new__':
            for voice in self._voices.values():
                if identity in (voice.key,voice.candidate_id):return voice
        if len(self._voices)>=8:return None
        self._serial+=1;key=f'speaker_live_{self._prefix}_{self._serial}'
        voice=_Voice(key,item['vector'],[item['vector']],None if identity=='__new__' else identity)
        self._voices[key]=voice
        return voice

    def _accept(self,item,identity,turn_id):
        if identity=='owner':return self._update(status='candidate',candidate_id='owner')
        existing=next((voice for voice in self._voices.values()
                       if identity in (voice.key,voice.candidate_id)),None)
        if existing is None and identity in self._candidates:
            seed_score=_score(item['vector'],self._candidates[identity])
            if seed_score is None or seed_score<MATCH:
                # A weak match may label an existing call-local guest. It
                # cannot seed a new bank canonical from itself and turn its
                # self-similarity into permission to learn PCM or references.
                return self._update(status='candidate',candidate_id=identity,reason='reference_match_only')
        seen=self._seen.get(item['digest'])
        voice=self._voices.get(seen) if seen else self._voice(identity,item)
        if voice is None:return self._update(status='rejected',reason='voice_capacity')
        if seen and identity not in ('__new__',voice.key,voice.candidate_id):
            return self._update(status='ambiguous',reason='replay_conflict')
        canonical_score=_score(item['vector'],[voice.canonical])
        if canonical_score is None or canonical_score<MATCH:
            # A previously learnt, coherent variant can classify a later
            # phonetic fragment without moving the canonical or learning from
            # this fragment. Require the same separation margin against every
            # OTHER identity, using this world's own retained references.
            score=_score(item['vector'],voice.refs)
            own_identity=voice.candidate_id or voice.key
            competitors=[value for value,key in self._rank(item['vector']) if key!=own_identity]
            if score is not None and score>=GUEST_MATCH and (not competitors or score-max(competitors)>=MARGIN):
                self._receipts[(turn_id,item['source_digest'])]=voice.key
                while len(self._receipts)>256:self._receipts.popitem(last=False)
                return self._update(voice,reason='reference_match_only')
            return self._update(status='ambiguous',reason='canonical_mismatch')
        receipt=(turn_id,item['source_digest'])
        self._receipts[receipt]=voice.key
        while len(self._receipts)>256:self._receipts.popitem(last=False)
        if seen:return self._update(voice,reason='duplicate_audio')
        if len(self._seen)>=1024:return self._update(voice,reason='observation_capacity')
        fresh=_subtract(item['spans'],voice.coverage)
        coverage=_union(voice.coverage+item['spans'])
        if len(coverage)>128:return self._update(voice,reason='coverage_capacity')
        credit=sum(b-a for a,b in fresh)*item['ratio']
        self._seen[item['digest']]=voice.key
        voice.coverage=coverage
        voice.unique_ms=min(12000.,voice.unique_ms+credit)
        if credit>=MIN_MS:
            voice.observations=min(1024,voice.observations+1)
            if (_score(item['vector'],voice.refs) or 0)<.995:
                voice.refs=[voice.canonical,*(voice.refs[1:]+[item['vector']])[-3:]]
        # Store only source-time portions not already heard. Explicit useful
        # spans map to the original PCM timeline supplied by the controller.
        length=len(item['pcm'])//2;duration=item['end']-item['start']
        for a,b in fresh:
            left=max(0,min(length,round((a-item['start'])*length/duration)))
            right=max(left,min(length,round((b-item['start'])*length/duration)))
            room=MAX_PCM-len(voice.pcm)
            voice.pcm.extend(item['pcm'][left*2:right*2][:room//2*2])
        return self._update(voice,reason='new_coverage' if credit else 'covered_interval')

    def _observe(self,items,turn_id,start_ms,end_ms,pair):
        count=2 if pair else 1
        if not isinstance(items,(list,tuple)) or len(items)!=count:
            return [self._update(status='rejected',reason='item_count') for _ in range(count)]
        if (not isinstance(turn_id,str) or not 1<=len(turn_id)<=100 or
            any(type(x) not in (int,float) or not math.isfinite(x) for x in (start_ms,end_ms)) or
            not 0<=start_ms<end_ms or end_ms-start_ms>12000):
            return [self._update(status='rejected',reason='provenance') for _ in items]
        prepared=[self._prepare(item,start_ms,end_ms,pair) for item in items]
        proposals=[self._proposal(item) if item else (None,'source_quality') for item in prepared]
        # Two simultaneous tracks cannot become the same person. Abstain rather
        # than choose an arbitrary winner or create a competing near-voice alias.
        if pair and all(prepared):
            same=proposals[0][0] not in (None,'__new__') and proposals[0][0]==proposals[1][0]
            similar=(_score(prepared[0]['vector'],[prepared[1]['vector']]) or 0)>=MATCH
            if same or similar or prepared[0]['digest']==prepared[1]['digest']:
                proposals=[(None,'pair_ambiguity')]*2
        out=[None]*count
        order=sorted(range(count),key=lambda i:prepared[i]['digest'] if prepared[i] else '')
        for i in order:
            identity,reason=proposals[i]
            if identity is None:
                out[i]=self._update(status='rejected' if prepared[i] is None else 'ambiguous',reason=reason)
            else:out[i]=self._accept(prepared[i],identity,turn_id)
        return out

    def observe_pair(self,items,turn_id,start_ms,end_ms):
        return self._observe(items,turn_id,start_ms,end_ms,True)

    def observe_single(self,item,turn_id,start_ms,end_ms):
        return self._observe([item],turn_id,start_ms,end_ms,False)

    def link_declared_name(self,speaker_id,name,turn_id,source_digest):
        if not isinstance(name,str) or not name.strip() or len(name.strip())>80:return False
        voice=self._voices.get(speaker_id)
        if voice is None or self._receipts.get((turn_id,source_digest))!=speaker_id:return False
        voice.name=name.strip()
        return True

    def references(self,speaker_id):
        voice=self._voices.get(speaker_id)
        return tuple(voice.refs) if voice else ()

    def ready_audio(self,speaker_id):
        voice=self._voices.get(speaker_id)
        return bytes(voice.pcm) if voice and voice.ready else b''

    def view(self):
        return [self._update(voice) for voice in self._voices.values()]
