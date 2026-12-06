"""Fault-injection tests: provider failures never masquerade as telephone/network failures."""
import asyncio,json,unittest
from unittest.mock import patch
import httpx
from modele import Modele,ErreurGeneration
from temps_reel import EMIT,SPEAKER

def packet(text='',finish=None,**extra):
 return ('data: '+json.dumps({'choices':[{'delta':{'content':text,**extra},'finish_reason':finish}]})+'\n\n').encode()
class Stream(httpx.AsyncByteStream):
 def __init__(self,parts):self.parts=parts;self.closed=False
 async def __aiter__(self):
  for p in self.parts:
   if isinstance(p,BaseException):raise p
   if isinstance(p,asyncio.Event):await p.wait()
   else:yield p
 async def aclose(self):self.closed=True

class Resilience(unittest.IsolatedAsyncioTestCase):
 async def setup_model(self,responses):
  self.requests=[];self.streams=[];self.events=[];self.model=Modele();await self.model.http.aclose()
  async def handle(req):
   self.requests.append(json.loads(req.content));status,parts=responses[min(len(self.requests)-1,len(responses)-1)]
   stream=Stream(parts);self.streams.append(stream);return httpx.Response(status,stream=stream)
  self.model.http=httpx.AsyncClient(transport=httpx.MockTransport(handle))
  self.key=patch('modele._key',return_value='local-test');self.key.start();self.addCleanup(self.key.stop)
  self.token=EMIT.set(lambda k,d:self.events.append((k,d)))
  self.addCleanup(EMIT.reset,self.token);self.addAsyncCleanup(self.model.close)
 async def respond(self):return await self.model.expression([],"La lampe convient-elle à une terrasse froide ?",[],False,guest=True)
 def sentences(self):return [d['text'] for k,d in self.events if k=='sentence']
 async def test_blank_json_retries_plain_once_and_streams_actual_words(self):
  await self.setup_model([(200,[packet(' '*150,finish='stop')]),(200,[packet('Je ne connais pas sa résistance au froid.',finish='stop')])])
  rep=await self.respond();self.assertIn('froid',rep.texte);self.assertEqual(len(self.requests),2)
  self.assertNotIn('response_format',self.requests[1]);self.assertEqual(len(self.sentences()),1)
  self.assertTrue(any(k=='llm.retry' and d['code']=='provider_blank_json' for k,d in self.events))
 async def test_complete_text_survives_truncated_opinion_annex(self):
  raw='{"ton":"curieux","texte":"Vous voulez un usage en extérieur ?","avis":{"beliefs":['
  await self.setup_model([(200,[packet(raw,finish='length')])]);rep=await self.respond()
  self.assertEqual(rep.texte,'Vous voulez un usage en extérieur ?');self.assertIsNone(rep.avis);self.assertEqual(len(self.requests),1)
  self.assertEqual(self.sentences(),[rep.texte])
 async def test_truncated_text_keeps_only_complete_delivered_sentence_without_replay(self):
  await self.setup_model([(200,[packet('{"ton":"pose","texte":"Une première phrase complète. Une fin coup',finish='length')])])
  rep=await self.respond();self.assertEqual(rep.texte,'Une première phrase complète.')
  self.assertEqual(len(self.requests),1);self.assertEqual(self.sentences(),[rep.texte])
 async def test_disconnect_after_speech_does_not_repeat_the_speech(self):
  await self.setup_model([(200,[packet('{"ton":"pose","texte":"Une première phrase complète. La'),httpx.ReadError('socket')])])
  rep=await self.respond();self.assertEqual(self.sentences(),[rep.texte]);self.assertEqual(len(self.requests),1)
 async def test_two_network_failures_are_reported_with_actual_category(self):
  await self.setup_model([(200,[httpx.ReadError('socket')])])
  with self.assertRaises(ErreurGeneration) as caught:await self.respond()
  self.assertEqual(caught.exception.code,'provider_network');self.assertEqual(len(self.requests),2)
 async def test_auth_failure_is_not_retried(self):
  await self.setup_model([(401,[])])
  with self.assertRaises(ErreurGeneration) as caught:await self.respond()
  self.assertEqual(caught.exception.code,'provider_http_401');self.assertEqual(len(self.requests),1)
 async def test_cancel_closes_stream_without_retry(self):
  await self.setup_model([(200,[packet('{"ton":"pose","texte":"'),asyncio.Event()])])
  task=asyncio.create_task(self.respond())
  while not self.streams:await asyncio.sleep(0)
  await asyncio.sleep(.01);task.cancel()
  with self.assertRaises(asyncio.CancelledError):await task
  self.assertEqual(len(self.requests),1);self.assertTrue(self.streams[0].closed)
 async def test_reasoning_is_never_used_as_speech(self):
  await self.setup_model([(200,[packet('',finish='stop',reasoning_content='private reasoning never spoken')]),(200,[packet('Je vous écoute, quelle est la question ?',finish='stop')])])
  rep=await self.respond();self.assertNotIn('reasoning',rep.texte);self.assertNotIn('private',str(self.sentences()))
 async def test_recovery_keeps_current_speaker_metadata(self):
  await self.setup_model([(200,[packet(' ',finish='stop')]),(200,[packet('Oui Camille, je vous reconnais.',finish='stop')])])
  token=SPEAKER.set({'verified_name':'Camille','recognition':'local_owner'})
  try:await self.model.expression([],"Tu reconnais ma voix ?",[],False,name='Camille')
  finally:SPEAKER.reset(token)
  body=self.requests[-1];self.assertIn('interlocuteur_actuel',body['messages'][0]['content'])
  self.assertEqual(json.loads(body['messages'][-1]['content'])['interlocuteur_actuel']['verified_name'],'Camille')
