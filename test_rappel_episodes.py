"""Episodic recall regression tests. All memories here are explicit synthetic fixtures."""
import asyncio
import base64
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from serveur import Journal,create_app
from temps_reel import MemoryRouter
from test_serveur import Memory,Flash,NoContinuity
from expression import Replique
from modele import ErreurGeneration

class Continuity(NoContinuity):
    decision='match'
    def available(self):return True
    async def embed(self,_):
        score=1. if self.decision=='match' else 0. if self.decision=='different' else .5
        return (score,(1-score*score)**.5)+(0.,)*254
    async def check(self,pcm,anchor):return {'decision':self.decision,'score':.88 if self.decision=='match' else .2 if self.decision=='different' else .5}

class Routing(unittest.TestCase):
    def test_french_historical_phrases_and_named_topic(self):
        for s in ('Nos anciens dialogues sur le Luxembourg','Vous vous souvenez de notre discussion ?','Tu te souviens du voyage ?','On avait parlé de ce projet.','Fais un flashback.'):
            self.assertTrue(MemoryRouter.explicit(s),s)
        q=MemoryRouter.query('Tu te souviens du Luxembourg ?')
        self.assertTrue(q.startswith('luxembourg'))
        self.assertIn('couchette',MemoryRouter.query('Que me conseillez-vous ?','Je lis en couchette.'))
        self.assertFalse(MemoryRouter.compatible('budget de la lampe','nos projets au Luxembourg'))
        self.assertTrue(MemoryRouter.compatible('Je te parle du Luxembourg','Et le Luxembourg alors ?'))

    def test_local_episode_beyond_last_eight_turns_is_scoped(self):
        with tempfile.TemporaryDirectory() as d:
            j=Journal(Path(d))
            j.save('alice','old','lux','Mon projet est un voyage au Luxembourg.','Vous préparez ce voyage en mai.')
            j.save('bob','other','secret','Mon voyage au Luxembourg coûte 999 euros.','Noté.')
            for i in range(30):j.save('alice','new',str(i),'Autre sujet '+str(i),'Une autre réponse.')
            self.assertNotIn('Luxembourg',str(j.history('alice')))
            rows=j.recall_local('alice','Nos anciens dialogues sur le Luxembourg')
            self.assertEqual(len(rows),1);self.assertIn('mai',rows[0]['texte']);self.assertNotIn('999',str(rows))
            self.assertEqual(rows[0]['type'],'dialogue_local')

class Episodes(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.mem=Memory();self.mem.profile='owner';self.flash=Flash();self.voice=Continuity()
        self.journal=Journal(self.root)
        self.journal.save('owner','previous','lux','Je prépare mon voyage au Luxembourg pour avril.','Vous voulez vérifier le transport.')
        for i in range(20):self.journal.save('owner','previous',str(i),'Je discute du travail '+str(i),'D’accord.')
        self.client=TestClient(create_app(self.root,self.mem,self.flash,continuity=self.voice),base_url='http://127.0.0.1:8791')
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.cid=self.post('start').json()['call_id'];self.post('answer',call_id=self.cid,consent=False);self.i=0
    def post(self,path,**body):return self.client.post('/api/'+path,json=body,headers={'X-Appel-Local':'1'})
    def turn(self,text,ms=3600):
        self.flash.words=text;self.i+=1
        return self.post('dialogue',call_id=self.cid,turn_id=str(self.i),audio=base64.b64encode(b'\xf4\x02'*(ms*16)).decode())
    def known(self):
        r=self.turn('Bonjour je suis prêt pour reprendre notre conversation.')
        self.assertEqual(r.json()['identity'],'owner')
    def test_short_recognized_followup_recalls_old_topic_without_repeating_story(self):
        self.known();r=self.turn('Et le Luxembourg alors ?',ms=1300).json()
        self.assertEqual(r['speaker_state'],'known')
        self.assertIn('Luxembourg',str(self.flash.sent[-1][2]));self.assertIn('avril',str(self.flash.sent[-1][2]))
        self.assertFalse(self.flash.sent[-1][-1].get('guest'))
        self.assertTrue(self.journal.run("SELECT 1 FROM turns WHERE heard='Et le Luxembourg alors ?'"))
    def test_new_short_speaker_has_no_owner_history(self):
        self.known();self.voice.decision='different'
        self.assertEqual(self.turn('Et le Luxembourg alors ?',ms=1300).json()['identity'],'guest')
        self.turn('Et notre voyage alors ?',ms=1300)
        self.assertFalse(self.flash.sent[-1][2]);self.assertNotIn('avril',str(self.flash.sent[-1][0]))
    def test_uncertain_short_speaker_is_not_persisted_as_owner(self):
        self.known();self.voice.decision='uncertain'
        r=self.turn('Et le Luxembourg alors ?',ms=1300).json()
        self.assertEqual(r['speaker_state'],'uncertain');self.assertTrue(self.flash.sent[-1][-1]['guest'])
        self.assertFalse(self.journal.run("SELECT 1 FROM turns WHERE heard='Et le Luxembourg alors ?'"))
    def test_failed_generation_does_not_lose_verified_user_words(self):
        self.known()
        async def fail(*a,**k):raise ErreurGeneration('Essai de panne')
        self.flash.expression=fail
        r=self.turn('Je veux aller au Luxembourg en septembre.',ms=1500)
        self.assertEqual(r.status_code,503)
        deadline=time.monotonic()+1
        while time.monotonic()<deadline and not any('septembre' in u for u,_,_ in self.mem.writes):time.sleep(.02)
        row=next((x for x in self.mem.writes if 'septembre' in x[0]),None)
        self.assertIsNotNone(row);self.assertEqual(row[1],'')
        self.assertIn('septembre',str(self.journal.recall_local('owner','Luxembourg')))
    def test_cloud_outage_preserves_actual_local_episode(self):
        self.known();self.mem.unavailable=True
        r=self.turn('Nos anciens dialogues sur le Luxembourg.',ms=1800).json()
        self.assertEqual(r['speaker_state'],'known')
        self.assertIn('avril',str(self.flash.sent[-1][2]))
        self.assertNotIn('redire',r['say'])
