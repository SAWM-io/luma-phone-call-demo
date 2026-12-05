"""A live conversation preference, separate from speaker identity and private memory."""
import re
from identite import simple

def desired_language(text,current='fr',*,allow_greeting=True):
    current=current if current in {'fr','en'} else 'fr'
    if not isinstance(text,str):return current
    text=' '.join(simple(text).split()).strip(' .!?')
    # Quoted documents and history never call this function. Do not interpret
    # a reported or negated language mention as the person's current request.
    if re.search(r"\b(?:il|elle|on) (?:m'a dit|a demande)|\b(?:ne .{0,30}pas|don't|do not|not to)\b",text):return current
    for code,word in (('en',r'anglais|english'),('fr',r'francais|french')):
        lang='(?:'+word+')'
        polite=r"please|s'il (?:te|vous) plait"
        call_suffix=r'for (?:the )?rest of (?:this|the) (?:call|conversation)|for (?:this|the) (?:call|conversation)|from now on'
        patterns=(
            r"^(?:oui[, ]+|ok[, ]+|yes[, ]+|please[, ]+|s'il te plait[, ]+|s'il vous plait[, ]+)?(?:je (?:prefere|voudrais|veux|souhaite) (?:qu'on |que l'on |que nous |que tu |que vous )?(?:parle[rsz]?|parlions|repond[ersz]+)(?: en)? |(?:on|nous) (?:peut |pourrait )?parl(?:e|er|ons)(?: en)? |(?:parle|parlez|reponds|repondez)(?:[ -]moi|[ -]nous)?(?: en)? )"+lang+r"(?:\b|$)",
            r"^(?:can|could|would) (?:we|you) (?:please )?(?:speak|talk|reply|answer|respond)(?: to me)?(?: in)? "+lang+r"(?:\b|$)",
            r"^(?:let's |let us |please )?(?:speak|talk|reply|answer|respond)(?: in)? "+lang+r"(?:\b|$)",
            r"^"+lang+r"(?:(?:,\s*|\s+)(?:"+polite+r"))?$",
            # A bare preference can refer to English tea or French toast. Only
            # a complete language preference (with an optional call/polite
            # suffix) controls this conversation.
            r"^(?:i (?:prefer|would like|want) (?:to (?:speak|talk)(?: in)? )?)"+lang+r"(?:[, ]+(?:"+polite+'|'+call_suffix+r"))?$",
        )
        if any(re.search(p,text) for p in patterns):return code
    if not allow_greeting:return current
    if re.fullmatch(r"(?:hello|hi|hey)[,! ]+(?:how are you|how's it going)(?: today)?",text):return 'en'
    if re.fullmatch(r"(?:bonjour|salut)[,! ]+(?:comment (?:ca va|vas-tu|allez-vous)|ca va)",text):return 'fr'
    return current
