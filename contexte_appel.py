"""Bounded, attributed speech from this call, separate from personal memory.

Only final user speech and server-registered assistant sentences acknowledged as
fully played are exposed. A generated answer alone is never shared context.
All methods are synchronous so one application's event loop can update a call
without an extra worker, model request, disk write or await on the audio path.
"""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import re
import secrets
import unicodedata


def _normal(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.casefold().replace('’', "'"))
                   if not unicodedata.combining(c))


_PAST = re.compile(
    r"\b(?:souven\w*|souvi\w*|memoire|historique|flashback|rappel\w*|rememor\w*|"
    r"remember\w*|recall|memory|history|yesterday|(?:last|previous|older) (?:calls?|conversations?)|"
    r"hier|avant-hier|autre appel|ancien\w* (?:appels?|dialogues?|echanges?|conversations?)|"
    r"(?:dernier\w*|precedent\w*) (?:appels?|dialogues?|echanges?|conversations?)|"
    r"derniere fois|(?:semaine|mois|annee) derniere?|"
    r"il y a (?:(?:environ|pres de|plus de|moins de) )?"
    r"(?:\d+|un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|quelques|plusieurs) "
    r"(?:jours?|semaines?|mois|ans?|annees?)|"
    r"(?:(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|few|several) )?"
    r"(?:days?|weeks?|months?|years?) ago|"
    r"(?:last|previous|past) (?:(?:\d+|few|several|one|two|three) )?(?:days?|weeks?|months?|years?)|"
    r"earlier this (?:week|month|year)|"
    r"a l'epoque|avant cet appel)\b"
)
_CALENDAR = re.compile(
    r"\b(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}\b|"
    r"\b\d{1,2}[/.-]\d{1,2}[/.-](?:\d{2}|\d{4})\b|"
    r"\b(?:en|depuis|avant|apres|au|le|du) (?:19|20)\d{2}\b|"
    r"\b\d{1,2}(?:er)? (?:janvier|fevrier|mars|avril|mai|juin|juillet|aout|"
    r"septembre|octobre|novembre|decembre)\b"
)
_SHIFT = re.compile(r"\b(?:autre sujet|changeons de sujet|rien a voir|nouvelle question|"
                    r"parlons (?:plutot|maintenant) de|a propos d'autre chose|another topic|new topic)\b")
_ACK = re.compile(
    r"(?:oui|non|d'accord|ok|okay|merci|parfait|tres bien|bien compris|exactement|"
    r"tout a fait|je vois|c'est clair|c'est cool|oui[,]? je (?:vous|t')?\s*ecoute|"
    r"je (?:vous|t')?\s*ecoute|on continue|continuons|reprenons|"
    r"je (?:reprends le fil|prends le relais)|a mon tour|(?:vous|tu) m'entendez bien)"
    r"[\s.!?,…;]*"
)
_REFERENCE = re.compile(
    r"\b(?:on (?:parlait|discutait|en etait)|repren\w*|je continue|continuons|"
    r"la suite|ce (?:meme )?(?:point|dossier|sujet|projet|choix|qu')|"
    r"(?:(?:the|this) )?same (?:case|project|topic|matter)|cette (?:date|question|idee)|"
    r"cet (?:element|echange)|prochaine etape|(?:il|elle) (?:disait|proposait|vient de)|"
    r"(?:il|elle) (?:a|avait) (?:dit|propose|demande|parle)|"
    r"l'(?:autre|invite|interlocuteur|individu)|"
    r"(?:qu'a|qu'avait|qu'est-ce qu'il|qu'est-ce qu'elle)|et pour|donc)\b"
)
_SCOPED_REFERENCE = re.compile(r"\b(?:ce (?:meme )?(?:dossier|sujet|projet|point)|"
                               r"(?:(?:the|this) )?same (?:case|project|topic|matter))\b")
_REFERENCE_ATTRIBUTES = set('meme same case project topic matter projet pour for this the that and its '
    'give tell again please amount condition associated associe associee associes associees '
    'montant budget redonne redonnez redonner precise preciser retrouve'.split())
