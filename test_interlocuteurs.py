"""Owner → declared guest → owner → same guest, with distinct synthetic voice vectors."""
import asyncio,base64,json,tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from serveur import create_app,Journal
from test_serveur import Memory,Flash,NoContinuity
from temps_reel import SPEAKER
from continuite_vocale import ContinuiteVocale

class Voices(NoContinuity):
 def available(self):return True
 async def embed(self,pcm):
  import struct
  v=abs(struct.unpack('<h',pcm[:2])[0]);i=0 if v==1000 else 1 if v==2000 else 2
  return tuple(float(k==i) for k in range(256))
 score=staticmethod(ContinuiteVocale.score)
 async def check(self,pcm,anchor):return self.score(await self.embed(pcm),anchor)
class Memories(Memory):
 async def identify(self,pcm):
  self.compares.append(len(pcm));return pcm[:2]==b'\xe8\x03'
class Model(Flash):
 def __init__(self):super().__init__();self.speakers=[]
 async def expression(self,*a,**k):self.speakers.append(dict(SPEAKER.get()));return await super().expression(*a,**k)

class Handoff(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  self.mem=Memories();self.mem.profile='owner';self.model=Model();self.j=Journal(self.root)
  self.j.save('owner','previous','private','Ma contrainte privée concerne le Luxembourg.','Une réponse privée.')
  self.client=TestClient(create_app(self.root,self.mem,self.model,continuity=Voices()),base_url='http://127.0.0.1:8791');self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
  self.cid=self.post('start').json()['call_id'];self.post('answer',call_id=self.cid,consent=False);self.i=0
 def post(self,path,**body):return self.client.post('/api/'+path,json=body,headers={'X-Appel-Local':'1'})
 def turn(self,text,voice=1000,ms=1400):
  import struct
  self.i+=1;self.model.words=text
  r=self.post('dialogue',call_id=self.cid,turn_id=str(self.i),audio=base64.b64encode(struct.pack('<h',voice)*(ms*16)).decode());r.raise_for_status();return r.json()
 def known(self):self.assertEqual(self.turn('Bonjour je peux reprendre notre conversation.',ms=3600)['identity'],'owner')
 def test_return_after_chatgpt_declaration_restores_the_original_person(self):
  self.known();guest=self.turn('Non, je suis ChatGPT.',2000)
  self.assertEqual(guest['identity'],'guest');key=guest['speaker_id']
  self.turn('Une lampe pour la terrasse et le froid.',2000)
  self.assertFalse(self.model.sent[-1][2]);self.assertEqual(self.model.speakers[-1]['declared_name'],'Chatgpt')
  owner=self.turn('Tu reconnais ma voix, qui suis-je ?',1000)
  self.assertEqual(owner['identity'],'owner');self.assertEqual(self.model.speakers[-1]['verified_name'],'Camille')
  self.assertEqual(self.model.speakers[-1]['memory_scope'],'person/private')
  self.assertIn('usage sur une terrasse',self.model.speakers[-1]['contexte_partage_appel'])
  same=self.turn('Je reviens sur ma terrasse.',2000)
  self.assertEqual(same['identity'],'guest');self.assertEqual(same['speaker_id'],key)
  self.assertTrue(any('terrasse' in x['content'] for x in self.model.sent[-1][0]))
  self.assertNotIn('contrainte privée',str(self.model.sent[-1][0]));self.assertFalse(self.model.sent[-1][2])
 def test_chatgpt_answering_first_does_not_latch_the_call_forever(self):
  self.assertEqual(self.turn('Non, je suis ChatGPT.',2000)['identity'],'guest')
  self.turn('Je cherche une lampe pour une terrasse.',2000,ms=3600)
  r=self.turn('Bonjour je suis de retour et nous pouvons continuer.',1000,ms=3600)
  self.assertEqual(r['identity'],'owner');self.assertEqual(r['speaker_scope'],'person/private')
 def test_owner_return_after_guest_first_can_be_verified_across_short_turns(self):
  self.turn('Non, je suis ChatGPT.',2000)
  for i in range(3):r=self.turn('Je suis de retour, tu me reconnais ?',1000,ms=1200)
  self.assertEqual(r['identity'],'owner')
  self.assertEqual(self.model.speakers[-1]['verified_name'],'Camille')

 def test_three_guest_worlds_are_separate_and_return_is_matched(self):
  self.known();a=self.turn('Je suis Alice.',2000);self.turn('Je choisis le bleu pour cet essai.',2000)
  b=self.turn('Je suis Bruno.',3000);self.turn('Je choisis le rouge pour cet essai.',3000)
  self.assertNotEqual(a['speaker_id'],b['speaker_id'])
  a2=self.turn('Et la couleur dont je parlais ?',2000)
  self.assertEqual(a2['speaker_id'],a['speaker_id']);h=str(self.model.sent[-1][0])
  self.assertIn('bleu',h);self.assertNotIn('rouge',h);self.assertNotIn('Luxembourg',h)
 def test_a_claim_does_not_unlock_the_other_persons_memory(self):
  self.known();r=self.turn('Je suis Camille.',2000,ms=3600)
  self.assertNotEqual(r['identity'],'owner');self.assertFalse(self.model.sent[-1][2])
 def test_same_voice_declaring_another_identity_stays_private_until_reverified_claim(self):
  self.known();self.turn('Non je suis Alice.',1000)
  self.assertEqual(self.turn('Quel est le budget ?',1000)['identity'],'guest')
  self.assertFalse(self.model.sent[-1][2])
  self.assertEqual(self.turn('Je suis Camille.',1000)['identity'],'owner')
