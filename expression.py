"""Registres de jeu de Luma et silences remplis, distincts de la parole du client."""
from dataclasses import dataclass
import re
from typing import Literal, get_args

from affect_state import GROUPS, OPTIONAL_GROUPS, initial_experience_state, parse_experience_state
from identite import simple

Ton = Literal["chaleureux","curieux","enthousiaste","empathique","pose","pensif"]
TONS = frozenset(get_args(Ton))


@dataclass(frozen=True)
class Replique:
    texte: str
    ton: Ton = "chaleureux"
    avis: dict | None = None


def contexte_experience(experience):
    """Le serveur fournit ce contexte seulement pour un correspondant autorisé."""
    if not isinstance(experience, dict) or not isinstance(experience.get("preuves"), list):
        return None
    precedent = experience.get("etat_precedent")
    if precedent is None:
        precedent = initial_experience_state()
    if not isinstance(precedent, dict) or type(precedent.get("revision")) is not int or precedent["revision"] < 0:
        return None
    preuves = {}
    for row in experience["preuves"]:
        if not isinstance(row, dict) or row.get("integrity_verified", True) is not True:
            continue
        ident, texte = row.get("id"), row.get("texte")
        if not isinstance(ident, str) or not ident.strip() or not isinstance(texte, str) or not texte.strip():
            continue
        preuve = {"id": ident, "texte": texte.strip()}
        if isinstance(row.get("type"), str):
            preuve["type"] = row["type"]
        if ident in preuves and preuves[ident] != preuve:
            return None
        preuves[ident] = preuve
    if not preuves:
        return None
    etat = {k: precedent.get(k, []) for k in (*GROUPS, *OPTIONAL_GROUPS)}
    etat.update(revision=precedent["revision"], mood=precedent.get("mood"))
    for cle, valeur in (("actor_id","luma"), ("source","deepseek-flash"), ("epistemic_status","interpretation")):
        if precedent.get(cle) == valeur:
            etat[cle] = valeur
    return {"etat_precedent": etat, "preuves": list(preuves.values())}


def avis_valide(avis, experience):
    """L'annexe facultative est soumise au même validateur que les interprétations PNJ."""
    if not experience or not isinstance(avis, dict) or "beliefs" not in avis:
        return None
    if avis.get("base_revision") != experience["etat_precedent"]["revision"]:
        return None
    preuves = [{"evidence_id": p["id"], "integrity_verified": True} for p in experience["preuves"]]
    snapshot, _ = parse_experience_state(avis, preuves, "luma", actor_ids=("luma", "contact"))
    return snapshot


def fin_sujet(heard):
    """Current explicit completion, without inferring a hangup or erasing history."""
    words=simple(heard).strip(' .!,;')
    if '?' in words or re.search(r"\b(?:mais|sauf|but|except)\b",words):return None
    farewell=bool(re.fullmatch(r"(?:(?:parfait|merci|merci beaucoup|c'est tout|tout est bon|j'ai dit parfait)[, ]+)*"
        r"(?:au revoir|bonne journee|bonne soiree|a bientot)(?:[, ]+(?:merci|a vous|egalement))*",words)
        or re.fullmatch(r"(?:(?:perfect|thanks|thank you)[, ]+)*(?:goodbye|bye|have a (?:good|nice) day)",words))
    if farewell:return 'farewell'
    if re.fullmatch(r"(?:non[, ]+)?(?:c'est (?:tout )?bon|c'est tout|tout est bon|on (?:ne )?fait que ca|"
        r"on s'en tient a ca|pas besoin(?: de (?:le )?(?:relire|repeter))?)(?:[, ]+(?:merci|merci beaucoup))*",words):return 'complete'
    if re.fullmatch(r"(?:no[, ]+)?(?:that's all|that is all|all good|no need to (?:read|repeat)(?: it)? again)"
        r"(?:[, ]+(?:thanks|thank you))*",words):return 'complete'
    return None


def refus_net(heard):
    words = simple(heard).strip(" .!,")
    if "?" in words or re.search(r"\b(?:mais|sauf)\b",words):
        return False
    conclusion = r"(?=$|[,.!]|\s+et (?:je |j'|on ))"
    return bool(re.search(r"\b(?:qu'on en reste la|on (?:va |peut )?en reste(?:r)? la|je (?:vais |dois )?(?:raccrocher|vous laisser)|"
                          r"je (?:ne )?veux (?:pas|plus) (?:acheter|de (?:cette )?lampe)(?: du tout)?|"
                          r"(?:cela|ca) (?:ne )?m'interesse pas|(?:ne )?me rappelez (?:pas|plus))"+conclusion,words)
                or re.fullmatch(r"(?:non[, ]+merci|au revoir|merci[, ]+au revoir|je (?:ne )?suis pas interesse[e]?)",words))


def hesitation(heard, last_tone, previous, *, souvenir_retrouve=False, language='fr'):
    """Un son de réflexion court ; aucune lecture ni inférence biométrique."""
    words = simple(heard)
    if re.search(r"\b(?:inquiet\w*|angoiss\w*|fatigu\w*|triste|peur|stress\w*|perdu\w*)\b",words):
        order = ("Hmm…", "Une seconde…", "Attendez…")
    elif souvenir_retrouve:
        order = ("Ah oui…", "Hmm…", "Voyons…")
    elif re.search(r"\b(?:compar\w*|difference|combien|choisir|calcul\w*|laquelle|lequel|conseil\w*|comment)\b",words):
        order = ("Voyons…", "Une seconde…", "Hmm…")
    elif last_tone in ("curieux","enthousiaste"):
        order = ("Voyons…","Hmm…","Attendez…")
    else:
        order = ("Hmm…","Attendez…","Voyons…")
    if language=='en':
        translations={'Hmm…':'Hmm…','Une seconde…':'One second…','Attendez…':'Just a moment…',
                      'Ah oui…':'Ah, yes…','Voyons…':'Let me see…'}
        order=tuple(translations[text] for text in order)
    return order[(order.index(previous)+1)%len(order)] if previous in order else order[0]


# « Je me souviens ... » est du français courant. Bloquer uniquement les explications techniques.
_TECHNIQUE = re.compile(
    r"\b(?:memoire\s+(?:liquide|vectorielle|semantique|episodique|interne)|liquid\s+memory|"
    r"(?:ma|la)\s+base\s+(?:de\s+)?(?:donnees|souvenirs)|"
    r"(?:je (?:consulte|fouille|parcours|sonde|interroge)|je (?:vais|dois) (?:interroger|consulter|fouiller)|dans|selon|d'apres)\s+"
    r"(?:dans\s+)?(?:ma|mon|mes)\s+(?:memoire|donnees|archives)|"
    r"j'interroge (?:ma memoire|mes archives)|(?:je (?:cherche|recherche|fouille|verifie)|je vais (?:chercher|chercher cela|verifier))"
    r"\s+(?:dans|parmi) (?:mes souvenirs|mes donnees|mes archives|ma memoire)|"
    r"(?:mon|le)\s+(?:moteur de rappel|systeme de rappel)|recall_context|embeddings?)\b"
)


def parole_audible(text, *, vie_privee=False):
    """Le journal et la voix reçoivent exactement les mêmes mots."""
    if not isinstance(text,str):
        return ""
    parts = re.split(r"(?<=[.!?…])\s+",text.strip())
    kept = []
    for part in parts:
        normalized = simple(part)
        if _TECHNIQUE.search(normalized) or (not vie_privee and re.search(r"\bbasira\b",normalized)):
            continue
        if part and not any(c in part for c in "{}[]"):
            kept.append(part)
    return " ".join(kept).strip()
