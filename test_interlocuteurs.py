"""Owner → declared guest → owner → same guest, with distinct synthetic voice vectors."""
import asyncio,base64,json,tempfile,unittest,os,threading,time
from unittest.mock import patch
from pathlib import Path
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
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
  self.assertFalse(self.model.sent[-1][2]);self.assertEqual(self.model.speakers[-1]['declared_name'],'ChatGPT')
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

 def test_ok_is_not_a_name_and_does_not_close_the_owner_profile(self):
  self.known()
  r=self.turn("Non j’ai pas la date sur moi, mais c’est OK normalement t’as bien trouvé les deux fils.")
  self.assertEqual(r['identity'],'owner');self.assertEqual(r['speaker_name'],'Camille')
  self.assertTrue(self.model.sent[-1][2])

 def test_owner_alias_conflict_is_cleared_after_a_real_departure_and_return(self):
  self.known();self.turn('Je suis Alice.',1000)
  self.assertEqual(self.turn('Je continue.',1000)['identity'],'guest')
  self.turn('Je suis TGPT, je prends le relais.',2000)
  r=self.turn('Ouais, je suis là, je reprends le fil de mon dossier.',1000)
  self.assertEqual(r['identity'],'owner')
  self.assertEqual(r['voice_tracking']['candidate'],'owner')
  self.assertTrue(self.model.sent[-1][2])

 def test_late_native_receipt_restores_owner_on_the_next_short_turn(self):
  self.turn('Je suis ChatGPT.',2000)
  release=threading.Event();original=self.mem.identify
  async def delayed(pcm):
   if pcm[:2]==b'\xe8\x03':
    while not release.is_set():await asyncio.sleep(.005)
   return await original(pcm)
  with patch.object(self.mem,'identify',side_effect=delayed),patch.dict(os.environ,{'LUMA_VOICE_DEADLINE':'.03'}):
   generated_before=len(self.model.sent)
   r=self.turn('Je reprends le dossier dont nous parlions ensemble.',1000,ms=3600)
   self.assertNotEqual(r['identity'],'owner')
   self.assertTrue(all(not row[2] for row in self.model.sent[generated_before:]))
   self.assertNotIn('ancien budget',r['say'])
   release.set()
   for _ in range(100):
    d=self.client.get('/api/supervision').json()
    if not d['voice_tracking'].get('native_pending'):break
    time.sleep(.005)
   r=self.turn('Je reprends le fil.',1000,ms=1400)
   self.assertEqual(r['identity'],'owner');self.assertEqual(self.model.speakers[-1]['memory_scope'],'person/private')
   self.turn('Tu te souviens de mon ancien budget ?',1000)
   self.assertTrue(self.model.sent[-1][2])

 def test_scores_are_exposed_without_raw_voice_vectors(self):
  self.known();self.turn('Je suis ChatGPT.',2000);r=self.turn('Je reprends.',1000)
  scores=r['voice_tracking'];self.assertEqual(scores['candidate'],'owner')
  self.assertFalse(scores['calibrated_probability'])
  self.assertEqual({v['speaker_id'] for v in scores['candidates']},{'owner',next(k for k in (x['speaker_id'] for x in scores['candidates']) if k!='owner')})
  self.assertNotIn('anchor',json.dumps(scores));self.assertNotIn('vector',json.dumps(scores))

 def test_a_prefetch_from_other_audio_cannot_identify_the_final_turn(self):
  import struct
  self.known();model=self.model
  class LiveSTT:
   def __init__(self,callback):pass
   async def start(self):pass
   async def feed(self,data):await asyncio.sleep(.005)
   async def finish(self):return model.words
   async def close(self):pass
  self.i+=1;tid=str(self.i);model.words='Je reprends la conversation.'
  owner=struct.pack('<h',1000)*(3600*16)
  with patch('serveur.TranscriptionFlux',LiveSTT):
   with self.client.websocket_connect('ws://127.0.0.1:8791/api/audio',headers={'Origin':'http://127.0.0.1:8791'}) as ws:
    ws.send_json({'call_id':self.cid,'turn_id':tid})
    for pos in range(0,len(owner),16000):ws.send_bytes(owner[pos:pos+16000])
    ws.send_json({'type':'end'})
    try:
     while True:ws.receive_json()
    except WebSocketDisconnect:pass
   # Same turn ID, different final audio: the old positive owner receipt is invalid for it.
   guest=struct.pack('<h',2000)*(3600*16)
   r=self.post('dialogue',call_id=self.cid,turn_id=tid,audio=base64.b64encode(guest).decode()).json()
  self.assertEqual(r['identity'],'guest');self.assertEqual(r['memory_write'],'temporary')
  self.assertNotIn('contrainte privée',r['say'])
  self.turn('Je continue cet échange.',2000)
  self.assertFalse(self.model.sent[-1][2])

 def test_named_handoff_continues_instead_of_repeating_the_introduction(self):
  self.known();self.turn('Je veux présenter quelqu’un pour la date de renouvellement.',1000)
  first=self.turn('Je m’appelle Tad GPT, je prends le relais.',2000)
  self.assertEqual(first['identity'],'guest');self.assertEqual(first['speaker_name'],'Tad GPT');key=first['speaker_id']
  for words in ['On parlait de la date de renouvellement.',
                'Je suis Chat GPT, je remplace Camille pour continuer l’échange.',
                'Bonjour, oui je vous écoute.', 'Je prends le relais pour la conversation.']:
   n=len(self.model.sent);r=self.turn(words,2000)
   self.assertEqual(r['speaker_id'],key)
   self.assertEqual(len(self.model.sent),n+1,'follow-up bypassed the model with a canned introduction')
   self.assertNotIn('je croyais',r['say']);self.assertNotIn('je pensais',r['say'])
   self.assertTrue(self.model.speakers[-1]['presentation_deja_faite'])
   self.assertFalse(self.model.sent[-1][2])
  self.assertEqual(self.model.speakers[-1]['declared_name'],'ChatGPT')
  self.assertIn('renouvellement',str(self.model.sent[-1][0]))
  self.assertNotIn('contrainte privée',str(self.model.sent[-1][0]))

 def test_uncertain_guest_fragment_does_not_restart_the_name_question(self):
  self.known();self.turn('Je suis Chat GPT.',2000)
  # A separate/unmatched voice must not inherit ChatGPT's private temporary history,
  # but the call must not fall into the canned identity-question loop either.
  self.turn('Une préférence confidentielle de cet invité.',2000)
  n=len(self.model.sent);other=self.turn('Bonjour, oui je vous écoute.',3000)
  self.assertEqual(len(self.model.sent),n+1)
  self.assertNotIn('À qui',other['say'])
  self.assertNotIn('confidentielle',str(self.model.sent[-1][0]))
  self.assertFalse(self.model.sent[-1][2])

 def test_streaming_preview_is_not_the_final_speaker_identity(self):
  import struct
  self.known();first=self.turn('Je suis Chat GPT.',2000)
  # Short rolling previews intentionally resemble another guest; the complete
  # utterance has the original speaker vector. Thresholds remain unchanged.
  observed=[]
  async def embedding(pcm):
   observed.append(len(pcm))
   i=2 if len(pcm)<90000 else 1
   return tuple(float(k==i) for k in range(256))
  model=self.model
  class LiveSTT:
   def __init__(self,callback):pass
   async def start(self):pass
   async def feed(self,data):await asyncio.sleep(.01)
   async def finish(self):return model.words
   async def close(self):pass
  self.i+=1;tid=str(self.i);model.words='On parlait de la date de renouvellement.'
  pcm=struct.pack('<h',2000)*(3600*16)
  with patch.object(Voices,'embed',side_effect=embedding),patch('serveur.TranscriptionFlux',LiveSTT):
   with self.client.websocket_connect('ws://127.0.0.1:8791/api/audio',headers={'Origin':'http://127.0.0.1:8791'}) as ws:
    ws.send_json({'call_id':self.cid,'turn_id':tid})
    for pos in range(0,len(pcm),16000):ws.send_bytes(pcm[pos:pos+16000])
    ws.send_json({'type':'end'})
    # Completion closes the WS, making the final transcript available to HTTP.
    try:
     while True:ws.receive_json()
    except WebSocketDisconnect:pass
   r=self.post('dialogue',call_id=self.cid,turn_id=tid,audio=base64.b64encode(pcm).decode()).json()
  self.assertEqual(r['speaker_id'],first['speaker_id'])
  self.assertTrue(any(n<90000 for n in observed));self.assertGreaterEqual(observed[-1],90000)
  self.assertEqual(self.model.speakers[-1]['declared_name'],'ChatGPT')
  self.assertNotIn('je croyais',r['say'])
