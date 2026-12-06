"""Déclarations spontanées au téléphone. Une déclaration ne vérifie jamais une voix."""
import re
import unicodedata

CONTACT_EXEMPLE = "Camille"
_QUOTED=re.compile(r'"[^"\n]*"|«[^»]*»|“[^”]*”|(?<!\w)\x27(?:[^\x27\n]|(?<=\w)\x27(?=\w))+\x27(?!\w)')
_EN_NON_NAMES=set('yes no okay understood right fine good well great happy sad sorry ready interested '
    'available tired excited pleased delighted here there back calling listening speaking talking '
    'looking trying going doing taking having being not nobody someone somebody anyone everybody '
    'a an the this that it his her their your our my friend colleague brother sister mother father '
    'wife husband son daughter partner customer client doctor teacher engineer seller manager '
    'important necessary possible expensive cheap lamp table desk budget document phone with from '
    'about for to in at of and but because just only really very sure certain unsure '
    'i you we they he she who what why how which where when mine yours ours theirs myself yourself english french'.split())


def _live_declaration(text,match):
    """Exclude quoted/reported self-introductions and third-party roleplay."""
    prefix=re.split(r'[.!?;\n]|\b(?:but|mais)\b',simple(text[:match.start()]))[-1]
    if re.search(r"\b(?:said|says|told|asked|wrote|quoted|reported)|"
                 r"\b(?:will|would|might|could) (?:say|tell|introduce)|"
                 r"\b(?:a|avait|ai|avais) (?:dit|demande|ecrit)|"
                 r"\b(?:disait|citait|racontait)|\bintroduce (?!myself\b)|\bpresenter (?!moi\b)",prefix):return False
    suffix=simple(text[match.end():])
    return not re.match(r"\s*[, :;-]?\s*(?:(?:he|she|they|i|you|the client) (?:said|asked|wrote)|"
                        r"(?:a|avait) (?:dit|demande|ecrit)|disait(?:-il|-elle)?)\b",suffix)


def simple(text):
    return "".join(ch for ch in unicodedata.normalize("NFD",text.casefold()) if not unicodedata.combining(ch)).replace("’","'")


def motif_prenom(attendu):
    """Variantes de transcription circonscrites au prénom demandé."""
    nom = simple(attendu)
    motif = re.escape(nom).replace(r"\ ", r"[ -]+").replace(r"\-", r"[ -]+")
    # C et K sont homophones devant a, o et u (par exemple Camille / Kamille).
    motif = re.sub(r"^[ck](?=[aou])", "[ck]", motif)
    # Le q translittéré devant une consonne admet des graphies en k,
    # avec ou/u/o et parfois un e muet final.
    if re.search(r"(?:ou|u|o)[qk](?=[bcdfghjklmnpqrstvwxz])", nom):
        motif = re.sub(r"(?:ou|u|o)[qk](?=[bcdfghjklmnpqrstvwxz])", "(?:ou|u|o)[qk]", motif)
        if re.search(r"[bcdfghjklmnpqrstvwxz]e?$", nom):
            motif = motif.removesuffix("e") + "e?"
    return motif


def meme_prenom(a, b):
    return re.fullmatch(motif_prenom(b), simple(a)) is not None


def nom_declare(word):
    if re.fullmatch(r"chat\s*gpt",word,re.I):return "ChatGPT"
    words=word.split()
    return " ".join([words[0].title(),*words[1:]])


