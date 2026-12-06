"""Bounded shared-call topic hints built from literal heard/played quotations.

This module performs no inference API call, private lookup, voice authorization,
or disk access. Topic names/statuses are revisable routing hints, not facts.
"""
from collections import OrderedDict
import hashlib
import math
import re
import unicodedata

from contexte_appel import historical_request
from langues import requested_language


def _norm(text):
    return ''.join(c for c in unicodedata.normalize('NFD',text.casefold().replace('’',"'"))
                   if not unicodedata.combining(c))


_STOP=set(('a au aux avec ce ces cet cette de des du dans en et est le la les l un une d mon ma mes '
    'ton ta tes son sa ses notre nos votre vos leur leurs je tu il elle on nous vous ils elles me te se '
    'moi toi qui que quoi quel quelle quels quelles dont ou comme pour par sur sous pas ne plus bien '
    'alors oui non ca cela c parle parler dit dire dis avait avais avons avons-nous peux peut veux '
    'voudrais aimerais savoir demande donne redonne dire voir faire c est cette meme sujet point dossier '
    'projet question chose bonjour salut merci allo maintenant donc encore juste ici suite reprendre '
    'reprends reprenons continuer continue ensuite finalement fait actually correction rectification attends '
    'the a an this that these those for with and or but is '
    'are was were i you he she we they my our your me us what which who how please can could would '
    'want like tell give again same case project topic matter thanks thank done good all yes no it its').split())
_ALIASES={word:'invoice' for word in ('facture','factures','invoice','invoices','billing','bill')}
_ALIASES.update({word:'termination' for word in ('resiliation','resilier','termination','terminate','cancellation','cancel')})
_ALIASES.update({'forfaits':'forfait','budgets':'budget','montants':'montant','conditions':'condition'})
_GENERIC_NAMES=set(_ALIASES.values())|{'budget','montant','condition','aujourd','today','hier',
    'yesterday','actuel','current','ancien','older','previous','closed'}
_NAME_GRAMMAR=_STOP|{'peut','pouvez','pourrais','pourrait','pourriez','voulez','voudrais','voudrait',
    'voudriez','dois','doit','devrais','devrait','devriez','sommes','etes','avez','aurais','aurait','auriez','t'}
_ACK=re.compile(r"^(?:oui|non|ok|okay|merci|merci beaucoup|parfait|d'accord|bien compris|tres bien|yes|no|thanks|thank you|understood|all right)[ .!?,]*$")
_CLOSE=re.compile(r"^(?:non[, ]+)?(?:c'est (?:tout )?bon|tout est bon|c'est tout|c'est regle|"
    r"on en reste la|on a fini|on s'arrete la|that's all|all good|we're done|that is all)"
    r"(?:[, ]+(?:merci|merci beaucoup|pour moi|thank you|thanks))*[ .!?,]*$|"
    r"^(?:le |ce |la |cette |the )?(?:dossier|sujet|projet|facture|case|topic|invoice)"
    r"(?: [\w-]+){0,3} (?:est|is) (?:clos|cloture|regle|termine|closed|settled)[ .!?,]*$")
_REOPEN=re.compile(r"\b(?:reprenons|reprends|rouvr\w*|reouvr\w*|reopen|revisit|finalement|en fait|actually|correction|rectification)\b")
_REFERENCE=re.compile(r"\b(?:ce (?:meme )?(?:dossier|sujet|point|contrat)|la suite|repren\w*|"
    r"same (?:case|project|topic|matter)|et (?:pour|la|le)|and (?:the|for))\b")
_OLD=re.compile(r"\b(?:ancien\w*|precedent\w*|clos|cloture\w*|older|previous|old|closed)\b")
_CURRENT=re.compile(r"\b(?:actuel\w*|aujourd(?:'| )hui|maintenant|today|current|now)\b")
_COMPARE=re.compile(r"\b(?:compar\w*|difference|versus|both|les deux)\b")
_OTHER=re.compile(r"\b(?:a (?:dit|propose|demande)|proposition de|l'autre|said|proposed|other speaker)\b")
_PRIVATE={'profile','owner_profile','memories','private_memory','audio','pcm','raw_pcm','embedding','vector','voiceprint'}
_ATTR={'speaker_id','label','verified','provisional','recognition','attribution_state','candidate_id',
       'candidate_speaker_id','candidate_name','candidate_label','candidate_score','speaker_candidate','name_candidate'}
