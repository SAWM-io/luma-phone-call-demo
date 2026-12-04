"""Optional, evidence-backed SAWM interpretations; no emotional rule engine.

These are model assessments of a fictional character, never measured feelings,
clinical diagnoses, or ODVL scores. The module has no I/O, clock, random source,
Cloud call or action authority. The caller checkpoints its deterministic edits.
"""
from __future__ import annotations

import copy

ACTOR_IDS = ("player", "aya", "noor", "kael")
SCHEMA = "basira-experience-state/v1"
GROUPS = ("feelings", "tendencies", "imprints")
OPTIONAL_GROUPS = ("beliefs",)
MAX_ITEMS = 3
MAX_TEXT = 400
MAX_HISTORY = 100

PROMPT_CONTRACT = """
À chaque décision, réévalue aussi ton état d'expérience à partir des observations
et des souvenirs autorisés : humeur du moment, ressentis envers quelqu'un,
tendances que tu infères de ton vécu, expériences qui te marquent. Cet examen
fait partie de la décision, même si ton geste est simplement de parler ou d'attendre.
Rends experience_state avec un snapshot sourcé lorsque tu peux proposer une
nouvelle évaluation, ou null lorsque tu n'as pas matière à la mettre à jour.
Il n'est pas attendu que tu ressentes quelque chose ou que ton état change à
chaque décision : ne remplis pas les catégories pour satisfaire le format.
Ces textes sont tes interprétations révisables, pas des faits prouvés ni des
mesures de conscience. Aucun score d'amour, de peur ou de traumatisme n'est
attendu. ODVL ordonne les preuves ; ni son rang ni son score ne sont une émotion.
previous_experience_state est une ancienne hypothèse de ton personnage. Elle ne
constitue aucune preuve supplémentaire et ne remplace pas allowed_evidence_ids.
Une affirmation entendue reste rapportée, même répétée. Plusieurs rappels du même
souvenir ne sont pas plusieurs événements indépendants. Ne transforme pas une
ancienne délibération, une intention ou une explication non vérifiée en fait vécu.
Une tendance n'est pas une personnalité initiale. Ne conclus pas à une habitude
sans expériences distinctes qui l'appuient. Une expérience marquante n'est pas
un diagnostic clinique. Un cadeau, une blessure ou une parole n'impose aucune
attitude. Une observation ultérieure peut te conduire à revoir ton interprétation.
Tu peux aussi formuler beliefs : des croyances révisables sur la situation,
avec leurs preuves et contre-preuves, sans les promouvoir en faits établis.
Compare les souvenirs historiques au contexte actuel : une ancienne observation
peut être dépassée. Cette projection locale ne crée pas une assertion native TSST.
Lorsque experience_state n'est pas null, fournis un snapshot COMPLET au format :
{"base_revision":0,"mood":null,"feelings":[],"tendencies":[],"imprints":[],"beliefs":[]}.
Copie la revision de previous_experience_state dans base_revision, ou 0 si aucun
état n'existe. Chaque texte est un objet {"text":"interprétation concise",
"target":null,"evidence_ids":["identifiant autorisé"],"counter_evidence_ids":[]}.
mood est null ou un tel objet ; chaque liste contient au plus trois objets.
text fait au plus 400 caractères. target est null ou l'identifiant d'un AUTRE
personnage du groupe, seulement si pertinent. Cite au moins une preuve fournie,
intègre les contre-preuves pertinentes dans counter_evidence_ids, et ne cite pas
le même identifiant en appui et en contre-preuve. Les citations peuvent seulement
venir de allowed_evidence_ids. Conserve dans le snapshot ce que tu affirmes encore,
avec des preuves actuellement fournies ; null et listes vides retirent les
interprétations courantes correspondantes sans effacer leur historique. Si tu
n'as pas matière à faire cette mise à jour, donne experience_state:null : cela
conserve l'ancienne projection datée, sans déclarer un retour au calme. L'omission
de cette annexe a le même effet, mais null rend explicite l'absence de mise à jour.
Pour compatibilité, beliefs peut être omis : cela conserve la projection de
croyances précédente, datée, sans réaffirmer ses preuves ; beliefs:[] la retire.
""".strip()


