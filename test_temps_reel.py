"""A–L acceptance scenarios for the real-time orchestration; providers are deterministic fakes."""
import asyncio
import base64
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from expression import Replique
from recherche import Recherche
from temps_reel import EMIT, EXTERNAL, JsonSpeech, MemoryRouter, Supervision, emit
from serveur import create_app
from test_serveur import Flash, Memory, NoContinuity

class Primitives(unittest.IsolatedAsyncioTestCase):
    def test_fragmented_json_never_speaks_annex_or_escapes(self):
        data=json.dumps({'ton':'curieux','texte':'Une phrase. Une autre « idée » !','avis':{'secret':'never spoken'}},ensure_ascii=True)
        decoder=JsonSpeech();spoken=[]
        for c in data: spoken.extend(decoder.add(c))
        self.assertEqual(' '.join(spoken),'Une phrase. Une autre « idée » !')
        self.assertNotIn('secret',str(spoken))

    def test_metrics_actual_percentiles_and_no_invented_cost(self):
        s=Supervision()
        for v in range(1,101):s.measure('latency',v)
        out=s.snapshot()
        self.assertEqual(out['metrics']['latency'],{'n':100,'p50':50,'p95':95,'p99':99})
        self.assertIsNone(out['cost'])
        self.assertEqual([MemoryRouter.level(x) for x in ('Oui','Mon budget pour ce projet','historique en 2025')],['L1','L2','L3'])

    async def test_real_search_contract_and_business_no_invented_specs(self):
        r=Recherche()
        async def handler(req):
            self.assertEqual(req.url.host,'fr.wikipedia.org')
            return httpx.Response(200,json={'query':{'search':[{'title':'Photovoltaïque','pageid':7,'snippet':'<b>Énergie</b> solaire'}]}})
        await r.http.aclose();r.http=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            got=await r.run('Explique comment fonctionne une lampe solaire')
            self.assertTrue(any(x.get('url')=='https://fr.wikipedia.org/?curid=7' for x in got))
            business=next(x for x in got if x['kind']=='business_catalogue')
            self.assertNotIn('garantie',business['text'])
        finally:await r.close()

    async def test_F_specialists_really_parallel(self):
        r=Recherche();started=[]
        async def web(text):started.append('web');await asyncio.sleep(.1);return [{'kind':'public_web'}]
        async def documents(text):started.append('documents');await asyncio.sleep(.1);return [{'kind':'document'}]
        try:
            with patch.object(r,'web',web),patch.object(r,'documents',documents),patch.dict('os.environ',{'LUMA_DOCUMENTS_DIR':'/unused'}):
                start=time.perf_counter();got=await r.run('cherche sur internet')
                self.assertLess(time.perf_counter()-start,.18)
                self.assertEqual(set(started),{'web','documents'});self.assertEqual(len(got),2)
        finally:await r.close()

