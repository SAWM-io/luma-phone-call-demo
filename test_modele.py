"""Tests locaux sans messagerie ni requête de génération facturée."""
import asyncio
import copy
import json
import re
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import modele
from expression import Replique, TONS, avis_valide, contexte_experience, refus_net
from voix_luma import TONS as PROFILS_VOCAUX

class ModeleTest(unittest.IsolatedAsyncioTestCase):
    async def test_retained_owner_is_not_a_new_guest_but_private_inputs_stay_closed(self):
        from temps_reel import SPEAKER
        focus={'speaker_id':'owner','label':'Camille','kind':'owner','confirmed_for_call':True,
               'confirmation_pending':True,'association_allowed':True,'private_authorized':False}
        token=SPEAKER.set({'attribution_tour':'continuity_pending','conversation_speaker':focus})
        result={'choices':[{'message':{'content':json.dumps({'texte':'Oui Camille, continuons.','ton':'pose'})}}]}
        try:
            with patch.object(modele,'_key',return_value='factice'),patch.object(modele,'_api',return_value=result) as api:
                await modele.Modele().expression([{'role':'user','content':'PRIVATE_HISTORY'}],
                    'Do you know who you are talking to?', ['PRIVATE_MEMORY'],False,guest=True)
        finally:SPEAKER.reset(token)
        payload=api.call_args.args[2];data=json.loads(payload['messages'][-1]['content'])
        self.assertEqual(data['prenom_de_ce_correspondant'],'Camille')
        self.assertFalse(data['invite_temporaire'])
        self.assertEqual(data['souvenirs'],[])
        self.assertNotIn('PRIVATE_HISTORY',str(payload));self.assertNotIn('PRIVATE_MEMORY',str(payload))
        self.assertFalse(data['interlocuteur_actuel']['conversation_speaker']['private_authorized'])

    async def test_shared_voice_threads_and_native_call_proofs_remain_distinct(self):
        from temps_reel import CALL_THREADS, CALL_EVIDENCE
        threads=[{'speaker_id':'speaker_live_demo','label':'Invitée','provisional':True,
                  'scope':'call/shared','quotes':[{'text':'Je propose vendredi pour le Luxembourg.'}]}]
        evidence=[{'origin':'basira_call','text':'Mardi a été proposé par une autre voix.',
                   'identity_authorization':False,'speaker_id':'speaker_live_other'}]
        def endpoint(key,path,payload):
            data=json.loads(payload['messages'][-1]['content'])
            self.assertEqual(data['fils_par_interlocuteur'],threads)
            self.assertEqual(data['rappels_appel_partage'],evidence)
            self.assertEqual(data['souvenirs'],[])
            return {'choices':[{'message':{'content':'{"ton":"pose","texte":"Vous proposiez vendredi."}'}}]}
        a=CALL_THREADS.set(tuple(threads));b=CALL_EVIDENCE.set(tuple(evidence))
        try:
            with patch.object(modele,'_api',side_effect=endpoint),patch.object(modele,'_key',return_value='test'):
                result=await modele.Modele().expression([], 'Quelle date proposais-je ?', [],False,guest=True)
            self.assertIn('vendredi',result.texte)
        finally:CALL_EVIDENCE.reset(b);CALL_THREADS.reset(a)

    async def test_returning_guest_is_not_marked_as_a_new_introduction(self):
        from temps_reel import SPEAKER
        def endpoint(key,path,payload):
            data=json.loads(payload['messages'][-1]['content'])
            self.assertFalse(data['nouvel_interlocuteur'])
            self.assertTrue(data['invite_temporaire'])
            self.assertEqual(data['interlocuteur_actuel']['declared_name'],'ChatGPT')
            return {'choices':[{'message':{'content':json.dumps({'texte':'On reprend la date de renouvellement.','ton':'pose'})}}]}
        token=SPEAKER.set({'declared_name':'ChatGPT','presentation_deja_faite':True})
        try:
            with patch.object(modele,'_api',side_effect=endpoint),patch.object(modele,'_key',return_value='test'):
                result=await modele.Modele().expression([], 'Je prends le relais pour la conversation.', [], False,guest=True,name='ChatGPT')
            self.assertIn('renouvellement',result.texte)
        finally:SPEAKER.reset(token)

    async def test_echec_generation_identifiable(self):
        for response in ({"choices":[]}, TimeoutError(), RuntimeError("DeepSeek HTTP 503.")):
            options = {"side_effect":response} if isinstance(response,BaseException) else {"return_value":response}
            with self.subTest(response=response), patch.object(modele,"_key",return_value="test"), patch.object(modele,"_api",**options) as once:
                with self.assertRaises(modele.ErreurGeneration):
                    await modele.Modele().expression([], "Combien coûte la lampe ?", [], False)
                once.assert_called_once()

    async def test_ton_et_souvenir_dans_la_meme_replique(self):
        import json
        self.assertEqual(TONS, set(PROFILS_VOCAUX))
        indices = {"preuves":[{"extrait":1,"statut":"verifie"}]}
        def endpoint(_key, _path, payload):
            self.assertEqual(payload["response_format"], {"type":"json_object"})
            data = json.loads(payload["messages"][-1]["content"])
            self.assertEqual(data["indices_du_rappel"], indices)
            self.assertEqual(data["ton_precedent_de_luma"], "curieux")
            self.assertEqual(data["souvenirs"], ["lit en couchette"])
            reply = {"texte":"Je consulte ma mémoire liquide. Vous lisez toujours en couchette ?", "ton":"empathique"}
            return {"choices":[{"message":{"content":json.dumps(reply)}}]}
        with patch.object(modele,"_api",side_effect=endpoint) as provider, patch.object(modele,"_key",return_value="test"):
            answer = await modele.Modele().expression([], "Je crains de la réveiller.",
                ["lit en couchette"],False, indices=indices, ton_precedent="curieux")
        self.assertEqual(answer, Replique("Vous lisez toujours en couchette ?", "empathique"))
        provider.assert_called_once()

    async def test_refus_sans_details_personnels(self):
        with patch.object(modele,"_api") as provider:
            answer = await modele.Modele().expression([], "Non merci, je ne veux pas de lampe et je préfère qu’on en reste là.",
                ["révisions d’italien"], True)
        self.assertEqual(answer, Replique("Bien sûr. Merci pour cet échange, bonne journée.", "pose"))
        provider.assert_not_called()
        for phrase in ("Je ne veux pas de lampe trop forte.", "Ça ne m’intéresse pas, mais je veux en voir une autre.", "Je dois vous laisser choisir."):
            self.assertFalse(refus_net(phrase))

    async def test_no_pcm(self):
        with self.assertRaises(ValueError):
            await modele.Modele().transcribe(b'x')

    async def test_reply_and_resume(self):
        def endpoint(key, path, payload):
            import json
            self.assertEqual(path,'/chat/completions')
            self.assertIn(payload['model'],['deepseek-flash','deepseek-v4-flash'])
            self.assertEqual(payload['messages'][1]['content'],'Bonjour')
            data=json.loads(payload['messages'][-1]['content'])
            self.assertEqual((data['reprise'],data['souvenirs']), (True,['lecture du soir']))
            self.assertEqual(data['mes_paroles'],'Peux-tu me rappeler le prix ?')
            self.assertIn('49 €',payload['messages'][0]['content'])
            return {'choices':[{'message':{'content':'La lampe Luma coûte 49 € TTC.'}}]}
        with patch.object(modele,'_api',side_effect=endpoint), patch.object(modele,'_key',return_value='test'):
            answer=await modele.Modele().reply([{'role':'assistant','content':'Bonjour'}],
                'Peux-tu me rappeler le prix ?',['lecture du soir'],True)
        self.assertIn('49 €',answer)

    async def test_invite_ne_recoit_pas_les_donnees_du_proprietaire(self):
        def endpoint(key, path, payload):
            import json
            text=json.dumps(payload,ensure_ascii=False)
            self.assertNotIn('budget secret',text)
            self.assertIn('couleur personnelle',text)
            last=json.loads(payload['messages'][-1]['content'])
            self.assertFalse(last['reprise'])
            self.assertTrue(last['vient_de_couper_la_parole'])
            return {'choices':[{'message':{'content':'Je vous écoute.'}}]}
        with patch.object(modele,'_api',side_effect=endpoint),patch.object(modele,'_key',return_value='test'):
            await modele.Modele().reply([{'role':'user','content':'budget secret'},
                                         {'role':'user','content':'couleur personnelle','audience':'guest'}],
                                        'Pardon ?', ['budget secret'], True, guest=True, interruption=True,name='Alice')

    async def test_catalogue_requis(self):
        with patch.object(modele,'_speech',return_value='Apple Speech FR'), patch.object(modele,'_api',return_value={'data':[]}):
            report=await modele.Modele().readiness()
        self.assertFalse(report['ok'])

class AvisLumaTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.etat = {"revision": 4, "mood": None, "feelings": [], "tendencies": [], "imprints": [],
            "beliefs": [{"text": "Je pensais que le niveau faible lui conviendrait.", "target": None,
                         "evidence_ids": ["ev-ancien"], "counter_evidence_ids": []}],
            "actor_id": "luma", "source": "deepseek-flash", "epistemic_status": "interpretation"}
        self.preuves = [
            {"id": "ev-basira", "texte": "La lecture du soir se faisait sur papier.", "type": "rappel_basira"},
            {"id": "ev-tour", "texte": "Je lis maintenant sur une tablette.", "type": "parole_du_tour"},
            {"id": "ev-douteux", "texte": "un détail non vérifié", "integrity_verified": False},
        ]
        self.exp = {"etat_precedent": self.etat, "preuves": self.preuves}
        self.avis = {"base_revision":4,"mood":None,"feelings":[],"tendencies":[],"imprints":[],
            "beliefs":[{"text":"Je préfère vérifier si une lampe supplémentaire lui est encore utile.",
                        "target":"contact","evidence_ids":["ev-tour"],"counter_evidence_ids":["ev-basira"]}]}

    def sortie(self, avis):
        return {"choices":[{"message":{"content":json.dumps({"texte":"Votre tablette suffit-elle le soir ?",
                                                              "ton":"curieux","avis":avis})}}]}

    async def test_revision_soumise_en_un_appel_et_ton_independant(self):
        original = copy.deepcopy(self.exp)
        with patch.object(modele, "_key", return_value="factice"), patch.object(modele, "_api", return_value=self.sortie(self.avis)) as provider:
            rep = await modele.Modele().expression([], "Maintenant je lis sur tablette.", [], True, experience=self.exp)
        self.assertEqual(rep.texte, "Votre tablette suffit-elle le soir ?")
        self.assertEqual(rep.ton, "curieux")
        self.assertEqual(rep.avis, self.avis)
        self.assertEqual(self.exp, original)
        provider.assert_called_once()
        req = provider.call_args.args[2]
        ctx = json.loads(req["messages"][-1]["content"])["experience"]
        self.assertEqual(ctx["etat_precedent"], self.etat)
        self.assertEqual(ctx["preuves"], self.preuves[:2])
        self.assertIn("parole_du_tour", req["messages"][0]["content"])
        self.assertEqual(req["model"], "deepseek-flash")

    async def test_annexe_invalide_conserve_paroles_et_ton(self):
        invalide = copy.deepcopy(self.avis)
        invalide["beliefs"][0]["evidence_ids"] = ["ev-ancien"]
        with patch.object(modele,"_api",return_value=self.sortie(invalide)) as provider, patch.object(modele,"_key",return_value="factice"):
            rep = await modele.Modele().expression([], "Et maintenant ?", [], False, experience=self.exp)
        provider.assert_called_once()
        self.assertEqual(rep, Replique("Votre tablette suffit-elle le soir ?", "curieux", None))

    def test_meme_contrat_que_pnj(self):
        ctx = contexte_experience(self.exp)
        base = self.avis["beliefs"][0]
        for champ, autres in (
            ("evidence_ids", [[], ["ev-tour", "ev-tour"], ["ev-douteux"], ["ev-ancien"], ["inconnu"]]),
            ("counter_evidence_ids", [["ev-tour"], ["inconnu"]]), ("target", ["luma", "tiers"]),
            ("confidence", [0.87]), ("text", ["", "x" * 401]),
        ):
            for valeur in autres:
                with self.subTest(champ=champ, valeur=valeur):
                    self.assertIsNone(avis_valide({**self.avis, "beliefs": [{**base, champ: valeur}]}, ctx))
        for avis in (None, [], {"base_revision":4}, {**self.avis, "base_revision":3},
                     {k:v for k,v in self.avis.items() if k!="beliefs"}):
            self.assertIsNone(avis_valide(avis, ctx))
        retrait = {**self.avis, "beliefs":[]}
        self.assertEqual(avis_valide(retrait, ctx), retrait)
        self.assertIsNone(avis_valide(self.avis, contexte_experience({"etat_precedent":self.etat, "preuves":[]})))
        self.assertIsNone(contexte_experience({"preuves":[self.preuves[0],{**self.preuves[0],"texte":"autre source"}]}))
        initial = contexte_experience({"preuves":[self.preuves[1]]})["etat_precedent"]
        self.assertEqual(initial, {"revision":0,"mood":None,"feelings":[],"tendencies":[],"imprints":[],"beliefs":[]})

    async def test_invite_ne_recoit_et_ne_publie_aucun_etat(self):
        with patch.object(modele,"_api",return_value=self.sortie(self.avis)) as provider, patch.object(modele,"_key",return_value="factice"):
            rep = await modele.Modele().expression([], "Et cette lampe ?", [], True, guest=True,
                experience=self.exp, ton_precedent="pensif", name="NomPrivé")
        provider.assert_called_once()
        last = json.loads(provider.call_args.args[2]["messages"][-1]["content"])
        self.assertNotIn("experience", last)
        self.assertIsNone(last["prenom_de_ce_correspondant"])
        self.assertIsNone(last["ton_precedent_de_luma"])
        self.assertIsNone(rep.avis)
        self.assertNotIn("ev-tour", json.dumps(last))