_STOP = set("a au aux avec ce ces cet cette de des du dans en et est le la les l un une d "
            "mon ma mes ton ta tes son sa ses notre nos votre vos leur leurs je tu il elle on nous "
            "vous ils elles me te se moi toi qui que quoi quel quelle quels quelles dont ou comme "
            "pour par sur sous pas ne plus bien alors oui non ca cela c parle parler parlait "
            "parlais discuter discutait dire dit avait fait etre sommes suis etes sont avais "
            "peux peut veux voudrais demande donne concernant rapport reprends reprenons reprendre "
            "continue continuer continuons fil relais sujet point question dossier chose bonjour "
            "salut merci allo maintenant donc encore juste avant apres ici ensemble suite "
            "prochaine etape celui celle ceux celles etait vient proposait proposaient propose pendant "
            "autre invite interlocuteur individu personne "
            "compris entends entend entendu ecoute dites dire m t n s qu c est".split())


def _terms(text):
    return {w for w in re.findall(r"[^\W\d_]+", _normal(text)) if len(w) > 2 and w not in _STOP}


def historical_request(text):
    """Explicit past/old-episode wording, independent of shared topic overlap.

    A bare calendar date may instead be a future appointment. Keep that existing
    conservative continuation guard separate from a request for old episodes.
    """
    return isinstance(text,str) and bool(_PAST.search(_normal(text.strip()[:2000])))


@dataclass
class _Sentence:
    turn_id: str
    text: str
    sequence: int
    signature: str
    played: bool = False


