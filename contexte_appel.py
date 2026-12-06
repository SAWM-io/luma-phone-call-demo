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
        self._speaker_names[speaker_id]=label.strip()[:80]
        changed=[]
        for rows in (self._events,*self._threads.values()):
            for row in rows:
                if row['role']=='user' and row['speaker_id']==speaker_id and not row['verified']:
                    row['label']=label.strip()[:80]
                    if row['turn_id'] not in changed:changed.append(row['turn_id'])
        return changed

    def threads(self,query='',exclude_turn=None,max_speakers=9,max_quotes=4):
        """Quoted call facts only: no inferred personal profile or invented summary."""
        terms=_terms(query) if isinstance(query,str) else set()
        out=[]
        for key,rows in self._threads.items():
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
            out.append({'speaker_id':key,'label':self._speaker_names.get(key,heard[-1]['label']),
                        'topics':sorted(keywords,key=lambda w:(-keywords[w],w))[:8],
                        'quotes':[dict(r) for r in selected],
                        'scope':'call/shared','provisional':not any(r['verified'] for r in heard)})
        count=max(0,min(max_speakers,9))
        return out[-count:] if count else []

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

    def user(self, turn_id, speaker_id, label, text, verified=False, source='live_call'):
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
        self._append({'sequence': self._sequence, 'turn_id': turn_id,
                      'speaker_id': speaker_id[:100],
                      'label': label.strip()[:80] if isinstance(label, str) and label.strip() else 'Voix non attribuée',
                      'role': 'user', 'text': text, 'verified': verified is True and source=='live_call',
                      'source': source, 'delivery': 'heard'})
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
        for row in self._events:
            if row['turn_id']!=turn_id or row['role']!='user':continue
            if row['verified'] or row['label'] not in {'Voix non attribuée','Interlocuteur non attribué'}:return False
            row.update(speaker_id=speaker_id[:100],label=label[:80],verified=True)
            self._retag_thread(turn_id,speaker_id[:100],label[:80],True)
            return True
        return False

    def relabel_guest_user(self, turn_id, speaker_id, label):
        """Apply exact-audio local continuity without declaring a verified identity."""
        if not isinstance(speaker_id,str) or not speaker_id.startswith('speaker_') or not isinstance(label,str):return False
        for row in self._events:
            if row['turn_id']!=turn_id or row['role']!='user':continue
            if row['verified'] or row['label'] not in {'Voix non attribuée','Interlocuteur non attribué'}:return False
            row.update(speaker_id=speaker_id[:100],label=label[:80],verified=False,recognition='local_guest')
            self._retag_thread(turn_id,speaker_id[:100],label[:80],False,'local_guest')
            return True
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