def identite_declaree(texte, attendu=CONTACT_EXEMPLE, *, reponse_prenom=False):
    texte = _QUOTED.sub(' ',texte[:4000].replace("’","'").replace("‘","'")).strip()
    norm = simple(texte)
    family = r"(?:sa|son|un|une|le|la) (?:frere|soeur|sœur|mere|pere|ami\w*|collegue|fils|fille|conjoint\w*|femme|mari)"
    target = motif_prenom(attendu) + r"(?![-']?[^\W\d_])"
    relationships=r'(?:brother|sister|mother|father|friend|colleague|son|daughter|partner|wife|husband)'
    denials=(r"\b(?:je (?:ne )?suis (?:pas|plus)|(?:ce |c')?n?'?est pas|c'est pas) (?:moi[,]? )?"+target+r"\b",
             r"\b(?:je suis|c'est|vous avez) "+family+r"\b",
             r"\b(?:ce n'est pas|c'est pas) (?:lui|elle|moi)\b",
             r"\b(?:quelqu'un d'autre (?:a l'appareil|au telephone)|(?:il|elle) (?:n'est pas|est pas) (?:ici|la|disponible)|vous (?:avez fait|faites) (?:un )?faux numero)\b",
             r"\b(?:i(?: am|'m) (?:not|no longer)|this (?:is not|isn't)) "+target+r"\b",
             r"\bi(?: am|'m) (?:his|her|their|your) "+relationships+r"\b",
             r"\bi(?: am|'m) "+motif_prenom(attendu)+r"'s "+relationships+r"\b")
    denied=any(_live_declaration(norm,match) for pattern in denials for match in re.finditer(pattern,norm))
    # Preserve case for ambiguous « je suis ... » forms (e.g. « je suis intéressé »).
    attendu_brut = re.escape(attendu.replace("’", "'")).replace(r"\ ", r"[ -]+").replace(r"\-", r"[ -]+")
    # Keep a spelled initialism attached to the declared name (e.g. Chat GPT),
    # without consuming the ordinary words that follow a first name.
    name_expr = r"(" + attendu_brut + r"(?![-']?[^\W\d_])|[^\W\d_]+(?:[-'][^\W\d_]+)*(?:\s+(?:(?-i:[A-Z]{2,8})|gpt)(?![^\W\d_]))?)"
    blocked = set("a ah ai allez allo alors assez aussi avec bien bon bonjour bonsoir ca ce cela chez comme comment content contente curieux curieuse d dans de demande depuis disponible du elle en encore enchante enchantee fatigue fatiguee fan heureux ici il interesse interessee interessees interesses interesses justement l la le les leur lui ma mais me merci mon moi n ne non nous on ou oui pas persuade peut plutot pour pret prete ravi ravie sa satisfait satisfaite son sur tellement toujours tres tu un une vous vrai vraiment votre ok okay entendu parfait super cool top exact genial normal normalement possible important necessaire fini termine".split())
    found = None
    for m in re.finditer(r"\b(je m'appelle|mon pr[ée]nom (?:est|c'est)|moi[,]? c'est|ici c'est|c'est|je suis|ici|my name is|i am|i'm|this is)\s+" + name_expr,texte,re.I):
        marker, word = simple(m.group(1)), m.group(2)
        word_normal = simple(word)
        if (word_normal in blocked or word_normal in _EN_NON_NAMES or len(word_normal)<2
                or not _live_declaration(texte,m)):
            continue
        english=marker in {"my name is","i am","i'm","this is"}
        # A possessive identifies another person's relation, not the speaker's
        # own name. Bare 'this is...' may also introduce a person or an object.
        if english and (word_normal.endswith("'s") or
                re.match(r"\s+(?:is|was|said|says|asked|told|'s)\b",simple(texte[m.end():]))):continue
        if marker=='this is' and not re.match(r"\s+(?:speaking|on the (?:phone|line))\b",simple(texte[m.end():])):continue
        explicit = marker in {"je m'appelle","mon prenom est","mon prenom c'est","moi, c'est","moi c'est","ici c'est","my name is"}
        # Avoid interpreting a profession, adjective, third party or object as a speaker.
        if not (explicit or word[0].isupper() or meme_prenom(word,attendu) or
                (reponse_prenom and re.match(r"\s*(?:[.!?,]|$)",texte[m.end():]))):
            continue
        found = nom_declare(word)
    lone = re.fullmatch(r"\s*"+name_expr+r"(?:\s+(?:[àa] l'appareil|speaking|on the (?:phone|line)))?[\s.!?,]*",texte,re.I) if reponse_prenom else None
    if (not found and lone and len(lone.group(1))>=2 and simple(lone.group(1)) not in blocked and simple(lone.group(1)) not in _EN_NON_NAMES
            and not simple(lone.group(1)).endswith("'s")):
        found=nom_declare(lone.group(1))
    if denied:
        return {"decision":"autre","prenom":found if found and not meme_prenom(found,attendu) else None}
    return {"decision":("meme" if meme_prenom(found,attendu) else "autre") if found else "aucune","prenom":found}
