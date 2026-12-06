import asyncio
import base64
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from serveur import Journal, create_app
from memoire import ErreurMemoire
from expression import Replique
from identite import CONTACT_EXEMPLE, identite_declaree


class Memory:
    def __init__(self):
        self.profile = ""
        self.accept = True
        self.reads, self.writes, self.compares, self.adds = [], [], [], []
        self.migration = self.pause = False
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.unavailable = False
        self.excerpt = "Le budget du client est de 51 euros."

    async def readiness(self):
        return {"ok":True,"detail":"test","enrolled":bool(self.profile) and not self.migration,
                "profile":None if self.migration else self.profile, "migration":self.migration,
                "voice_backend":"local" if self.migration else "remote"}

    async def enroll(self, audio):
        self.adds.append(len(audio))
        self.profile="profil-test"

    async def bind_voice(self, audio):
        if self.accept:
            self.migration=False
        return self.accept

    async def identify(self, audio):
        self.compares.append(len(audio))
        return self.accept

    async def remember(self,u,a,k):
        self.writes.append((u,a,k))

    async def recall_context(self,query):
        self.reads.append(query)
        excerpt = self.excerpt
        self.started.set()
        if self.pause:
            if not await asyncio.to_thread(self.release.wait, 4):
                raise AssertionError("Le test doit libérer le rappel.")
        if self.unavailable:
            raise ErreurMemoire("Rappel indisponible.")
        self.finished.set()
        return {"extraits":[excerpt],"indices":{"preuves":[{"position":1}]},"sources":[{"id":"ev_"+"a"*32,"texte":excerpt}]}

    async def forget(self):
        self.profile=""


class NoContinuity:
    def available(self):return False
    async def warm(self):pass
    async def close(self):pass
    async def embed(self,_):return None
    async def check(self,*args):return {'decision':'uncertain','score':None}

class Flash:
    def __init__(self):
        self.words="Allô"
        self.sent=[]

    async def readiness(self):
        return {"ok":True}

    async def transcribe(self,pcm):
        return self.words

    async def expression(self,h,u,m,r,**opts):
        self.sent.append((list(h),u,m,r,opts))
        if u == "À combien est la lampe ?":
            return Replique("La lampe est à 49 euros.", "pose")
        return Replique("Vous m’aviez parlé de 51 euros.","pose") if m else Replique("Vous cherchez une lampe pour quel usage ?","curieux")