_LANGUAGE_WORDS=set(('oui ok yes please s il te vous plait je prefere voudrais veux souhaite que qu on l nous '
    'tu est ce peux pouvez pourrais pourriez peut pourrait pouvons pourrions me parler repondre discuter '
    'echanger parle parles parlez parlions parlons reponds repondez repond en anglais francais english french '
    'can could would we you speak talk reply answer respond to in let us lets switch change our the '
    'call conversation for rest of this from now i prefer want like a partir de maintenant pour '
    'le la cet cette appel reste continuer continue language langue').split())


def _pure_language(text):
    # The detector accepts a request prefix so that a mixed business question
    # can also choose a language. Only a complete control clause is topic-free.
    return bool(requested_language(text) and
                set(re.findall(r'[^\W_]+',_norm(text)))<=_LANGUAGE_WORDS)


def _routing_text(text):
    if not requested_language(text) or _pure_language(text):return text
    for match in re.finditer(r'\b(?:anglais|francais|english|french)\b',_norm(text)):
        # Normalization preserves positions for the ordinary request grammar.
        # Retain every business word following the explicit control prefix.
        prefix=text[:match.end()]
        if _pure_language(prefix):return text[match.end():].lstrip(' ,;:.!?')
    return text


def _terms(text):
    words=re.findall(r'[^\W_]+(?:-[^\W_]+)*',_norm(text))
    return {_ALIASES.get(word,word) for word in words if len(word)>2 and word not in _STOP and not word.isdigit()}


def _control(text):
    text=re.sub(r'«[^»]*»|“[^”]*”|"[^"]*"',' ',text)
    normalized=' '.join(_norm(text).split()).strip(' .!?,')
    if re.search(r"\b(?:a dit|a ecrit|said|wrote|the document says)\b",normalized):return ''
    return normalized


def _past(text):return historical_request(text) or bool(_OLD.search(_norm(text)))


def _identifiers(text):
    return {word for word in re.findall(r'[^\W_]+(?:[-/][^\W_]+)*',_norm(text))
            if any(char.isalpha() for char in word) and any(char.isdigit() for char in word)}


