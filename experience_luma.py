"""Point de vue de Luma, privé à une voix reconnue, après confirmation du tour par Basira."""
import hashlib
import json
import sqlite3
from contextlib import closing

from affect_state import GROUPS, initial_experience_state

GROUPES = ("mood", *GROUPS, "beliefs")


def preparer(db):
    db.execute("""CREATE TABLE IF NOT EXISTS points_de_vue (
        profil TEXT NOT NULL, appel TEXT NOT NULL, tour TEXT NOT NULL, base INTEGER NOT NULL,
        proposition TEXT NOT NULL, sources TEXT NOT NULL, job TEXT, revision INTEGER,
        statut TEXT NOT NULL DEFAULT 'attente', PRIMARY KEY(profil,appel,tour), UNIQUE(profil,revision))""")
    db.execute("CREATE INDEX IF NOT EXISTS points_en_attente ON points_de_vue(statut,profil)")


def identifiants(avis):
    for groupe in GROUPES:
        elements = [avis.get(groupe)] if groupe == "mood" else avis.get(groupe, [])
        for element in elements:
            if isinstance(element, dict):
                yield from element["evidence_ids"]
                yield from element["counter_evidence_ids"]


def dernier(db, profil):
    return db.execute("""SELECT revision,proposition,sources FROM points_de_vue
        WHERE profil=? AND statut='confirme' ORDER BY revision DESC LIMIT 1""",(profil,)).fetchone()


def contexte(fichier, profil, appel, tour, paroles, rappels):
    with closing(sqlite3.connect(fichier)) as db:
        previous = dernier(db, profil)
    etat = initial_experience_state()
    sources = {}
    if previous:
        revision, proposition, archive = previous
        etat.update(json.loads(proposition), revision=revision, actor_id="luma",
                    source="deepseek-flash", epistemic_status="interpretation")
        etat.pop("base_revision", None)
        for src in json.loads(archive):
            sources[src["id"]]={k:src[k] for k in ("id","texte","type")}
    for source in rappels:
        sources[source["id"]] = {"id":source["id"],"texte":source["texte"],"type":source.get("type","rappel_basira")}
    cle = hashlib.sha256(json.dumps([profil,appel,tour]).encode()).hexdigest()[:24]
    courant = "parole_"+cle
    sources[courant] = {"id":courant, "texte":paroles[:1600], "type":"parole_du_tour"}
    return {"etat_precedent":etat,"preuves":list(sources.values())}


def proposer(db, profil, appel, tour, avis, preuves):
    if avis is None:
        return
    if "beliefs" not in avis:
        previous = dernier(db, profil)
        avis = {**avis, "beliefs":json.loads(previous[1]).get("beliefs",[]) if previous else []}
    cites = set(identifiants(avis))
    sources = [p for p in preuves if p["id"] in cites]
    if {p["id"] for p in sources} != cites:
        return
    db.execute("""INSERT INTO points_de_vue(profil,appel,tour,base,proposition,sources)
        VALUES(?,?,?,?,?,?) ON CONFLICT(profil,appel,tour) DO NOTHING""",
        (profil,appel,tour,avis["base_revision"],json.dumps(avis,ensure_ascii=False),json.dumps(sources,ensure_ascii=False)))


def confirmer(fichier, profil, job):
    with closing(sqlite3.connect(fichier)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT rowid,base,sources FROM points_de_vue
            WHERE profil=? AND job=? AND statut='attente'""",(profil,job)).fetchone()
        if not row:
            return
        prior = dernier(db,profil)
        revision = prior[0] if prior else 0
        if revision != row[1]:
            db.execute("UPDATE points_de_vue SET statut='depassee' WHERE rowid=?",(row[0],))
            return
        sources = json.loads(row[2])
        for p in sources:
            if p.get("type")=="parole_du_tour":
                p.update(type="parole_confirmee", job=job)
        db.execute("""UPDATE points_de_vue SET statut='confirme',revision=?,sources=? WHERE rowid=?""",
            (revision+1,json.dumps(sources,ensure_ascii=False),row[0]))
