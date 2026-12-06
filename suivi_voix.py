"""Score current audio against every within-call voice reference. No calibrated probabilities."""
import math
from itertools import islice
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


def _unit_reference(value):
    try:
        vector=tuple(float(x) for x in islice(value,513))
        if (1<=len(vector)<=512 and all(math.isfinite(x) for x in vector)
                and .999<sum(x*x for x in vector)<1.001):return vector
    except (TypeError,ValueError,OverflowError):pass
    return None


def learn_owner_reference(vector,canonical,references,guests=(),*,voiced_ms=0,verified=False):
    """Retain coherent within-call variants after a complete verified clean turn.

    The caller owns raw-mixture/handoff checks. This helper never grants identity,
    lowers thresholds, changes the native canonical or learns through a weak
    intermediate reference. Refusal returns a copy without mutating its input.
    """
    try:existing=list(references)
    except TypeError:return []
    # Application references are already bounded; keep that invariant even if
    # an internal caller accidentally supplies a longer history.
    if len(existing)>4:existing=[existing[0],*existing[-3:]]
    if (verified is not True or type(voiced_ms) not in (int,float)
            or not math.isfinite(voiced_ms) or voiced_ms<2000):return existing
    current=_unit_reference(vector);native=_unit_reference(canonical)
    if current is None or native is None or len(current)!=len(native):return existing
    checked=[_unit_reference(ref) for ref in existing]
    if any(ref is None or len(ref)!=len(native) for ref in checked):return existing
    if checked and checked[0]!=native:return existing
    owner_refs=checked or [native]
    if resemblance(current,[native])<MATCH:return existing
    if comparer(current,owner_refs,guests)['candidate']!='owner':return existing
    if resemblance(current,owner_refs)>=.995:return existing
    return [native,*(owner_refs[1:]+[current])[-3:]]
