"""Per-call speaker worlds. Only an enrolled profile can open persistent private memory."""
from dataclasses import dataclass,field
import math
import secrets
from continuite_vocale import MATCH, DIFFERENT
from suivi_voix import GUEST_MATCH, MARGIN, resemblance

@dataclass
class Monde:
    key:str
    name:str|None=None
    anchor:tuple|None=None
    anchors:list=field(default_factory=list)
    history:list=field(default_factory=list)
    conflict_owner:bool=False
    sample:bytearray=field(default_factory=bytearray)
    voiced:int=0
    checked_bytes:int=0
    claimed_other:bool=False
    owner_reference:bool=False

class MondesAppel:
    def __init__(self):
        self.guests={};self.active=None;self.topics=[]
    def save(self,current):
        if self.active in self.guests:self.guests[self.active].history=list(current[-24:])
    @staticmethod
    def _vector(vector):
        try:
            value=tuple(float(x) for x in vector)
            if value and all(math.isfinite(x) for x in value) and .999<sum(x*x for x in value)<1.001:
                return value
        except (TypeError,ValueError,OverflowError):pass
        return None
    def _ranked(self,vector,exclude=None):
        ranked=[]
        for world in self.guests.values():
            if world.key==exclude:continue
            score=resemblance(vector,world.anchors or [world.anchor])
            if score is not None:ranked.append((score,world))
        return sorted(ranked,key=lambda row:(-row[0],row[1].key))
    def bind_reference(self,key,vector,owner_refs=()):
        """Learn only this call's coherent guest voice; retain its first anchor."""
        world=self.guests.get(key);vector=self._vector(vector)
        if world is None or vector is None:return False
        ranked=self._ranked(vector,exclude=key)
        other=ranked[0][0] if ranked else None
        owner=resemblance(vector,owner_refs)
        if world.anchor is None:
            # The caller binds an exact declared utterance to its original world.
            # Never seed a competing guest from an already known guest's voice.
            if other is not None and other>=MATCH:return False
            if owner is not None and owner>=MATCH:
                if other is not None and owner-other<MARGIN:return False
                if not (world.name or world.conflict_owner):return False
                world.conflict_owner=True
            elif not (world.name or world.conflict_owner) and any(
                    score is not None and score>DIFFERENT for score in (owner,other)):
                return False
            world.anchor=vector;world.anchors=[vector]
            return True
        canonical=resemblance(vector,[world.anchor])
        if canonical is None or canonical<MATCH:return False
        score=resemblance(vector,world.anchors or [world.anchor])
        # A declared owner-voice roleplay stays temporary until the caller has
        # observed a real handoff; retaining its reference cannot unlock memory.
        if not (world.conflict_owner and self.active==key):
            if owner is not None and (other is None or owner>other):other=owner
        if other is not None and score-other<MARGIN:return False
        if not world.anchors:world.anchors=[world.anchor]
        if score<.995:world.anchors=[world.anchor,*(world.anchors[1:]+[vector])[-3:]]
        return True
    def guest(self,vector,name=None,conflict=False,force_new=False,owner_refs=()):
        vector=self._vector(vector)
        found=None
        if vector is not None and not force_new:
            ranked=self._ranked(vector)
            if ranked:
                score,world=ranked[0]
                other=ranked[1][0] if len(ranked)>1 else None
                owner=resemblance(vector,owner_refs)
                if not (world.conflict_owner and (self.active==world.key or conflict)):
                    if owner is not None and (other is None or owner>other):other=owner
                if score>=GUEST_MATCH and (other is None or score-other>=MARGIN):found=world
        if found is None and vector is None and name and not force_new:
            active=self.guests.get(self.active)
            if active and active.name==name:found=active
        if found is None:
            if not name and not conflict:
                if vector is None:return None
                scores=[score for score,_ in self._ranked(vector)]
                owner=resemblance(vector,owner_refs)
                if owner is not None:scores.append(owner)
                if scores and max(scores)>DIFFERENT:return None
            found=Monde('speaker_'+secrets.token_hex(5),name,conflict_owner=conflict)
            self.guests[found.key]=found
        if name:found.name=name
        found.conflict_owner=found.conflict_owner or conflict
        self.active=found.key
        if vector is not None:self.bind_reference(found.key,vector,owner_refs)
        # A local call has bounded ephemeral participant state, never a global voice directory.
        if len(self.guests)>8:
            oldest=next(k for k in self.guests if k!=self.active);del self.guests[oldest]
        return found
    def share(self,text):
        t=text.casefold()
        rules=[('lampe','lampe de bureau rechargeable'),('autonomie','autonomie de la lampe'),
               ('luminos','luminosité'),('températ','effet de la température'),('froid','usage par temps frais'),
               ('terrasse','usage sur une terrasse'),('extérieur','usage extérieur'),
               ('renouvel','date de renouvellement d’un forfait')]
        for word,label in rules:
            if word in t and label not in self.topics:self.topics.append(label)
        self.topics=self.topics[-8:]
    def clear(self):
        for w in self.guests.values():w.sample.clear();w.history.clear();w.anchor=None;w.anchors.clear()
        self.guests.clear();self.active=None;self.topics.clear()
    def view(self):
        return [{'speaker_id':w.key,'declared_name':w.name,'persistent':False,'scope':'call/speaker',
                 'active':w.key==self.active,'turns':len(w.history)//2,
                 'reference_count':len(w.anchors),'voice_ready':w.anchor is not None} for w in self.guests.values()]
