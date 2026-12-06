import asyncio
from contextlib import contextmanager
from pathlib import Path
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

import httpx
import memoire as m


class MemoireTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.conf = self.base / "config.json"
        self.conf.write_text(json.dumps({"space_id": "espace-test", "read_key": "lecture-privee", "write_key": "ecriture-privee"}))
        self.conf.chmod(0o600)
        env = patch.dict(os.environ, {"LUMA_RECALL_MODE":"classic","SAWM_VOICE_BACKEND":"remote", "SAWM_BASIRA_CONFIG": str(self.conf), "SAWM_BASIRA_READ_KEY":"",
                                    "SAWM_BASIRA_WRITE_KEY":"", "SAWM_BASIRA_SPACE_ID":"", "SAWM_BASIRA_API_KEY":""})
        env.start()
        self.addCleanup(env.stop)
        self.memory = m.Memoire(self.base / "state")
        self.audio = b"\x00\x01" * 48000
        self.calls = []
        self.entities = {}
        self.job = "job_" + "0"*32
        self.decision = "match"
        self.fail = None
        self.recall_fields = {}
        self.job_entity = None
        self.submit_fields = {}
        self.job_fields = {}
        self.job_error = None
        self.on_job = None

        @contextmanager
        def client(space, key):
            with httpx.Client(transport=httpx.MockTransport(self.handle)) as http:
                sdk = m._sdk().BasiraClient(space, key, http_client=http, max_retries=0)
                try:
                    yield sdk
                finally:
                    sdk.close()
        bind = patch.object(m, "_client", client)
        bind.start()
        self.addCleanup(bind.stop)

    def handle(self, request):
        uri = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content) if request.content else {}
        key = request.headers.get("Idempotency-Key")
        self.calls.append((uri, body, key))
        write = uri in ("entities", "voice:enroll", "voice:forget", "events:batch")
        self.assertEqual(request.headers["authorization"], "Bearer " + ("ecriture-privee" if write else "lecture-privee"))
        if uri == "voice:enroll" and self.fail == "bad_audio":
            self.fail = None
            return httpx.Response(422, json={"detail":{"code":"voice_audio_unusable"}})
        if uri == self.fail:
            self.fail = None
            return httpx.Response(403, json={"detail":{"code":"scope_denied","secret":"private-test"}})
        if uri == "entities":
            self.entities.setdefault(key, "ent_" + f"{len(self.entities)+1:032x}")
            result = {"entity_id": self.entities[key]}
        elif uri == "voice:enroll":
            result = {"entity_id": body["entity_id"], "voiceprint": {"samples": 1}}
        elif uri == "voice:identify":
            result = {"entity_id": ("ent_"+"f"*32 if self.decision == "wrong_entity" else body["entity_ids"][0]),
                      "decision": "match" if self.decision == "wrong_entity" else self.decision}
        elif uri == "voice:forget":
            result = {"entity_id": body["entity_id"], "voiceprint":{"deleted": True}}
        elif uri == "events:batch":
            self.job_entity = body["entity_id"]
            result = {"job_id":self.job,"status":"pending","entity_id":self.job_entity,**self.submit_fields}
        elif uri == self.job:
            self.assertEqual(request.method, "GET")
            if self.job_error:
                code, reason = self.job_error
                return httpx.Response(code, json={"detail":{"code":reason}})
            if self.on_job:
                self.on_job()
            result = {"job_id":self.job,"status":"completed","entity_id":self.job_entity,**self.job_fields}
        elif uri in ("recall","recall:tsst"):
            self.assertEqual(request.method, "POST")
            self.assertIn(request.url.path.rsplit("/",1)[-1], ("recall","recall:tsst"))
            result = {"schema": "basira-evidence/v1", "memory_space_id": "espace-test",
                      "entity_id": body["entity_id"],
                      "evidence": [{"excerpt": "Mémoire dédiée.","evidence_id":"ev_"+"a"*32,"integrity_verified":True}, {"excerpt": ""}],
                      **self.recall_fields}
        else:
            raise AssertionError(f"requête inattendue {uri}")
        return httpx.Response(202 if uri == "events:batch" else 200, json=result)

    async def test_readiness_and_invalid_audio_send_nothing(self):
        report = await self.memory.readiness()
        self.assertTrue(report["ok"], report["detail"])
        self.assertFalse(report["enrolled"])
        self.assertIsNone(report["profile"])
        self.assertFalse(self.memory.root.exists())
        with self.assertRaises(m.ErreurMemoire):
            await self.memory.enroll(b"vide")
        self.conf.chmod(0o644)
        self.assertFalse((await self.memory.readiness())["ok"])
        self.assertEqual(self.calls, [])

    async def test_enroll_recovery_persists_one_identity_and_one_audio_key(self):
        self.fail = "voice:enroll"
        with self.assertRaisesRegex(m.ErreurMemoire, "Accès Basira refusé"):
            await self.memory.enroll(self.audio)
        self.assertTrue((await self.memory.readiness())["can_forget"])
        with self.assertRaises(m.ErreurMemoire):
            await self.memory.enroll(b"\x00\x02"*48000)
        await m.Memoire(self.base/"state").enroll(self.audio)
        await self.memory.enroll(self.audio)
        self.assertEqual(len(self.entities), 1)
        self.assertEqual(len({key for method,_,key in self.calls if method=="voice:enroll"}), 1)
        self.assertTrue((await self.memory.readiness())["enrolled"])
        self.assertEqual(self.memory.file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("privee",self.memory.file.read_text())

    async def test_refused_signal_accepts_new_take_after_restart(self):
        self.fail = "bad_audio"
        with self.assertRaisesRegex(m.ErreurMemoire, "nouvelle prise"):
            await self.memory.enroll(self.audio)
        self.assertFalse((await self.memory.readiness())["enrolled"])
        await m.Memoire(self.base/"state").enroll(b"\x00\x02" * 48000)
        requests = [r for r in self.calls if r[0] == "voice:enroll"]
        self.assertEqual(len(requests), 2)
        self.assertEqual(len(self.entities), 1)
        self.assertNotEqual(requests[0][2], requests[1][2])
        self.assertTrue((await self.memory.readiness())["enrolled"])

    async def test_scope_uses_one_candidate_and_fails_closed(self):
        self.assertFalse(await self.memory.identify(self.audio))
        await self.memory.enroll(self.audio)
        for verdict, expected in [("unknown",False),("wrong_entity",False),("match",True)]:
            self.decision = verdict
            self.assertEqual(await self.memory.identify(self.audio),expected)
            row = self.calls[-1][1]
            self.assertEqual(len(row["entity_ids"]), 1)
            self.assertEqual(row["audio"]["sample_rate_hz"], 16000)
            self.assertEqual(row["channel"], "wideband")

    async def test_turn_replay_and_read_does_not_wait_for_pending_writes(self):
        await self.memory.enroll(self.audio)
        self.assertEqual(await self.memory.remember("bonjour", "salut", "tour-01"), self.job)
        self.assertEqual(await m.Memoire(self.base/"state").remember("bonjour", "salut", "tour-01"), self.job)
        sent=[(body,key) for method,body,key in self.calls if method=="events:batch"]
        self.assertEqual(sent[0],sent[1])
        self.assertEqual([event["role"] for event in sent[0][0]["events"]],["user","assistant"])
        self.assertEqual(await self.memory.recall("rappel"),["Mémoire dédiée."])
        self.assertEqual(self.calls[-1][0], "recall")
        self.assertNotIn(self.job, [row[0] for row in self.calls])
        self.assertNotIn("bonjour",self.memory.file.read_text())
        self.assertTrue(self.memory._read()["pending"])
        profile = (await self.memory.readiness())["profile"]
        self.calls.clear()
        self.assertTrue(await m.Memoire(self.base/"state").confirm_job(self.job, profile=profile))
        self.assertEqual([r[0] for r in self.calls], [self.job])

    async def test_job_receipts_check_profile_scope_and_terminal_status(self):
        await self.memory.enroll(self.audio)
        profile = (await self.memory.readiness())["profile"]
        self.submit_fields = {"entity_id": "autre"}
        with self.assertRaisesRegex(m.ErreurMemoire, "périmètre"):
            await self.memory.remember("a", "b", "t1")
        self.assertFalse(self.memory._read()["pending"])
        self.submit_fields.clear()
        job = await self.memory.remember("a", "b", "t2")
        self.calls.clear()
        with self.assertRaises(m.ConfirmationDefinitive):
            await self.memory.confirm_job(job, profile="autre")
        with self.assertRaises(m.ConfirmationDefinitive):
            await self.memory.confirm_job("malformé", profile=profile)
        self.assertEqual(self.calls, [])
        for changes in ({"entity_id":None}, {"entity_id":"autre"}, {"memory_space_id":"autre"},
                        {"job_id":"job_"+"f"*32}, {"status":"dead_letter"}, {"status":"inconnu"}):
            self.job_fields = changes
            with self.subTest(champs=list(changes)), self.assertRaises(m.ErreurMemoire):
                await self.memory.confirm_job(job, profile=profile)
        for status in ("pending", "processing", "completed"):
            self.job_fields = {"status":status}
            before = len(self.calls)
            self.assertEqual(await self.memory.confirm_job(job, profile=profile), status=="completed")
            self.assertEqual(len(self.calls),before+1)
            self.assertEqual(bool(self.memory._read()["pending"]),status!="completed")
        for http, reason in ((404,"not_found"), (403,"job_not_found"), (410,"expired"), (503,"busy")):
            self.job_error = http, reason
            before = len(self.calls)
            with self.assertRaises(m.ErreurMemoire) as caught:
                await self.memory.confirm_job(job, profile=profile)
            self.assertEqual(isinstance(caught.exception,m.ConfirmationDefinitive), http!=503)
            self.assertEqual(len(self.calls),before+1)

    async def test_pending_job_probe_does_not_lock_a_voice_change(self):
        await self.memory.enroll(self.audio)
        profile = (await self.memory.readiness())["profile"]
        job = await self.memory.remember("a", "b", "t")
        entered, release = threading.Event(), threading.Event()
        def pause():
            entered.set()
            if not release.wait(2):
                raise AssertionError("GET bloqué")
        self.on_job = pause
        probe = asyncio.create_task(self.memory.confirm_job(job, profile=profile))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait,1))
            await asyncio.wait_for(self.memory.forget(),1)
        finally:
            release.set()
        with self.assertRaises(m.ErreurMemoire):
            await probe

    async def test_context_uses_one_scoped_recall_with_the_read_key(self):
        await self.memory.enroll(self.audio)
        self.calls.clear()
        first = {"excerpt": "Première déclaration.", "evidence_id": "ev_" + "a" * 32,
                 "integrity_verified": True, "score": 0.82, "status": "reported",
                 "corroborated": False, "independent_provenances": 1,
                 "confidence": 0.5, "claim_key": "clé-privée", "revision": 1,
                 "candidate_id": "identifiant-privé", "source": {"section": "privée"},
                 "emotion": "émotion injectée", "edges": [{"weight": 0.9}]}
        second = {**first, "excerpt": "Déclaration mise à jour.", "revision": 2,
                  "evidence_id": "ev_" + "b" * 32, "score": 0.45, "confidence": 0.7}
        self.recall_fields = {"evidence": [first, first, {"excerpt": "   "}, second],
                              "affect_state": {"feelings": ["état injecté"]}}
        got = await self.memory.recall_context("  Nos déclarations  ")
        self.assertEqual([call[0] for call in self.calls], ["recall"])
        self.assertEqual(self.calls[0][1], {"query": "Nos déclarations", "limit": 10,
                                            "entity_id": next(iter(self.entities.values()))})
        expected_proof = {"extrait": 1, "statut": "reported", "corroboree": False,
                          "provenances_independantes": 1, "pertinence": 0.82,
                          "confiance_assertion": 0.5}
        self.assertEqual(got, {
            "extraits": [first["excerpt"], second["excerpt"]],
            "sources": [{"id": first["evidence_id"], "texte": first["excerpt"]},
                        {"id": second["evidence_id"], "texte": second["excerpt"]}],
            "indices": {"preuves": [expected_proof, {**expected_proof, "extrait": 2,
                                         "pertinence": 0.45, "confiance_assertion": 0.7}],
                        "liens": [{"type": "meme_cle_assertion", "extraits": [1, 2]}]},
        })

    async def test_deep_history_selects_old_topic_beyond_first_ten(self):
        await self.memory.enroll(self.audio)
        rows=[{'evidence_id':'ev_'+f'{i:032x}','integrity_verified':True,'excerpt':'Autre information sur la lampe.'} for i in range(40)]
        rows[37]['excerpt']='Le voyage au Luxembourg devait avoir lieu en avril.'
        self.recall_fields={'evidence':rows}
        got=await self.memory.recall_context('Nos anciens dialogues sur le Luxembourg.')
        self.assertEqual(self.calls[-1][1]['depth'],320)
        self.assertTrue(any('Luxembourg' in x for x in got['extraits']))
        self.assertEqual(got['indices']['couverture']['examined'],40)
        self.assertEqual(len(got['sources']),1)

    async def test_missing_topic_does_not_masquerade_as_unrelated_memory(self):
        await self.memory.enroll(self.audio)
        got=await self.memory.recall_context('Notre ancienne discussion sur le Luxembourg.')
        self.assertFalse(got['extraits'])
        self.assertEqual(got['indices']['couverture']['selected'],0)

    async def test_interrupted_turn_can_store_only_actual_user_message(self):
        await self.memory.enroll(self.audio)
        first=await self.memory.remember('Mon voyage au Luxembourg.','','interrupted')
        again=await self.memory.remember('Mon voyage au Luxembourg.','','interrupted')
        self.assertEqual(first,again)
        sent=[body for method,body,key in self.calls if method=='events:batch']
        self.assertEqual(sent[0],sent[1]);self.assertEqual(len(sent[0]['events']),1)
        self.assertEqual(sent[0]['events'][0]['role'],'user')
        self.assertNotIn('assistant',str(sent[0]))

    async def test_native_tsst_schema_and_historical_cutoff(self):
        await self.memory.enroll(self.audio)
        self.recall_fields={'schema':'basira-tsst-evidence/v1'}
        with patch.dict(os.environ,{'LUMA_RECALL_MODE':'tsst'}):
            got=await self.memory.recall_context('nos préférences')
        self.assertEqual(self.calls[-1][0],'recall:tsst')
        self.assertTrue(got['sources'])
        self.recall_fields={}
        got=await self.memory.recall_context('Que savait-on au 2026-12-04 ?')
        self.assertIsInstance(self.calls[-1][1]['as_of_knowledge_time_ms'],int)
        self.assertIn('historique',got['indices'])

    async def test_english_relative_history_uses_scoped_deep_recall(self):
        await self.memory.enroll(self.audio);self.calls.clear()
        with patch.dict(os.environ,{'LUMA_RECALL_MODE':'tsst'}):
            await self.memory.recall_context('What was the Luxembourg budget two days ago?')
        self.assertEqual(self.calls[-1][0],'recall')
        self.assertEqual(self.calls[-1][1]['depth'],320)
        self.assertEqual(self.calls[-1][1]['entity_id'],self.memory._read()['entity'])

    async def test_recall_does_not_wait_for_mutation_file_lock(self):
        import fcntl
        await self.memory.enroll(self.audio)
        with (self.memory.root/'operation.lock').open('r+') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            result=await asyncio.wait_for(self.memory.recall_context('nos préférences'),.4)
        self.assertTrue(result['sources'])

    async def test_context_missing_untrusted_and_empty_metadata(self):
        await self.memory.enroll(self.audio)
        source = {"reference": "src_" + "c" * 24, "section": "même section"}
        first = {"excerpt": "A", "evidence_id": "ev_" + "a" * 32, "source": source,
                 "integrity_verified": True, "status": [], "corroborated": 1,
                 "independent_provenances": -1, "score": True, "confidence": 1.2}
        second = {"excerpt": "B", "evidence_id": "ev_" + "b" * 32, "source": source,
                  "integrity_verified": False, "status": "observed", "score": 1,
                  "claim_key": "copie", "revision": 1}
        third = {"excerpt": "C", "evidence_id": "invalide", "integrity_verified": True,
                 "score": 1, "claim_key": "copie", "revision": 1}
        self.recall_fields = {"evidence": [None, {}, first, second, third]}
        self.assertEqual(await self.memory.recall_context("extraits"),
                         {"extraits": ["A"], "indices": {},
                          "sources": [{"id": first["evidence_id"], "texte": "A"}]})
        self.recall_fields = {"evidence": [first, {**first,"excerpt":"contradiction"}]}
        with self.assertRaisesRegex(m.ErreurMemoire,"contradictoires"):
            await self.memory.recall_context("extraits")
        self.recall_fields = {"evidence": []}
        self.assertEqual(await self.memory.recall_context("vide"), {"extraits": [], "indices": {}, "sources": []})

    async def test_context_rejects_a_missing_or_foreign_scope_and_oversized_receipts(self):
        await self.memory.enroll(self.audio)
        for override in ({"entity_id": None}, {"memory_space_id": "autre"}, {"schema": "autre"},
                         {"evidence": [{"entity_id": "autre", "excerpt": "hors périmètre"}]},
                         {"evidence": [{"memory_space_id": "autre", "excerpt": "hors périmètre"}]},
                         {"evidence": [{}] * 11}, {"evidence": None}):
            self.recall_fields = override
            with self.subTest(champs=list(override)), self.assertRaises(m.ErreurMemoire):
                await self.memory.recall_context("question")
        state = self.memory._read()
        state.pop("entity")
        self.memory._save(state)
        self.calls.clear()
        with self.assertRaises(m.ErreurMemoire):
            await self.memory.recall_context("question")
        self.assertEqual(self.calls, [])

    async def test_forget_rotates_entity_and_failed_forget_denies_read(self):
        await self.memory.enroll(self.audio)
        first = next(iter(self.entities.values()))
        first_profile = (await self.memory.readiness())["profile"]
        self.fail = "voice:forget"
        with self.assertRaises(m.ErreurMemoire):
            await self.memory.forget()
        self.assertFalse(await self.memory.identify(self.audio))
        with self.assertRaises(m.ErreurMemoire):
            await self.memory.recall("secret")
        await m.Memoire(self.base/"state").forget()
        self.assertFalse((await self.memory.readiness())["enrolled"])
        self.assertFalse((await self.memory.readiness())["can_forget"])
        await self.memory.enroll(self.audio)
        await self.memory.recall("autre")
        self.assertNotEqual(self.calls[-1][1]["entity_id"], first)
        self.assertNotEqual((await self.memory.readiness())["profile"], first_profile)

    def legacy(self):
        self.memory.root.mkdir(parents=True, mode=0o700)
        state = {"version":1, "phase":"active","run":"ab"*16,"entity":"ent_"+"d"*32,
                 "space":m.hashlib.sha256(b"espace-test").hexdigest(),"voice_backend":"local",
                 "pending":{"ancienne-ecriture":self.job}}
        self.memory._save(state)
        class OldVoice:
            present=True
            def ready(self): return True
            def enrolled(self): return self.present
            def identify(self, pcm): return self.present and pcm[1]==1
            def forget(self): self.present=False
        old_voice=OldVoice()
        patched=patch.object(m,"_voice",return_value=old_voice)
        patched.start();self.addCleanup(patched.stop)
        return state,old_voice

    async def test_new_profile_always_remote(self):
        with patch.dict(os.environ,{"SAWM_VOICE_BACKEND":"local"}):
            self.assertEqual((await self.memory.readiness())["voice_backend"],"remote")
            await self.memory.enroll(self.audio)
        self.assertEqual([row[0] for row in self.calls],["entities","voice:enroll"])

    async def test_confirmed_migration_preserves_memory_and_run(self):
        original,old=self.legacy()
        before=await self.memory.readiness()
        self.assertTrue(before["migration"]);self.assertEqual(before["voice_backend"],"local")
        self.assertFalse(before["enrolled"]);self.assertIsNone(before["profile"])
        self.assertFalse(await self.memory.identify(self.audio))
        self.assertFalse(await self.memory.bind_voice(b"\x00\x03"*48000))
        with self.assertRaises(m.ErreurMemoire):
            await self.memory.recall("souvenir")
        self.assertEqual(self.calls,[])
        self.assertTrue(await self.memory.bind_voice(self.audio))
        current=await self.memory.readiness();self.assertEqual(current["profile"],original["run"])
        self.assertTrue(current["enrolled"]);self.assertFalse(current["migration"]);self.assertFalse(old.present)
        self.assertEqual(self.memory._read()["entity"],original["entity"])
        self.assertEqual(self.memory._read()["pending"],original["pending"])
        self.assertEqual([r[0] for r in self.calls],["voice:enroll"])
        self.assertTrue(await self.memory.identify(self.audio))
        self.assertEqual(self.calls[-1][1]["entity_ids"],[original["entity"]])
        await self.memory.forget()
        self.assertEqual([r[0] for r in self.calls],["voice:enroll","voice:identify","voice:forget"])

    async def test_ambiguous_migration_can_forget_both_and_blocks_replay_from_another_take(self):
        original,old=self.legacy()
        self.fail="voice:enroll"
        with self.assertRaises(m.ErreurMemoire):
            await self.memory.bind_voice(self.audio)
        self.assertTrue(old.present); self.assertTrue((await self.memory.readiness())["migration"])
        with self.assertRaisesRegex(m.ErreurMemoire,"même extrait"):
            await self.memory.bind_voice(b"\x11\x01"*48000)
        await self.memory.forget()
        self.assertFalse(old.present)
        self.assertEqual([r[0] for r in self.calls],["voice:enroll","voice:forget"])
        self.assertEqual(self.calls[-1][1],{"entity_id":original["entity"]})

    async def test_legacy_audio_rejection_may_retry_different_take(self):
        self.legacy()
        self.fail="bad_audio"
        with self.assertRaisesRegex(m.ErreurMemoire,"nouvelle prise"):
            await self.memory.bind_voice(self.audio)
        self.assertTrue(await self.memory.bind_voice(b"\x17\x01"*48000))
        self.assertNotEqual(self.calls[0][2],self.calls[1][2])
        self.assertEqual(self.calls[0][1]["entity_id"],self.calls[1][1]["entity_id"])

    async def test_concurrent_enroll_and_wrong_space(self):
        await asyncio.gather(self.memory.enroll(self.audio),m.Memoire(self.base/"state").enroll(self.audio))
        self.assertEqual([r[0] for r in self.calls],["entities","voice:enroll"])
        cfg=json.loads(self.conf.read_text()); cfg["space_id"]="autre-espace"; self.conf.write_text(json.dumps(cfg))
        self.assertFalse((await self.memory.readiness())["ok"])
        with self.assertRaises(m.ErreurMemoire):
            await self.memory.recall("autre")

if __name__ == "__main__":
    unittest.main()