class _Invalid(ValueError):
    def __init__(self, path, reason):
        self.path, self.reason = path, reason


def _invalid(path, reason):
    raise _Invalid(path, reason)


def _diagnostic(path, reason):
    return {"schema": "basira-experience-validation/v1", "code": "invalid_experience_state",
            "path": path, "reason": reason}


def initial_experience_state():
    """An absence of assessments is not a neutral personality or a calm mood."""
    return {"schema": SCHEMA, "revision": 0, "mood": None,
            "feelings": [], "tendencies": [], "imprints": [], "beliefs": []}


def _references(value, allowed, path, required=False):
    if not isinstance(value, list):
        _invalid(path, "Les citations doivent former une liste.")
    if required and not value:
        _invalid(path, "Une interprétation doit citer au moins un souvenir fourni et vérifié.")
    if len(value) > len(allowed):
        _invalid(path, "La liste contient trop de citations ou des doublons.")
    seen = set()
    for identifier in value:
        if not isinstance(identifier, str) or identifier not in allowed:
            _invalid(path, "Une citation ne fait pas partie des preuves autorisées de cette décision.")
        if identifier in seen:
            _invalid(path, "Un même souvenir ne peut pas compter plusieurs fois.")
        seen.add(identifier)
    return list(value)


def _assessment(raw, allowed, actor_id, actor_ids, path):
    if not isinstance(raw, dict):
        _invalid(path, "L’interprétation doit être un objet.")
    if set(raw) - {"text", "target", "evidence_ids", "counter_evidence_ids"}:
        _invalid(path, "Un champ de l’interprétation n’est pas autorisé.")
    text = raw.get("text")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= MAX_TEXT:
        _invalid(path + ".text", "L’interprétation doit contenir de 1 à 400 caractères.")
    target = raw.get("target")
    if target is not None and (not isinstance(target, str) or target not in actor_ids or target == actor_id):
        _invalid(path + ".target", "La cible doit être un autre personnage du groupe, ou null.")
    support = _references(raw.get("evidence_ids"), allowed, path + ".evidence_ids", required=True)
    counter = _references(raw.get("counter_evidence_ids", []), allowed, path + ".counter_evidence_ids")
    if set(support) & set(counter):
        _invalid(path + ".counter_evidence_ids", "Une preuve ne peut pas être citée simultanément en appui et en contre-preuve.")
    return {"text": text.strip(), "target": target, "evidence_ids": support,
            "counter_evidence_ids": counter}


def parse_experience_state(raw, evidence, actor_id, actor_ids=ACTOR_IDS):
    """Validate an optional complete snapshot independently from the core action.

    None means no update. Invalid enrichment returns only a bounded diagnostic;
    it never raises a validation error that could block a valid physical action.
    Citation validation proves source membership/integrity, not semantic truth.
    """
    if raw is None:
        return None, None
    try:
        if not isinstance(raw, dict):
            _invalid("experience_state", "L’annexe doit être un objet complet ou null.")
        fields = {"base_revision", "mood", *GROUPS}
        if not fields.issubset(raw) or set(raw) - fields - set(OPTIONAL_GROUPS):
            _invalid("experience_state", "Le snapshot doit contenir base_revision, mood, feelings, tendencies et imprints ; beliefs est facultatif.")
        revision = raw["base_revision"]
        if type(revision) is not int or revision < 0:
            _invalid("experience_state.base_revision", "La révision de départ doit être un entier positif ou nul.")
        if not isinstance(actor_id, str) or actor_id not in actor_ids:
            _invalid("experience_state", "Le personnage propriétaire n’est pas autorisé.")
        allowed = {row["evidence_id"] for row in evidence or []
                   if isinstance(row, dict) and row.get("integrity_verified") is True
                   and isinstance(row.get("evidence_id"), str)}
        result = {"base_revision": revision, "mood": None}
        if raw["mood"] is not None:
            result["mood"] = _assessment(raw["mood"], allowed, actor_id, actor_ids, "experience_state.mood")
        for group in (*GROUPS, *(key for key in OPTIONAL_GROUPS if key in raw)):
            rows = raw[group]
            if not isinstance(rows, list) or len(rows) > MAX_ITEMS:
                _invalid("experience_state." + group, "La liste doit contenir de zéro à trois interprétations.")
            result[group] = [_assessment(row, allowed, actor_id, actor_ids, f"experience_state.{group}[{i}]")
                             for i, row in enumerate(rows)]
            identities = [(row["text"], row["target"]) for row in result[group]]
            if len(set(identities)) != len(identities):
                _invalid("experience_state." + group, "La liste répète la même interprétation.")
        return result, None
    except _Invalid as error:
        return None, _diagnostic(error.path, error.reason)


