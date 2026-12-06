"""A live conversation preference, separate from speaker identity and private memory."""
import re
from identite import simple

_QUOTED=re.compile(r'"[^"\n]*"|«[^»]*»|“[^”]*”|(?<!\w)\x27(?:[^\x27\n]|(?<=\w)\x27(?=\w))+\x27(?!\w)')


def _spoken_words(text):
    return ' '.join(simple(_QUOTED.sub(' ',text[:2000])).split()).strip(' .!?') if isinstance(text,str) else ''


def requested_language(text):
    """An explicit current request only, independent of the current language."""
    text=_spoken_words(text)
    if not text:return None
    # Quoted documents and history never call this function. Do not interpret
    # a reported or negated language mention as the person's current request.
    for code,word in (('en',r'anglais|english'),('fr',r'francais|french')):
        lang='(?:'+word+')'
        polite=r"please|s'il (?:te|vous) plait"
        call_suffix=r'for (?:the )?rest of (?:this|the) (?:call|conversation)|for (?:this|the) (?:call|conversation)|from now on'
        patterns=(
            # A natural capability-style question is a request to change how
            # this call proceeds. Ordinary nouns ('English tea') do not match.
            r"^(?:(?:oui|ok|s'il te plait|s'il vous plait)[, ]+)?"
            r"(?:(?:est[- ]ce que )?(?:tu|vous|on|nous) (?:peux|pouvez|pourrais|pourriez|peut|pourrait|pouvons|pourrions)|"
            r"(?:peux[- ]tu|pouvez[- ]vous|pourrais[- ]tu|pourriez[- ]vous|peut[- ]on|pourrait[- ]on)) "
            r"(?:(?:me|nous) )?(?:parler|repondre|discuter|echanger)(?: en)? "+lang+r"(?:\b|$)",
            r"^(?:oui[, ]+|ok[, ]+|yes[, ]+|please[, ]+|s'il te plait[, ]+|s'il vous plait[, ]+)?(?:je (?:prefere|voudrais|veux|souhaite) (?:qu'on |que l'on |que nous |que tu |que vous )?(?:parle[rsz]?|parlions|repond[ersz]+)(?: en)? |(?:on|nous) (?:peut |pourrait )?parl(?:e|er|ons)(?: en)? |(?:parle|parlez|reponds|repondez)(?:[ -]moi|[ -]nous)?(?: en)? )"+lang+r"(?:\b|$)",
            r"^(?:can|could|would) (?:we|you) (?:please )?(?:speak|talk|reply|answer|respond)(?: to me)?(?: in)? "+lang+r"(?:\b|$)",
            r"^(?:let's |let us |please )?(?:speak|talk|reply|answer|respond)(?: in)? "+lang+r"(?:\b|$)",
            r"^(?:(?:can|could|would) (?:we|you) (?:please )?|let's |let us |please )(?:switch|change)(?: (?:our|the) (?:call|conversation))? to "+lang+r"(?:\b|$)",
            r"^"+lang+r"(?:(?:,\s*|\s+)(?:"+polite+r"))?$",
            # A bare preference can refer to English tea or French toast. Only
            # a complete language preference (with an optional call/polite
            # suffix) controls this conversation.
            r"^(?:i (?:prefer|would like|want) (?:to (?:speak|talk)(?: in)? )?)"+lang+r"(?:[, ]+(?:"+polite+'|'+call_suffix+r"))?$",
        )
        for pattern in patterns:
            match=re.search(pattern,text)
            if match is None:continue
            # Only negation/reporting of THIS request is relevant. A separate
            # business clause ('the lamp does not last') must not cancel an
            # explicit request that preceded it.
            if re.search(r"\b(?:ne .{0,30}pas|don't|do not|not to|never)\b",text[:match.end()]):continue
            suffix=text[match.end():]
            if re.match(r"^[, :;\s]*(?:(?:but|mais) )?(?:not now|pas maintenant)\b",suffix):continue
            if re.match(r"^[, :;\s]*(?:(?:a|avait) (?:dit|demande|ecrit)|disait|"
                        r"(?:(?:he|she|they|i|you|the client) )?(?:said|asked|wrote))\b",suffix):continue
            return code
    return None


def desired_language(text,current='fr',*,allow_greeting=True):
    current=current if current in {'fr','en'} else 'fr'
    requested=requested_language(text)
    if requested:return requested
    if not allow_greeting:return current
    text=_spoken_words(text)
    if re.fullmatch(r"(?:hello|hi|hey)[,! ]+(?:how are you|how's it going)(?: today)?",text):return 'en'
    if re.fullmatch(r"(?:bonjour|salut)[,! ]+(?:comment (?:ca va|vas-tu|allez-vous)|ca va)",text):return 'fr'
    return current
