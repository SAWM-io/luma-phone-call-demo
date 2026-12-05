"""Per-call speaker worlds. Only an enrolled profile can open persistent private memory."""
from dataclasses import dataclass,field
import secrets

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
    def guest(self,vector,name=None,conflict=False,force_new=False):
        found=None
        if vector is not None and not force_new:
            ranked=sorted(((max(sum(a*b for a,b in zip(vector,ref)) for ref in (w.anchors or [w.anchor])),w) for w in self.guests.values() if w.anchor is not None),key=lambda x:x[0],reverse=True)
            if ranked and ranked[0][0]>=.70 and (len(ranked)==1 or ranked[0][0]-ranked[1][0]>=.06):found=ranked[0][1]
        if found is None and vector is None and self.active in self.guests and not force_new:found=self.guests[self.active]
        if found is None:
            found=Monde('speaker_'+secrets.token_hex(5),name,vector,conflict_owner=conflict)
            self.guests[found.key]=found
        if name:found.name=name
        if found.anchor is None and vector is not None:found.anchor=vector
        if vector is not None:
            if not found.anchors:found.anchors=[found.anchor]
            if max(sum(a*b for a,b in zip(vector,ref)) for ref in found.anchors)<.995:
                found.anchors=(found.anchors+[vector])[-3:]
        found.conflict_owner=found.conflict_owner or conflict
        self.active=found.key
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
                 'active':w.key==self.active,'turns':len(w.history)//2} for w in self.guests.values()]