class Telephone(unittest.TestCase):
    def setUp(self):
        config = patch.dict(os.environ, {"SAWM_APPEL_CONTACT": ""})
        config.start()
        self.addCleanup(config.stop)
        self.mem,self.flash=Memory(),Flash()
        self.dir=tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.client=TestClient(create_app(Path(self.dir.name),self.mem,self.flash,continuity=NoContinuity()),base_url="http://127.0.0.1:8791")
        self.client.__enter__()
        self.addCleanup(self.client.__exit__,None,None,None)
        self.seq=0

    def post(self,route,**json):
        return self.client.post("/api/"+route,json=json,headers={"X-Appel-Local":"1"})

    def pick(self,consent=True):
        self.cid=self.post("start").json()["call_id"]
        return self.post("answer",call_id=self.cid,consent=consent)

    def turn(self,words,ms=4100,tid=None,silence=0,interrupt=False):
        self.flash.words=words
        self.seq+=1
        audio=base64.b64encode(b"\xf4\x02"*(16*ms)+b"\x00\x00"*(16*silence)).decode()
        return self.post("dialogue",call_id=self.cid,turn_id=tid or str(self.seq),audio=audio,interruption=interrupt)

    def test_accord_puis_enrolement_et_reprise(self):
        self.assertEqual(self.pick(False).status_code,403)
        self.assertEqual(self.turn("Bonjour").status_code,409)
        self.assertEqual(self.post("answer",call_id=self.cid,consent=True).status_code,200)
        short=self.turn("Allô",350,silence=4000).json()
        self.assertIn("Camille",short["say"])
        self.assertEqual(short["identity"],"pending")
        self.assertFalse(self.mem.adds)
        r=self.turn("Je cherche une lampe pour lire.",tid="abc").json()
        self.assertTrue(r["enrolled_now"])
        self.assertNotIn("empreinte",r["say"].lower())
        self.assertEqual(self.turn("répétition HTTP",tid="abc").json(),r)
        self.assertEqual(len(self.mem.adds),1)
        self.post("hangup",call_id=self.cid,callback=True)
        self.assertEqual(self.pick(False).json()["say"],"")
        self.assertEqual(self.turn("Allô",450).json()["identity"],"pending")
        self.assertFalse(self.mem.reads)
        r=self.turn("Bonjour, je vous entends bien.",3100).json()
        self.assertEqual(r["identity"],"owner")
        self.assertEqual(len(self.mem.compares),1)
        self.assertTrue(self.flash.sent[-1][3])
        self.assertTrue(self.flash.sent[-1][2])

    def test_invite_et_changement_identite(self):
        self.mem.profile="ancien"
        self.pick()
        r=self.turn("Bonjour, je m’appelle Alice.").json()
        self.assertEqual(r["identity"],"guest")
        self.assertIn("Alice",r["say"]); self.assertIn("Camille",r["say"])
        self.turn("Qu’est-ce que vous vendez ?")
        self.assertEqual((self.mem.reads,self.mem.writes),([],[]))
        self.assertGreaterEqual(len(self.mem.compares),1)
        self.assertTrue(self.flash.sent[-1][-1]["guest"])
        self.pick()
        self.assertEqual(self.turn("Bonjour je vous entends très bien").json()["identity"],"owner")
        n=len(self.mem.reads)
        r=self.turn("Ce n’est pas Camille. Quel budget avait-il ?").json()
        self.assertEqual(r["identity"],"guest")
        self.assertEqual(len(self.mem.reads),n)
        self.turn("Et combien déjà ?")
        self.assertFalse(self.flash.sent[-1][2])
        self.assertTrue(all("51 euros" not in x["content"] for x in self.flash.sent[-1][0]))

    def test_refus_vocal_et_reprise_migration(self):
        self.mem.profile="ancien"
        self.mem.migration=True
        self.assertEqual(self.pick(False).status_code,403)
        self.pick(True)
        self.mem.accept=False
        self.assertEqual(self.turn("Je vous entends très bien.").json()["identity"],"guest")
        self.assertFalse(self.mem.reads)
        self.mem.accept=True
        self.pick(True)
        r=self.turn("Je vous entends depuis mon bureau.").json()
        self.assertEqual(r["identity"],"owner")
        self.assertTrue(r["enrolled_now"]);self.assertEqual(len(self.mem.reads),1)
        self.pick(False);self.mem.accept=False
        x=self.turn("Bonjour, on peut parler maintenant.").json()
        self.assertIn("Camille",x["say"])
        self.assertEqual(len(self.mem.reads),1)
        x=self.turn("Julie.",550).json()
        self.assertEqual(x["identity"],"guest")
        self.assertEqual(self.flash.sent[-1][-1]["name"],"Julie")

    def overlap_voice(self, second_words, end_call=False):
        self.mem.profile="ancien"
        self.pick(False)
        comparing, compared, transcribing = (threading.Event() for _ in range(3))
        allow_compare, allow_transcript = threading.Event(), threading.Event()
        identify, transcribe = self.mem.identify, self.flash.transcribe
        async def hold_voice(pcm):
            accepted = await identify(pcm)
            comparing.set()
            self.assertTrue(await asyncio.to_thread(allow_compare.wait,2))
            compared.set()
            return accepted
        async def hold_text(pcm):
            if comparing.is_set():
                transcribing.set()
                self.assertTrue(await asyncio.to_thread(allow_transcript.wait,2))
            return await transcribe(pcm)
        self.mem.identify, self.flash.transcribe = hold_voice, hold_text
        answers = []
        first = threading.Thread(target=lambda: answers.append(self.turn("Je vous entends bien.",tid="voix")))
        second = threading.Thread(target=lambda: answers.append(self.turn(second_words,tid="suite",interrupt=True)))
        first.start()
        try:
            self.assertTrue(comparing.wait(2))
            self.post("interrupt",call_id=self.cid,turn_id="voix").raise_for_status()
            first.join(2)
            self.assertEqual(answers[0].status_code,409)
            second.start()
            self.assertTrue(transcribing.wait(2))
            allow_compare.set()
            self.assertTrue(compared.wait(2))
            self.assertFalse(self.mem.reads or self.mem.writes or self.flash.sent)
            if end_call:
                self.post("hangup",call_id=self.cid).raise_for_status()
        finally:
            allow_compare.set()
            allow_transcript.set()
            for thread in (first,second):
                if thread.ident is not None:
                    thread.join(3)
        # Without a local voice anchor the interrupted sample cannot authorize
        # the following utterance. Each completed turn needs its own native check.
        self.assertEqual(len(self.mem.compares),1 if end_call else 2)
        self.assertFalse(self.mem.adds)
        return answers[1]

    def test_comparaisons_isolees_apres_interruption_sans_ancre_locale(self):
        r=self.overlap_voice("Oui, je vous écoute.")
        self.assertEqual(r.json()["identity"],"owner")
        self.assertEqual(len(self.mem.reads),1)

    def test_comparaison_terminee_sans_fuite_si_autre_personne(self):
        r=self.overlap_voice("Je m’appelle Alice.")
        self.assertEqual(r.json()["identity"],"guest")
        self.assertFalse(self.mem.reads or self.mem.writes)

    def test_raccrochage_pendant_controle_de_la_declaration(self):
        r=self.overlap_voice("Oui, je vous écoute.",end_call=True)
        self.assertEqual(r.status_code,409)
        self.assertFalse(self.mem.reads or self.mem.writes)

    def test_conseil_et_suivi(self):
        self.pick()
        self.turn("J’aime lire en couchette.").raise_for_status()
        self.assertFalse(self.mem.reads)
        conseil = self.turn("Que me conseillez-vous ?").json()
        self.assertEqual(conseil["ton"],"pose")
        self.assertEqual(len(self.mem.reads),1)
        self.assertIn("couchette",self.mem.reads[0])
        self.assertTrue(self.flash.sent[-1][-1]["indices"])
        self.turn("Ce serait bien pour le soir.").raise_for_status()
        self.assertEqual(len(self.mem.reads),1)
        self.assertTrue(self.flash.sent[-1][2])
        self.turn("C’est Alice à l’appareil.").raise_for_status()
        self.turn("Et pour moi ?").raise_for_status()
        self.assertFalse(self.flash.sent[-1][2])
        self.assertFalse(self.flash.sent[-1][-1].get("indices"))

    def test_interruption_d_un_rappel(self):
        self.mem.profile="ancien";self.mem.pause=True
        self.pick(False)
        ret=[]
        t=threading.Thread(target=lambda:ret.append(self.turn("On reprend ?",tid="attente")))
        t.start()
        try:
            self.assertTrue(self.mem.started.wait(2))
            progress = self.client.get("/api/progress",params={"call_id":self.cid}).json()
            self.assertEqual((progress["phase"], progress["turn_id"]), ("rappel_memoire","attente"))
            self.assertIn(progress["attente"]["texte"], ("Hmm…","Attendez…","Voyons…"))
            self.assertEqual(progress["attente"]["ton"],"pensif")
            self.post("interrupt",call_id=self.cid,turn_id="attente")
        finally:t.join()
        self.assertEqual(ret[0].status_code,409)
        self.assertIsNone(self.client.get("/api/progress",params={"call_id":self.cid}).json()["attente"])
        followup = []
        second = threading.Thread(target=lambda: followup.append(self.turn("Un instant, je préfère lire.",interrupt=True)))
        second.start()
        try:
            for _ in range(100):
                progress = self.client.get("/api/progress",params={"call_id":self.cid}).json()
                if progress["phase"] == "rappel_memoire":
                    break
                time.sleep(.01)
            self.assertEqual(progress["phase"],"rappel_memoire")
            self.assertEqual(len(self.mem.reads),1)
        finally:
            self.mem.release.set()
            second.join(3)
        self.assertEqual(followup[0].status_code,200)
        self.assertTrue(self.flash.sent[-1][2])
        self.assertTrue(self.flash.sent[-1][-1]["interruption"])

    def test_reprise_isolee_apres_changement_et_oubli(self):
        self.mem.profile="ancien"
        self.mem.pause=True
        self.pick(False)
        responses = []
        first = threading.Thread(target=lambda: responses.append(self.turn("Reprenons.",tid="obsolete")))
        first.start()
        try:
            self.assertTrue(self.mem.started.wait(2))
            self.post("interrupt",call_id=self.cid,turn_id="obsolete").raise_for_status()
            first.join(2)
            self.assertEqual(responses[0].status_code,409)
            guest = self.turn("Je m’appelle Alice.").json()
            self.assertEqual(guest["identity"],"guest")
            self.turn("Quel était le budget ?").raise_for_status()
            self.assertFalse(self.flash.sent[-1][2])
            self.assertTrue(self.flash.sent[-1][-1]["guest"])
            self.post("hangup",call_id=self.cid).raise_for_status()
        finally:
            self.mem.release.set()
            first.join(3)
        self.post("forget").raise_for_status()
        self.mem.profile="nouveau"
        self.mem.excerpt="Une lampe de lecture."
        self.pick(False)
        self.turn("Je vous entends bien.").raise_for_status()
        self.assertEqual(self.flash.sent[-1][2],["Une lampe de lecture."])
        self.assertEqual(len(self.mem.reads),2)

    def test_interruption_apres_reception_pendant_la_generation(self):
        self.mem.profile = "ancien"
        self.pick(False)
        entered = threading.Event()
        expression = self.flash.expression

        async def paused(history, user, memories, resume, **opts):
            if not entered.is_set():
                self.assertTrue(memories)
                entered.set()
                await asyncio.sleep(3)
            return await expression(history,user,memories,resume,**opts)

        self.flash.expression = paused
        answers = []
        first = threading.Thread(target=lambda: answers.append(self.turn("On reprend ?",tid="texte")))
        first.start()
        try:
            self.assertTrue(entered.wait(2))
            p = self.client.get("/api/progress",params={"call_id":self.cid}).json()
            self.assertEqual((p["phase"],p["attente"]),("reponse",{"texte":"Ah oui…","ton":"pensif"}))
            self.post("interrupt",call_id=self.cid,turn_id="texte").raise_for_status()
        finally:
            first.join(4)
        self.assertEqual(answers[0].status_code,409)
        self.turn("En fait je cherche une lampe.",interrupt=True).raise_for_status()
        self.assertEqual(len(self.mem.reads),1)
        self.assertTrue(self.flash.sent[-1][2])
        self.turn("Vous vous souvenez de mon budget ?").raise_for_status()
        self.assertEqual(len(self.mem.reads),2)

    def test_rappel_indisponible_conversation_et_nouvel_essai_explicite(self):
        self.mem.profile="ancien"
        self.pick(False)
        self.mem.unavailable=True
        first=self.turn("À combien est la lampe ?").json()
        self.assertEqual(first["identity"],"owner")
        self.assertIsNone(first["recall_ms"])
        self.assertNotIn("51",first["say"])
        self.assertIn("49 euros",first["say"])
        h,u,m,r,opts = self.flash.sent[-1]
        self.assertEqual((h,u,m,r,opts["indices"]),([],"À combien est la lampe ?",[],False,{'cloud_read':'unavailable'}))
        self.turn("Oui, je suis là.").raise_for_status()
        self.assertEqual(len(self.mem.reads),1)
        self.assertTrue(all('51 euros' not in x for x in self.flash.sent[-1][2]))
        self.assertFalse(self.flash.sent[-1][3])
        self.mem.unavailable=False
        self.turn("Vous vous souvenez de mon budget ?").raise_for_status()
        self.assertEqual(len(self.mem.reads),2)
        self.assertTrue(self.flash.sent[-1][2])
        self.mem.unavailable=True
        prior_generations = len(self.flash.sent)
        clarification = self.turn("Je vous avais dit quel prix ?").json()
        # A failed Cloud read must not erase the actual local dialogue or force a canned request to repeat it.
        self.assertTrue(clarification['say'])
        self.assertEqual(len(self.flash.sent),prior_generations+1)
        self.turn("D’accord.").raise_for_status()
        self.assertTrue(all('51 euros' not in x for x in self.flash.sent[-1][2]))
        self.assertFalse(self.flash.sent[-1][-1]["indices"].get("preuves"))

    def test_rappel_lent_flash_repond_au_prix_et_reutilise_la_lecture(self):
        self.mem.profile = "ancien"
        self.mem.pause = True
        self.pick(False)
        with patch("serveur.RECALL_WAIT_SECONDS", .05):
            try:
                started = time.monotonic()
                price = self.turn("À combien est la lampe ?").json()
                self.assertLess(time.monotonic() - started, 1)
                self.assertTrue(self.mem.started.is_set())
                self.assertFalse(self.mem.finished.is_set())
                self.assertIn("49 euros", price["say"])
                self.assertIsNone(price["recall_ms"])
                h,u,m,r,opts = self.flash.sent[-1]
                self.assertEqual((h,u,m,r,opts["indices"]),([],"À combien est la lampe ?",[],False,{'cloud_read':'pending'}))
                self.turn("Je vous entends.").raise_for_status()
                self.assertTrue(all('51 euros' not in x for x in self.flash.sent[-1][2]))
                self.assertFalse(self.flash.sent[-1][3])
                self.assertEqual(len(self.mem.reads),1)
            finally:
                self.mem.release.set()
            self.assertTrue(self.mem.finished.wait(2))
            self.turn("Continuez.").raise_for_status()
            self.assertEqual(self.flash.sent[-1][2],[self.mem.excerpt])
            self.assertEqual(len(self.mem.reads),1)

    def test_resultat_tardif_meme_profil_reste_reutilisable_sans_nouvelle_recherche(self):
        self.mem.profile = "ancien"
        self.mem.pause = True
        self.pick(False)
        with patch("serveur.RECALL_WAIT_SECONDS", .05):
            try:
                self.turn("À combien est la lampe ?").raise_for_status()
            finally:
                self.mem.release.set()
            self.assertTrue(self.mem.finished.wait(2))
            with patch("serveur.LATE_RECALL_SECONDS", 0):
                self.turn("Continuez.").raise_for_status()
            self.assertIn(self.mem.excerpt,self.flash.sent[-1][2])
            self.assertEqual(len(self.mem.reads),1)

    def test_oubli_et_requete_locale(self):
        self.mem.profile="ancien"
        self.pick(False)
        self.assertEqual(self.post("forget").status_code,200)
        self.assertEqual(self.turn("je suis là").status_code,409)
        self.assertFalse(self.client.get("/api/status").json()["enrolled"])
        self.assertEqual(self.client.post("/api/start",json={}).status_code,403)
        self.assertEqual(self.client.get("/api/status",headers={"Host":"other.test"}).status_code,403)

    def test_contact_configurable_uniquement_a_la_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with patch.dict(os.environ, {"SAWM_APPEL_CONTACT":"Anne-Marie"}):
                journal=Journal(root)
                self.assertEqual(journal.contact(), "Anne-Marie")
                journal.bind("profil-original")
                with TestClient(create_app(root, Memory(), Flash(),continuity=NoContinuity()),base_url="http://127.0.0.1:8791") as client:
                    headers={"X-Appel-Local":"1"}
                    call=client.post("/api/start",json={},headers=headers).json()
                    self.assertEqual(call["contact_name"], "Anne-Marie")
                    accueil=client.post("/api/answer",json={"call_id":call["call_id"],"consent":True},headers=headers).json()
                    self.assertIn("Anne-Marie", accueil["say"])
            with patch.dict(os.environ, {"SAWM_APPEL_CONTACT":"Sacha"}):
                repris=Journal(root)
                self.assertEqual(repris.contact(), "Anne-Marie")
                self.assertEqual(repris.run("SELECT profil FROM lignes"), [("profil-original",)])
                self.assertEqual(Journal(root/"nouveau").contact(), "Sacha")
        self.assertEqual(identite_declaree("C’est Anne-Marie.", "Anne-Marie")["decision"], "meme")
        self.assertEqual(identite_declaree("Ce n’est pas Anne-Marie.", "Anne-Marie")["decision"], "autre")
        self.assertEqual(identite_declaree("Je m’appelle Anne Marie.", "Anne-Marie")["decision"], "meme")
        self.assertEqual(identite_declaree("Je m’appelle Anne-Marie.", "Anne")["decision"], "autre")
        self.assertEqual(identite_declaree("Ce n’est pas Anne-Marie.", "Anne")["decision"], "aucune")
        self.assertEqual(identite_declaree("Je m’appelle Okba.", "Ouqba")["decision"], "meme")

    def test_le_bon_prenom_sans_voix_reconnue_ne_lit_aucun_souvenir(self):
        self.mem.profile="profil-existant"
        self.mem.accept=False
        self.pick(consent=False)
        r=self.turn("Je m'appelle Kamille. Quel budget avais-je indiqué ?",ms=4200).json()
        self.assertNotEqual(r["identity"],"owner")
        self.assertEqual(self.mem.reads,[])
        self.assertNotIn("51 euros",r["say"])

    def test_nom_annonce(self):
        self.assertEqual(CONTACT_EXEMPLE, "Camille")
        for text in ["Ce n’est pas Camille","Je suis sa sœur","C’est Alice à l’appareil"]:
            self.assertEqual(identite_declaree(text)["decision"],"autre")
        self.assertEqual(identite_declaree("Je m’appelle Kamille.")["decision"],"meme")
        for text in ["Je m’appelle Chat GPT, je prends le relais.","Je suis ChatGPT.","Je m’appelle chat gpt."]:
            self.assertEqual(identite_declaree(text),{"decision":"autre","prenom":"ChatGPT"})
        for text in ["Je suis intéressé","Ma sœur Alice adore lire","C’est trop cher"]:
            self.assertEqual(identite_declaree(text)["decision"],"aucune")