def apply_experience_state(actor, decision, event):
    """Commit a validated interpretation only after the real event is memorized.

    Call under the world's existing state lock. A monotonic base revision makes
    both retries and old concurrent snapshots harmless, even after old history
    entries have been trimmed. History is a display projection; the durable
    decision/event journals remain the complete audit source.
    """
    def finish(status, **details):
        decision["experience_state_application"] = {"status": status, **details}
        return status == "applied"

    raw = decision.get("experience_state")
    if raw is None:
        return finish("not_provided")
    if decision.get("status") != "completed" or event.get("memory_status") != "completed":
        return finish("awaiting_confirmation")
    if (not actor.get("id") or decision.get("actor_id") != actor["id"]
            or event.get("actor_id") != actor["id"]
            or not decision.get("id") or decision.get("event_id") != event.get("id")
            or not isinstance(event.get("timestamp"), str) or not event["timestamp"]):
        return finish("scope_mismatch")
    current = actor.get("experience_state") or initial_experience_state()
    if (not isinstance(current, dict) or type(current.get("revision")) is not int
            or current["revision"] < 0):
        return finish("invalid_previous_state")
    if current.get("decision_id") == decision["id"]:
        return finish("replayed", revision=current["revision"])
    normalized, diagnostic = parse_experience_state(raw, decision.get("evidence", []), actor["id"])
    if diagnostic:
        decision["experience_state_diagnostic"] = diagnostic
        return finish("invalid")
    if normalized["base_revision"] != current["revision"]:
        return finish("superseded", expected_revision=current["revision"],
                      proposal_revision=normalized["base_revision"])
    snapshot = {
        "schema": SCHEMA, "revision": current["revision"] + 1,
        "actor_id": actor["id"], "source": "SAWM", "epistemic_status": "interpretation",
        "decision_id": decision["id"], "event_id": event["id"],
        "event_timestamp": event["timestamp"], "event_turn": event.get("turn"),
        "observed_turn": decision.get("observed_turn"),
        "odvl_role": "evidence_order", "odvl_status": decision.get("odvl_status"),
        "evidence_order": copy.deepcopy(decision.get("evidence_order", [])),
        **{key: copy.deepcopy(normalized[key]) for key in ("mood", *GROUPS)},
        # An old client omitting this optional category makes no new claim.
        "beliefs": copy.deepcopy(normalized.get("beliefs", current.get("beliefs", []))),
    }
    if "beliefs" in normalized:
        snapshot["beliefs_assessed_at"] = {"decision_id": decision["id"], "event_id": event["id"],
                                           "event_timestamp": event["timestamp"]}
    elif current.get("beliefs_assessed_at"):
        snapshot["beliefs_assessed_at"] = copy.deepcopy(current["beliefs_assessed_at"])
    previous_values = {key: copy.deepcopy(current.get(key, [] if key in OPTIONAL_GROUPS else None))
                       for key in ("mood", *GROUPS, *OPTIONAL_GROUPS)}
    next_values = {key: snapshot[key] for key in ("mood", *GROUPS, *OPTIONAL_GROUPS)}
    snapshot["replaces_revision"] = current["revision"]
    snapshot["changed"] = previous_values != next_values
    # Keeping an empty snapshot records an explicit withdrawal, not calmness.
    actor["experience_state"] = snapshot
    history = actor.get("experience_history")
    history = history if isinstance(history, list) else []
    actor["experience_history"] = [*history, copy.deepcopy(snapshot)][-MAX_HISTORY:]
    return finish("applied", revision=snapshot["revision"])