class DossiersAppel:
    def __init__(self,*,max_topics=8,max_events=200):
        if type(max_topics) is not int or type(max_events) is not int or min(max_topics,max_events)<1:
            raise ValueError('Positive topic/event limits required.')
        self.max_topics=min(max_topics,8);self.max_events=min(max_events,200)
        self.clear()

    def clear(self):
        self._events=OrderedDict();self._topics=OrderedDict();self._active=None;self._active_sequence=-1

    def _names(self,text):
        speakers=set().union(*(_terms(row.get('label','')) for row in self._events.values())) if self._events else set()
        return {_ALIASES.get(_norm(word),_norm(word)) for word in re.findall(r'\b[A-ZÀ-Ü][^\W_]*(?:-[^\W_]+)*',text)
                if not all(part in _NAME_GRAMMAR for part in _norm(word).split('-'))}-speakers-{'luma'}-_GENERIC_NAMES

    def _rank(self,query):
        terms=_terms(query);names=self._names(query);comparing=bool(_COMPARE.search(_norm(query)))
        ranked=[]
        for key,topic in self._topics.items():
            common=terms&topic['terms']
            if not common:continue
            if names and topic['names'] and not (names&topic['names'] if comparing else names<=topic['names']):continue
            score=4*len(names&topic['names'])+len(common)
            ranked.append((score,topic['sequence'],key))
        return [key for _,_,key in sorted(ranked,reverse=True)]

    def _select(self,query):
        ranked=self._rank(query)
        if ranked:return ranked[:2] if _COMPARE.search(_norm(query)) else ranked[:1]
        normalized=_control(query)
        if self._active in self._topics and (_ACK.fullmatch(normalized) or _CLOSE.fullmatch(normalized) or
                _REFERENCE.search(normalized) and not self._names(query)):
            return [self._active]
        return []

    def _new_topic(self,row):
        terms=_terms(row['text']);names=self._names(row['text'])
        if not terms:return None
        anchors=names or terms
        key='topic_'+hashlib.sha256(' '.join(sorted(anchors)).encode()).hexdigest()[:16]
        if key not in self._topics:
            if len(self._topics)>=self.max_topics:
                victims=[k for k,t in self._topics.items() if k!=self._active and t['status']=='closed']
                victim=next(iter(victims or [k for k in self._topics if k!=self._active]),self._active)
                self._topics.pop(victim,None)
            self._topics[key]={'topic_id':key,'label':' / '.join(sorted(anchors)[:4]),'terms':set(),
                'names':set(),'status':'ongoing','sequence':row['sequence'],'status_sequence':-1,'status_turn':None}
        return key

    @staticmethod
    def _attribution(row):
        result={}
        for key in _ATTR:
            value=row.get(key)
            if isinstance(value,str):result[key]=value[:100]
            elif type(value) is bool:result[key]=value
            elif type(value) in (float,int) and math.isfinite(value):result[key]=value
        return result

    def observe(self,row):
        if (not isinstance(row,dict) or _PRIVATE.intersection(row) or row.get('scope') not in (None,'call/shared')
                or (row.get('role'),row.get('delivery')) not in {('user','heard'),('assistant','played')}
                or row.get('source') not in {'live_call','separated_audio'}):return False
        text=row.get('text');turn=row.get('turn_id');seq=row.get('sequence');revision=row.get('attribution_revision',0)
        if (not isinstance(text,str) or not text.strip() or len(text)>65536 or not isinstance(turn,str) or not 1<=len(turn)<=160
                or type(seq) is not int or not 0<=seq<1_000_000_000 or type(revision) is not int or not 0<=revision<1_000_000_000):return False
        text=text.strip().replace('\x00','');key=(seq,turn,row['role'],text)
        old=self._events.get(key)
        if old is not None:
            if revision<=old['attribution_revision']:return False
            old.update(self._attribution(row));old['attribution_revision']=revision
            return True
        event={'sequence':seq,'turn_id':turn,'role':row['role'],'delivery':row['delivery'],
               'source':row['source'],'text':text[:4000],'attribution_revision':revision,
               'scope':'call/shared','identity_authorization':False,**self._attribution(row)}
        language_only=row['role']=='user' and _pure_language(text)
        routing=_routing_text(text);control=_control(routing);selected=self._select(routing)
        if row['role']=='assistant':topic=self._active if self._active in self._topics else None
        elif language_only:topic=self._active if self._active in self._topics else None
        else:topic=next(iter(selected),None) or self._new_topic({**event,'text':routing})
        event['topic_id']=topic;self._events[key]=event
        while len(self._events)>self.max_events:self._events.popitem(last=False)
        if topic is None or language_only:return True
        item=self._topics[topic]
        if row['role']=='user':
            item['terms'].update(_terms(routing));item['terms']=set(sorted(item['terms'])[:64])
            item['names'].update(self._names(routing));item['names']=set(sorted(item['names'])[:12])
            if seq>=item['status_sequence']:
                if control and _CLOSE.fullmatch(control):
                    item.update(status='closed',status_sequence=seq,status_turn=turn)
                elif item['status']=='closed' and control and _REOPEN.search(control):
                    item.update(status='reopened',status_sequence=seq,status_turn=turn)
            if seq>=self._active_sequence:self._active=topic;self._active_sequence=seq
        item['sequence']=max(item['sequence'],seq);self._topics.move_to_end(topic)
        return True

    def plan(self,query,speaker_id=None):
        query=query if isinstance(query,str) else '';language_only=_pure_language(query)
        query=_routing_text(query);control=_control(query)
        closing=bool(control and _CLOSE.fullmatch(control));ack=bool(control and _ACK.fullmatch(control))
        historical=False if language_only else _past(query)
        selected=([self._active] if self._active in self._topics else []) if language_only else self._select(query)
        closed=any(self._topics[key]['status']=='closed' for key in selected)
        intent='language' if language_only else 'closure' if closing else 'acknowledgment' if ack else 'history' if historical else 'followup' if selected else 'new_topic'
        return {'scope':'call/shared','intent':intent,'focus':'history' if historical else 'closed' if closed or closing else 'current',
                'topic_ids':selected,'include_closed':bool(historical or closed or closing),
                'historical':bool(historical),'read':bool(query.strip() and not(closing or ack or language_only)),
                'speaker_id':speaker_id,'cross_speaker':bool(_OTHER.search(_norm(query))),
                'query_terms':[] if language_only else sorted(_terms(query))[:32],'heuristic':True}

    query_plan=plan

    def context(self,query='',speaker_id=None):
        plan=self.plan(query,speaker_id);selected=plan['topic_ids']
        if not query.strip():selected=[self._active] if self._active in self._topics else []
        out=[]
        for key in selected:
            topic=self._topics[key]
            quotes=[dict(row) for row in self._events.values() if row['topic_id']==key]
            if plan['historical']:
                terms=_terms(query)
                quotes.sort(key=lambda row:(_past(row['text']),len(_terms(row['text'])&terms),row['sequence']),reverse=True)
                quotes=quotes[:8]
            else:quotes=sorted(quotes,key=lambda row:row['sequence'])[-8:]
            quotes.sort(key=lambda row:row['sequence'])
            for quote in quotes:quote['text']=quote['text'][:1200]
            out.append({'topic_id':key,'label':topic['label'],'status':topic['status'],'scope':'call/shared',
                        'quotes':quotes,'status_turn_id':topic['status_turn'],'heuristic':True})
        return out

    def filter_evidence(self,rows,query,speaker_id=None):
        plan=self.plan(query,speaker_id)
        if not plan['read'] or not isinstance(rows,(list,tuple)):return []
        query=_routing_text(query)
        wanted=_terms(query)
        selected=[self._topics[key] for key in plan['topic_ids']]
        selected_terms=set().union(*(topic['terms'] for topic in selected)) if selected else set()
        selected_names=set().union(*(topic['names'] for topic in selected)) if selected else self._names(query)
        eligible=[]
        for index,row in enumerate(rows[:200]):
            if not isinstance(row,dict) or _PRIVATE.intersection(row):continue
            if not(row.get('scope')=='call/shared' or row.get('shared') is True or
                   row.get('origin')=='basira_call' and row.get('identity_authorization') is False):continue
            if not isinstance(row.get('text'),str) or not row['text'].strip():continue
            eligible.append((index,row))
        def attributed_names(row):
            return set().union(*(_terms(row.get(field,'')) if isinstance(row.get(field),str) else set()
                                 for field in ('label','candidate_label')))
        people=set().union(*(attributed_names(row) for _,row in eligible),
                           *(attributed_names(row) for row in self._events.values()))
        requested_people=wanted&people
        topical_names=selected_names-people
        identifiers=_identifiers(query) or {word for word in selected_names if _identifiers(word)}
        scored=[]
        for index,row in eligible:
            text=row['text'];attribution=attributed_names(row)
            terms=_terms(text)|attribution;names=self._names(text)-people
            # Extra people, brands or markers do not contradict a matching
            # topic. Disjoint named topics and explicit different identifiers
            # still fail before an exact-query semantic match can be used.
            if topical_names and names and not(names&topical_names):continue
            row_ids=_identifiers(text)
            if identifiers and row_ids and not row_ids<=identifiers:continue
            if requested_people and not(requested_people&attribution):continue
            overlap=terms&(wanted|selected_terms)
            exact=row.get('query_match') is True
            if not overlap and not exact:continue
            if topical_names and not(terms&topical_names) and not exact:continue
            past=_past(text);current=bool(_CURRENT.search(_norm(text)))
            score=len(terms&wanted)+len(terms&selected_terms)+4*len(terms&selected_names)
            if plan['historical'] and past:score+=10
            if not plan['historical'] and _CURRENT.search(_norm(query)) and current:score+=10
            scored.append((score,index,dict(row),past,current))
        if not _COMPARE.search(_norm(query)):
            if plan['historical'] and any(item[3] for item in scored):scored=[item for item in scored if not item[4] or item[3]]
            elif _CURRENT.search(_norm(query)) and any(item[4] for item in scored):scored=[item for item in scored if item[4] or not item[3]]
        return [item[2] for item in sorted(scored,key=lambda item:(-item[0],item[1]))[:12]]

    def snapshot(self):
        return {'events':len(self._events),'topics':len(self._topics),'max_events':self.max_events,'max_topics':self.max_topics}
