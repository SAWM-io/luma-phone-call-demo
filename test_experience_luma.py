import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import experience_luma
from expression import Replique
from modele import ErreurGeneration
from serveur import Journal
import test_serveur as telephone


class Stockage(unittest.TestCase):
    def test_confirmation_revision_rejeu_et_purge(self):
        with tempfile.TemporaryDirectory() as tmp:
            j = Journal(Path(tmp))
            def contexte(profil, tour):
                return experience_luma.contexte(j.file,profil,"appel",tour,"Je lis le soir.",[])
            def propose(tour, job, base=0):
                exp = contexte("A",tour)
                avis = {"base_revision":base,"mood":None,"imprints":[],"feelings":[],"tendencies":[],
                    "beliefs":[{"text":"J’essaierais un éclairage doux.", "target":None,
                    "evidence_ids":[exp["preuves"][-1]["id"]],"counter_evidence_ids":[]}]}
                j.save("A","appel",tour,"Je lis le soir.","Je privilégierais une lumière douce.",
                       avis=avis,preuves=exp["preuves"])
                row = j.run("SELECT rowid FROM turns WHERE turn_id=?", (tour,))[0][0]
                j.submitted(row,"A","appel",tour,job)
            propose("un","job1")
            propose("deux","job2")
            self.assertEqual(contexte("A","autre")["etat_precedent"]["revision"],0)
            experience_luma.confirmer(j.file,"B","job1")
            experience_luma.confirmer(j.file,"A","job1")
            experience_luma.confirmer(j.file,"A","job1")
            experience_luma.confirmer(j.file,"A","job2")
            relu = contexte("A","autre")
            self.assertEqual(relu["etat_precedent"]["revision"],1)
            self.assertEqual(relu["etat_precedent"]["source"],"deepseek-flash")
            self.assertEqual(relu["preuves"][0]["type"],"parole_confirmee")
            self.assertNotIn("job",relu["preuves"][0])
            self.assertEqual(contexte("B","autre")["etat_precedent"]["revision"],0)
            self.assertEqual(j.run("SELECT statut FROM points_de_vue WHERE job='job2'"),[("depassee",)])
            j.forget()
            self.assertFalse(j.run("SELECT 1 FROM points_de_vue"))
            self.assertEqual(contexte("A","autre")["etat_precedent"]["revision"],0)


class ContratAPI(unittest.TestCase):
    setUp = telephone.Telephone.setUp
    pick, turn, post = telephone.Telephone.pick, telephone.Telephone.turn, telephone.Telephone.post

    def test_modele_en_panne_puis_reprise(self):
        self.pick()
        self.flash.expression = AsyncMock(side_effect=[
            ErreurGeneration("DeepSeek Flash a renvoyé une réponse vide."), Replique("Je vous écoute.","pose")])
        err = self.turn("Je cherche une lampe de bureau.")
        self.assertEqual((err.status_code,err.json()["code"]),(503,"generation_indisponible"))
        self.assertTrue(self.turn("Vous êtes là ?").json()["say"].endswith("Je vous écoute."))

    def test_seule_la_voix_reconnue_recoit_le_point_de_vue(self):
        self.mem.profile="A"
        self.pick()
        self.turn("Bonjour, je vous entends depuis ma chambre.").raise_for_status()
        exp=self.flash.sent[-1][-1]["experience"]
        self.assertTrue(any(s.get("type")=="parole_du_tour" for s in exp["preuves"]))
        self.turn("C’est Alice à l’appareil.").raise_for_status()
        self.turn("Et maintenant ?").raise_for_status()
        self.assertFalse(self.flash.sent[-1][-1].get("experience"))
