"""Déclarations spontanées au téléphone. Une déclaration ne vérifie jamais une voix."""
import re
import unicodedata

CONTACT_EXEMPLE = "Camille"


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
    texte = texte.strip().replace("’","'")
    norm = simple(texte)
    family = r"(?:sa|son|un|une|le|la) (?:frere|soeur|sœur|mere|pere|ami\w*|collegue|fils|fille|conjoint\w*|femme|mari)"
    target = motif_prenom(attendu) + r"(?![-']?[^\W\d_])"
    denied = bool(re.search(r"\b(?:je (?:ne )?suis (?:pas|plus)|(?:ce |c')?n?'?est pas|c'est pas) (?:moi[,]? )?"+target+r"\b",norm)
                  or re.search(r"\b(?:je suis|c'est|vous avez) "+family+r"\b",norm)
                  or re.search(r"\b(?:ce n'est pas|c'est pas) (?:lui|elle|moi)\b",norm)
                  or re.search(r"\b(?:quelqu'un d'autre (?:a l'appareil|au telephone)|(?:il|elle) (?:n'est pas|est pas) (?:ici|la|disponible)|vous (?:avez fait|faites) (?:un )?faux numero)\b",norm))
    # Preserve case for ambiguous « je suis ... » forms (e.g. « je suis intéressé »).
    attendu_brut = re.escape(attendu.replace("’", "'")).replace(r"\ ", r"[ -]+").replace(r"\-", r"[ -]+")
    # Keep a spelled initialism attached to the declared name (e.g. Chat GPT),
    # without consuming the ordinary words that follow a first name.
    name_expr = r"(" + attendu_brut + r"(?![-']?[^\W\d_])|[^\W\d_]+(?:[-'][^\W\d_]+)*(?:\s+(?:(?-i:[A-Z]{2,8})|gpt)(?![^\W\d_]))?)"
    blocked = set("a ah ai allez allo alors assez aussi avec bien bon bonjour bonsoir ca ce cela chez comme comment content contente curieux curieuse d dans de demande depuis disponible du elle en encore enchante enchantee fatigue fatiguee fan heureux ici il interesse interessee interessees interesses interesses justement l la le les leur lui ma mais me merci mon moi n ne non nous on ou oui pas persuade peut plutot pour pret prete ravi ravie sa satisfait satisfaite son sur tellement toujours tres tu un une vous vrai vraiment votre ok okay entendu parfait super cool top exact genial normal normalement possible important necessaire fini termine".split())
    found = None
    for m in re.finditer(r"\b(je m'appelle|mon pr[ée]nom (?:est|c'est)|moi[,]? c'est|ici c'est|c'est|je suis|ici)\s+" + name_expr,texte,re.I):
        marker, word = simple(m.group(1)), m.group(2)
        word_normal = simple(word)
        if word_normal in blocked or len(word_normal)<2:
            continue
        explicit = marker in {"je m'appelle","mon prenom est","mon prenom c'est","moi, c'est","moi c'est","ici c'est"}
        # Avoid interpreting a profession, adjective, third party or object as a speaker.
        if not (explicit or word[0].isupper() or meme_prenom(word,attendu) or
                (reponse_prenom and re.match(r"\s*(?:[.!?,]|$)",texte[m.end():]))):
            continue
        found = nom_declare(word)
    lone = re.fullmatch(r"\s*"+name_expr+r"(?:\s+[àa] l'appareil)?[\s.!?]*",texte,re.I) if reponse_prenom else None
    if not found and lone and simple(lone.group(1)) not in blocked:
        found=nom_declare(lone.group(1))
    if denied:
        return {"decision":"autre","prenom":found if found and not meme_prenom(found,attendu) else None}
    return {"decision":("meme" if meme_prenom(found,attendu) else "autre") if found else "aucune","prenom":found}