class Scenarios(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.mem=Memory();self.mem.profile='known';self.model=Flash()
        self.client=TestClient(create_app(Path(self.tmp.name),self.mem,self.model,continuity=NoContinuity()),base_url='http://127.0.0.1:8791')
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.cid=self.post('start').json()['call_id'];self.post('answer',call_id=self.cid,consent=False)
        self.i=0
    def post(self,path,**body):return self.client.post('/api/'+path,json=body,headers={'X-Appel-Local':'1'})
    def turn(self,text,ms=3600,stream=False):
        self.i+=1;self.model.words=text
        return self.post('dialogue/stream' if stream else 'dialogue',call_id=self.cid,turn_id=str(self.i),audio=base64.b64encode(b'\xf4\x02'*(16*ms)).decode())
    def test_A_known_voice_automatic_prefetch(self):
        r=self.turn('Bonjour je suis disponible pour discuter du projet.').json()
        self.assertEqual(r['speaker_state'],'known');self.assertTrue(self.mem.reads)
    def test_B_automatic_switch_without_name(self):
        self.turn('Bonjour je suis disponible pour discuter du projet.')
        self.mem.accept=False
        r=self.turn('Alors quel était son budget pour le projet ?').json()
        self.assertEqual(r['identity'],'guest');self.assertNotIn('51',r['say'])
        self.turn('Il avait quel budget déjà ?')
        self.assertFalse(self.model.sent[-1][2]);self.assertTrue(self.model.sent[-1][-1]['guest'])
    def test_C_same_number_never_proves_identity(self):
        self.mem.accept=False
        r=self.turn('Bonjour je vous écoute depuis ce même téléphone.').json()
        self.assertEqual(r['identity'],'guest');self.assertFalse(self.mem.reads)
    def test_D_unexpected_open_question_uses_specialist(self):
        async def search(_,text):return [{'kind':'public_web','text':'Information vérifiée pour cet essai','url':'https://example.org'}]
        original=self.model.expression
        async def expression(*args,**kwargs):
            self.assertEqual(EXTERNAL.get()[0]['kind'],'public_web');return await original(*args,**kwargs)
        self.model.expression=expression
        with patch.object(Recherche,'run',search):self.turn('Explique comment fonctionnent les panneaux solaires.').raise_for_status()
    def test_E_streamed_sentences_before_final_result(self):
        async def expression(*a,**k):
            emit('sentence',text='Voici la première phrase.',ton='pose')
            await asyncio.sleep(.03)
            emit('sentence',text='Puis la suite.',ton='curieux')
            return Replique('Voici la première phrase. Puis la suite.','curieux')
        self.model.expression=expression
        r=self.turn('Bonjour nous pouvons discuter du projet.',stream=True)
        rows=[json.loads(line[6:]) for line in r.text.splitlines() if line.startswith('data: ')]
        kinds=[x['type'] for x in rows]
        self.assertLess(kinds.index('sentence'),kinds.index('result'))
        self.assertEqual(sum(k=='sentence' for k in kinds),2)
    def test_G_cancel_obsolete_generation(self):
        entered=threading.Event()
        async def slow(*a,**k):entered.set();await asyncio.sleep(10);return Replique('OBSOLETE','pose')
        self.model.expression=slow;answers=[]
        t=threading.Thread(target=lambda:answers.append(self.turn('Bonjour nous pouvons discuter du projet.')));t.start()
        try:
            self.assertTrue(entered.wait(2));self.post('interrupt',call_id=self.cid,turn_id='1').raise_for_status()
        finally:t.join(3)
        self.assertFalse(t.is_alive());self.assertEqual(answers[0].status_code,409)
    def test_H_correction_reaches_current_turn(self):
        self.turn('Mon budget était de cinquante et un euros.')
        self.turn('Non en fait mon budget est maintenant trente euros.')
        self.assertIn('trente',self.model.sent[-1][1])
    def test_I_callback_requires_new_voice_verification(self):
        self.turn('Bonjour nous pouvons discuter de mon projet.')
        self.post('hangup',call_id=self.cid,callback=True)
        self.cid=self.post('start').json()['call_id'];self.post('answer',call_id=self.cid,consent=False)
        n=len(self.mem.reads)
        r=self.turn('Allô',ms=400).json()
        self.assertEqual(r['speaker_state'],'uncertain');self.assertEqual(len(self.mem.reads),n)
    def test_J_memory_down_still_discusses_current_topic(self):
        self.mem.unavailable=True
        r=self.turn('À combien est la lampe ?').json()
        self.assertIn('49',r['say']);self.assertIsNone(r['recall_ms'])
    def test_identification_outage_keeps_open_conversation_private(self):
        from memoire import ErreurMemoire
        async def unavailable(_): raise ErreurMemoire('Service indisponible')
        self.mem.identify=unavailable
        r=self.turn('Parlons simplement du fonctionnement de cette lampe.').json()
        self.assertEqual(r['speaker_state'],'uncertain')
        self.assertFalse(self.mem.reads)
        self.assertTrue(self.model.sent[-1][-1]['guest'])

    def test_K_short_audio_cannot_disclose_owner_history(self):
        self.turn('Bonjour nous pouvons discuter de mon projet.')
        r=self.turn('Mon budget ?',ms=700).json()
        self.assertEqual(r['speaker_state'],'uncertain')
        self.assertFalse(self.model.sent[-1][2]);self.assertTrue(self.model.sent[-1][-1]['guest'])
    def test_L_supervision_real_events_and_input_validation(self):
        self.turn('Bonjour nous pouvons discuter du projet.',stream=True)
        r=self.client.get('/api/supervision').json()
        self.assertTrue(r['events']);self.assertIn('server_response_ms',r['metrics'])
        self.assertEqual(self.post('metrics',call_id=self.cid,name='barge_in_ms',ms=145).status_code,200)
        self.assertEqual(self.post('metrics',call_id=self.cid,name='barge_in_ms',ms=-10).status_code,422)
        self.assertIsNone(r['cost'])
    def test_websocket_origin_and_invalid_call_blocked(self):
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect('/api/audio',headers={'Origin':'https://unrelated.example'}):pass
