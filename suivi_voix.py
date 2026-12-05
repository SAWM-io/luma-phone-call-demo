"""Score current audio against every within-call voice reference. No calibrated probabilities."""
import math
from continuite_vocale import MATCH, DIFFERENT

MARGIN = .06
GUEST_MATCH = .66  # Call-local continuity only; persistent owner floor remains .70.


def resemblance(vector, references):
    values = [sum(a*b for a,b in zip(vector,ref)) for ref in references
              if ref is not None and len(ref)==len(vector)] if vector is not None else []
    values = [x for x in values if math.isfinite(x)]
    return max(values) if values else None


def comparer(vector, owner_refs=(), guests=()):
    rows=[]
    score=resemblance(vector,owner_refs)
    if score is not None:
        rows.append({'speaker_id':'owner','score':score,'persistent':True,'identity_conflict':False})
    for world in guests:
        score=resemblance(vector,world.anchors or [world.anchor])
        if score is not None:
            rows.append({'speaker_id':world.key,'score':score,'persistent':False,
                         'identity_conflict':world.conflict_owner,'owner_reference':world.owner_reference})
    # A temporary alias of the verified owner's voice is not a second biometric person.
    ranked=sorted((r for r in rows if not r['identity_conflict'] and not r.get('owner_reference')),key=lambda r:r['score'],reverse=True)
    best=ranked[0] if ranked else None
    margin=best['score']-ranked[1]['score'] if len(ranked)>1 else None
    threshold=GUEST_MATCH if best and not best['persistent'] else MATCH
    match=bool(best and best['score']>=threshold and (margin is None or margin>=MARGIN))
    return {'candidates':sorted(rows,key=lambda r:r['score'],reverse=True),
            'candidate':best['speaker_id'] if match else None,
            'state':'match' if match else 'uncertain',
            'margin':round(margin,4) if margin is not None else None,
            'match_threshold':threshold,'owner_match_threshold':MATCH,'guest_match_threshold':GUEST_MATCH,
            'different_threshold':DIFFERENT,'margin_threshold':MARGIN,
            'score_kind':'cosine_similarity','calibrated_probability':False}