class SyntheseLocale(unittest.IsolatedAsyncioTestCase):
    async def test_francais_hors_micro(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            aiff=str(Path(tmp)/'fixture.aiff')
            subprocess.run(['/usr/bin/say','-v','Thomas','-r','155','-o',aiff,
                'Bonjour. Je cherche une lampe de bureau pour lire le soir.'],check=True)
            pcm=subprocess.check_output(['/opt/homebrew/bin/ffmpeg','-v','error','-i',aiff,'-ar','16000','-ac','1','-f','s16le','-'])
            text=await modele.Modele().transcribe(pcm)
            words=re.findall(r"[^\W_]+",text.casefold())
            expected="bonjour je cherche une lampe de bureau pour lire le soir".split()
            distances=list(range(len(words)+1))
            for i, word in enumerate(expected,1):
                new=[i]
                for j, actual in enumerate(words,1):
                    new.append(min(distances[j]+1,new[-1]+1,distances[j-1]+(word!=actual)))
                distances=new
            errors=distances[-1]
            self.assertLessEqual(errors,2)
            self.assertIn("bureau",words)
            self.assertIn("soir",words)
            print(f"ASR Apple fr-FR : {errors} erreur(s) sur {len(expected)} mots synthétiques.")
if __name__=='__main__':
    unittest.main()