class FilAppel:
    """One call's shared conversational thread, never a personal evidence store.

    ``propose`` returns ``None`` when it cannot register a sentence. This is an
    intentionally nonfatal outcome: synthesis may continue, but that sentence
    cannot enter shared context without a retained opaque playback token.
    """

    def __init__(self, *, max_events=48, max_chars=12000, max_pending=48,
                 utterance_limit=2000, max_segments=128, max_turns=1024):
        limits = (max_events, max_chars, max_pending, utterance_limit, max_segments, max_turns)
        if any(type(n) is not int or n < 1 for n in limits):
            raise ValueError('Call context limits must be positive integers.')
        self.max_events = min(max_events, 256)
        self.max_chars = min(max_chars, 131072)
        self.max_pending = min(max_pending, 256)
        self.utterance_limit = min(utterance_limit, 2000, self.max_chars)
        self.max_segments = min(max_segments, 512)
        self.max_turns = min(max_turns, 8192)
        self.clear()

    def clear(self):
        self._events = []
        self._threads = OrderedDict()
        self._speaker_names = {}
        self.on_event = None
        self.on_attribution = None
        self._segments = OrderedDict()
        self._by_text = {}
        # Turn metadata is not evicted. At capacity, new turn registrations are
        # refused rather than replaying previously discarded/user-recorded turns.
        self._turns = {}
        self._sequence = 0
        self._trimmed = self._refused = self._discarded = 0

    def _text(self, text):
        return text.strip().replace('\x00', '')[:self.utterance_limit] if isinstance(text, str) else ''

    def _turn(self, turn_id):
        if not isinstance(turn_id, str) or not turn_id or len(turn_id) > 100:
            return None
        if turn_id not in self._turns:
            if len(self._turns) >= self.max_turns:
                self._refused += 1
                return None
            self._turns[turn_id] = {'user_seen': False, 'discarded': False}
        return self._turns[turn_id]

    def _append(self, event):
        self._events.append(event)
        self._events.sort(key=lambda row: row['sequence'])
        if event['role']=='user':
            key=event['speaker_id']
            if key not in self._threads:self._threads[key]=[]
            self._threads[key].append(dict(event))
            self._threads.move_to_end(key)
            self._threads[key]=self._threads[key][-24:]
            while sum(len(r['text']) for r in self._threads[key])>8000:self._threads[key].pop(0)
            while len(self._threads)>9:
                old,_=self._threads.popitem(last=False);self._speaker_names.pop(old,None)
        while (len(self._events) > self.max_events or
               sum(len(row['text']) for row in self._events) > self.max_chars):
            self._events.pop(0)
            self._trimmed += 1
        if self.on_event is not None:
            try:self.on_event(dict(event))
            except Exception:pass

    def name_speaker(self,speaker_id,label):
        """Apply a declared name to one stable temporary voice, never owner proof."""
        if (not isinstance(speaker_id,str) or not speaker_id.startswith('speaker_live_')
                or not isinstance(label,str) or not label.strip()):return []
        label=label.strip()[:80];changed=[]
        for row in self._heard_users():
            if row['verified']:continue
            changes={}
            if row['speaker_id']==speaker_id:changes['label']=label
            if row.get('attribution')=='continuity_pending' and row.get('candidate_speaker_id')==speaker_id:
                changes['candidate_label']=label
            if changes and self._revise_user(row['turn_id'],changes):changed.append(row['turn_id'])
        if changed:
            self._speaker_names[speaker_id]=label
            while len(self._speaker_names)>9:self._speaker_names.pop(next(iter(self._speaker_names)))
        return changed

    def threads(self,query='',exclude_turn=None,max_speakers=9,max_quotes=4):
        """Quoted call facts only: no inferred personal profile or invented summary."""
        terms=_terms(query) if isinstance(query,str) else set()
        out=[];groups=OrderedDict()
        for row in sorted((row for rows in self._threads.values() for row in rows),key=lambda row:row['sequence']):
            key=row.get('candidate_speaker_id') if row.get('attribution')=='continuity_pending' else row['speaker_id']
            groups.setdefault(key,[]).append(row);groups.move_to_end(key)
        for key,rows in groups.items():
            rows=sorted(rows,key=lambda row:row['sequence'])
            heard=[r for r in rows if r['turn_id']!=exclude_turn]
            if not heard:continue
            recent=heard[-max_quotes:]
            ranked=sorted(heard,key=lambda r:(len(terms&_terms(r['text'])),r['sequence']),reverse=True)
            selected=[]
            for row in (ranked[:max_quotes] if terms else recent):
                if row not in selected:selected.append(row)
            selected.sort(key=lambda r:r['sequence'])
            keywords={}
            for row in heard:
                for word in _terms(row['text']):keywords[word]=keywords.get(word,0)+1
            pending=any(r.get('attribution')=='continuity_pending' for r in heard)
            last=heard[-1]
            out.append({'speaker_id':key,'label':self._speaker_names.get(key,last.get('candidate_label',last['label'])),
                        'topics':sorted(keywords,key=lambda w:(-keywords[w],w))[:8],
                        'quotes':[{**r,**({'actual_speaker_id':r['speaker_id']} if r.get('attribution')=='continuity_pending' else {})} for r in selected],
                        'scope':'call/shared','provisional':pending or not any(r['verified'] for r in heard),
                        'has_provisional_attributions':pending,'identity_authorization':False})
        count=max(0,min(max_speakers,9))
        return out[-count:] if count else []

    def _heard_users(self):
        rows={}
        for source in (self._events,*self._threads.values()):
            for row in source:
                if row['role']=='user':rows.setdefault(row['turn_id'],row)
        return sorted(rows.values(),key=lambda row:row['sequence'])

    def _heard_user(self,turn_id):
        return next((row for row in self._heard_users() if row['turn_id']==turn_id),None)

    @staticmethod
    def _association(row,speaker_id,label):
        return (row.get('role')=='user' and row.get('delivery')=='heard' and row.get('source')=='live_call'
                and row.get('verified') is False and row.get('speaker_id') in {'unknown','uncertain','unassigned'}
                and row.get('label') in {'Voix non attribuée','Interlocuteur non attribué'}
                and isinstance(speaker_id,str) and 1<=len(speaker_id)<=100
                and (speaker_id=='owner' or speaker_id.startswith('speaker_'))
                and isinstance(label,str) and bool(label.strip()) and len(label.strip())<=80)

    def _revise_user(self,turn_id,changes,remove=()):
        row=self._heard_user(turn_id);turn=self._turns.get(turn_id)
        if row is None or turn is None or not turn.get('user_seen'):return False
        revised=dict(row)
        for key in remove:revised.pop(key,None)
        revised.update(changes)
        if revised==row:return False
        revision=max(turn.get('attribution_revision',0),row.get('attribution_revision',0))+1
        revised['attribution_revision']=revision;turn['attribution_revision']=revision
        for actual in self._events:
            if actual['role']=='user' and actual['turn_id']==turn_id:actual.clear();actual.update(revised)
        for key,rows in list(self._threads.items()):
            rows[:]=[old for old in rows if old['turn_id']!=turn_id]
            if not rows:self._threads.pop(key,None)
        rows=self._threads.setdefault(revised['speaker_id'],[]);rows.append(dict(revised))
        rows.sort(key=lambda actual:actual['sequence'])
        rows[:]=rows[-24:]
        while sum(len(actual['text']) for actual in rows)>8000:rows.pop(0)
        while len(self._threads)>9:
            old,_=self._threads.popitem(last=False);self._speaker_names.pop(old,None)
        if self.on_attribution is not None:
            try:self.on_attribution(dict(revised))
            except Exception:pass
        return True

    def associate_user(self,turn_id,speaker_id,label):
        """Attach a conversational hypothesis, never an actual/verified identity."""
        row=self._heard_user(turn_id)
        if row is None or not self._association(row,speaker_id,label):return False
        if row.get('attribution')=='continuity_pending':return False
        return self._revise_user(turn_id,{'candidate_speaker_id':speaker_id,'candidate_label':label.strip(),
                                        'attribution':'continuity_pending'})

    def clear_association(self,turn_id):
        """Revoke a provisional hypothesis while retaining the actual heard words."""
        row=self._heard_user(turn_id)
        if row is None or row.get('attribution')!='continuity_pending' or row['verified']:return False
        return self._revise_user(turn_id,{},('candidate_speaker_id','candidate_label','attribution'))

    def _retag_thread(self,turn_id,speaker_id,label,verified,recognition=None):
        target=None
        for key,rows in list(self._threads.items()):
            for row in list(rows):
                if row['turn_id']==turn_id:
                    rows.remove(row);target=dict(row)
            if not rows:self._threads.pop(key,None)
        if target is not None:
            target.update(speaker_id=speaker_id,label=label,verified=verified)
            if recognition:target['recognition']=recognition
            rows=self._threads.setdefault(speaker_id,[]);rows.append(target)
            rows.sort(key=lambda r:r['sequence'])
            self._threads[speaker_id]=rows[-24:]
            while len(self._threads)>9:self._threads.popitem(last=False)

    def bind_audio(self, turn_id, digest):
        """Keep the first finalized audio identity for the lifetime of this turn."""
        turn = self._turn(turn_id)
        if turn is None:
            return False
        return turn.setdefault('audio_digest', digest) == digest

    def user(self, turn_id, speaker_id, label, text, verified=False, source='live_call',*,
             candidate_speaker_id=None,candidate_label=None,attribution=None,attribution_revision=0):
        """Record one final input per turn; repeats cannot rename its speaker."""
        if source not in {'live_call','separated_audio'}:return False
        text = self._text(text)
        if not text or not isinstance(speaker_id, str) or not speaker_id:
            return False
        turn = self._turn(turn_id)
        if turn is None or turn['user_seen']:
            return False
        turn['user_seen'] = True
        self._sequence += 1
        row={'sequence': self._sequence, 'turn_id': turn_id,
                      'speaker_id': speaker_id[:100],
                      'label': label.strip()[:80] if isinstance(label, str) and label.strip() else 'Voix non attribuée',
                      'role': 'user', 'text': text, 'verified': verified is True and source=='live_call',
                      'source': source, 'delivery': 'heard'}
        # Restoring a trusted shared snapshot may retain the optional hypothesis;
        # these fields still cannot change actual speaker or verification.
        if attribution=='continuity_pending' and self._association(row,candidate_speaker_id,candidate_label):
            row.update(candidate_speaker_id=candidate_speaker_id,candidate_label=candidate_label.strip(),attribution=attribution)
        if type(attribution_revision) is int and 0<attribution_revision<=2147483647:
            row['attribution_revision']=attribution_revision;turn['attribution_revision']=attribution_revision
        self._append(row)
        return True

    def _remove_segment(self, token):
        sentence = self._segments.pop(token)
        self._by_text.pop((sentence.turn_id, sentence.signature), None)

    def relabel_user(self, turn_id, speaker_id, label, verified=False):
        """Change attribution only for an unnamed, unverified heard utterance.

        The caller must supply native proof for the complete original audio.
        This changes shared-call labels, never personal records or speech text.
        """
        if not verified or not isinstance(speaker_id,str) or not isinstance(label,str):return False
        row=self._heard_user(turn_id)
        if row is not None:
            if (row['verified'] or row['source']!='live_call' or row['delivery']!='heard'
                    or row['label'] not in {'Voix non attribuée','Interlocuteur non attribué'}):return False
            return self._revise_user(turn_id,{'speaker_id':speaker_id[:100],'label':label[:80],'verified':True},
                                     ('candidate_speaker_id','candidate_label','attribution'))
        return False

    def relabel_guest_user(self, turn_id, speaker_id, label):
        """Apply exact-audio local continuity without declaring a verified identity."""
        if not isinstance(speaker_id,str) or not speaker_id.startswith('speaker_') or not isinstance(label,str):return False
        row=self._heard_user(turn_id)
        if row is not None:
            if (row['verified'] or row['source']!='live_call' or row['delivery']!='heard'
                    or row['label'] not in {'Voix non attribuée','Interlocuteur non attribué'}):return False
            return self._revise_user(turn_id,{'speaker_id':speaker_id[:100],'label':label[:80],
                'verified':False,'recognition':'local_guest'},('candidate_speaker_id','candidate_label','attribution'))
        return False

    def propose(self, turn_id, text):
        """Register server-known generated speech; registration does not expose it."""
        text = self._text(text)
        if not text:
            return None
        turn = self._turn(turn_id)
        if turn is None or turn['discarded']:
            return None
        signature = hashlib.sha256(text.encode()).hexdigest()
        existing = self._by_text.get((turn_id, signature))
        if existing is not None:
            return existing
        while sum(not s.played for s in self._segments.values()) >= self.max_pending:
            token = next(t for t, s in self._segments.items() if not s.played)
            self._remove_segment(token)
            self._refused += 1
        while len(self._segments) >= self.max_segments:
            self._remove_segment(next(iter(self._segments)))
        token = secrets.token_urlsafe(24)
        self._sequence += 1
        self._segments[token] = _Sentence(turn_id, text, self._sequence, signature)
        self._by_text[(turn_id, signature)] = token
        return token

    def delivered(self, token):
        """Promote a registered, undiscarded sentence once, after full playback."""
        if not isinstance(token, str):
            return False
        sentence = self._segments.get(token)
        if sentence is None or sentence.played:
            return False
        turn = self._turns.get(sentence.turn_id)
        if turn is None or turn['discarded']:
            return False
        sentence.played = True
        self._append({'sequence': sentence.sequence, 'turn_id': sentence.turn_id,
                      'speaker_id': 'luma', 'label': 'Luma', 'role': 'assistant',
                      'text': sentence.text, 'verified': False,
                      'source': 'live_call', 'delivery': 'played'})
        return True

    def discard(self, turn_id, keep_delivered=True):
        """Cancel pending speech, retaining heard inputs and played speech by default."""
        turn = self._turn(turn_id)
        if turn is None:
            return 0
        turn['discarded'] = True
        removed = 0
        for token, sentence in list(self._segments.items()):
            if sentence.turn_id == turn_id and (not sentence.played or not keep_delivered):
                self._remove_segment(token)
                removed += 1
        if not keep_delivered:
            self._events = [r for r in self._events
                            if r['turn_id'] != turn_id or r['role'] != 'assistant']
        self._discarded += removed
        return removed

    def context(self, exclude_turn=None, max_events=16):
        if type(max_events) is not int or max_events < 1:
            return []
        rows = [r for r in self._events if r['turn_id'] != exclude_turn]
        return [dict(row) for row in rows[-min(max_events, self.max_events):]]

    def continues(self, text):
        """Conservative follow-up hint; never bypass an explicit historical request."""
        if not isinstance(text, str) or not text.strip():
            return False
        text = text.strip()[:2000]
        normalized = _normal(text)
        if historical_request(text) or _CALENDAR.search(normalized) or _SHIFT.search(normalized):
            return False
        previous = self.context(max_events=8)
        # The server may already have registered this turn before routing it.
        if previous and previous[-1]['role'] == 'user' and _normal(previous[-1]['text']) == normalized:
            previous.pop()
        if not previous:
            return False
        if _ACK.fullmatch(normalized):
            return True
        terms = _terms(text)
        prior = set().union(*(_terms(row['text'] + ' ' + row['label']) for row in previous[-6:]))
        overlap = terms & prior
        if _SCOPED_REFERENCE.search(normalized):
            # A reference to the same dossier may ask for new attributes without
            # repeating most topic words. Generic attributes alone are no topic
            # evidence, and a new named place/person closes this shortcut.
            topics=overlap-_REFERENCE_ATTRIBUTES
            names={_normal(word) for word in re.findall(r'\b[A-ZÀ-Ü][^\W\d_]+',text)}
            new_names=names-_STOP-_REFERENCE_ATTRIBUTES-prior
            return bool(topics and not new_names)
        if terms and overlap and len(overlap) / len(terms) >= .6:
            return True
        return bool(not terms and _REFERENCE.search(normalized))

    def snapshot(self):
        """Metadata only; safe to include in stage logs without conversation text."""
        return {'events': len(self._events),
                'user_events': sum(r['role'] == 'user' for r in self._events),
                'played_events': sum(r['role'] == 'assistant' for r in self._events),
                'characters': sum(len(r['text']) for r in self._events),
                'pending_segments': sum(not s.played for s in self._segments.values()),
                'segment_records': len(self._segments), 'tracked_turns': len(self._turns),
                'trimmed_events': self._trimmed, 'refused_registrations': self._refused,
                'discarded_segments': self._discarded,
                'max_events': self.max_events, 'max_characters': self.max_chars}
