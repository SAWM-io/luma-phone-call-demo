"""Deterministic streaming, cancellation and credential-boundary tests; no paid calls."""
import asyncio
import io
import json
from pathlib import Path
import struct
import tempfile
import threading
import unittest
import wave

import httpx
from fastapi.testclient import TestClient

from serveur import create_app
from test_serveur import Memory, Flash, NoContinuity
from voix_cartesia import VoixCartesia, ErreurVoix

CONFIG = {'api_key':'test-secret-only', 'voice_id':'test-voice',
          'model_id':'sonic-3.6', 'api_version':'2026-08-14'}


class Parts(httpx.AsyncByteStream):
    def __init__(self, chunks, gate=None, fault=False):
        self.chunks, self.gate, self.fault = chunks, gate, fault
        self.closed = False

    async def __aiter__(self):
        for i, part in enumerate(self.chunks):
            if i and self.gate:
                await self.gate.wait()
            yield part
        if self.fault:
            raise httpx.ReadError('injected read failure')

    async def aclose(self):
        self.closed = True


class Cartesia(unittest.IsolatedAsyncioTestCase):
    def voice(self, handler):
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        v=VoixCartesia(dict(CONFIG),client)
        self.addAsyncCleanup(v.close)
        return v

    async def test_first_pcm_arrives_before_generation_finishes(self):
        gate=asyncio.Event();parts=Parts([b'\x01\x02',b'\x03\x04'],gate)
        requests=[]
        def handler(req):
            requests.append(req)
            return httpx.Response(200,stream=parts)
        v=self.voice(handler)
        gen=v.flux('Bonjour, je vous écoute.','empathique')
        self.assertEqual(await asyncio.wait_for(anext(gen),.1),b'\x01\x02')
        self.assertFalse(gate.is_set())
        gate.set();self.assertEqual([x async for x in gen],[b'\x03\x04'])
        payload=json.loads(requests[0].content)
        self.assertEqual(payload['voice'],{'id':'test-voice'})
        self.assertEqual(payload['language'],'fr')
        self.assertEqual(payload['output_format'],{'container':'raw','encoding':'pcm_s16le','sample_rate':24000})
        self.assertEqual(payload['generation_config'],{'speed':.96})
        self.assertEqual(requests[0].headers['Authorization'],'Bearer test-secret-only')
        self.assertNotIn('secret',json.dumps(v.status()))
        self.assertTrue(parts.closed)

    async def test_pcm_sample_split_between_network_packets(self):
        v=self.voice(lambda _:httpx.Response(200,stream=Parts([b'a',b'bc',b'def'])))
        self.assertEqual(b''.join([x async for x in v.flux('test')]),b'abcdef')

    async def test_invalid_last_sample_is_an_error(self):
        v=self.voice(lambda _:httpx.Response(200,stream=Parts([b'abc'])))
        with self.assertRaises(ErreurVoix):
            _=[x async for x in v.flux('test')]

    async def test_pre_audio_network_failure_retried_once(self):
        seen=[]
        def handler(req):
            seen.append(req)
            if len(seen)==1:raise httpx.ConnectError('test')
            return httpx.Response(200,stream=Parts([b'ab']))
        v=self.voice(handler)
        self.assertEqual([x async for x in v.flux('test')],[b'ab'])
        self.assertEqual(len(seen),2)

    async def test_no_repetition_after_first_audio(self):
        seen=[]
        def handler(req):
            seen.append(req);return httpx.Response(200,stream=Parts([b'ab'],fault=True))
        v=self.voice(handler);gen=v.flux('test')
        self.assertEqual(await anext(gen),b'ab')
        with self.assertRaises(ErreurVoix):await anext(gen)
        self.assertEqual(len(seen),1)

    async def test_auth_failure_has_no_retry_or_secret_leak(self):
        seen=[]
        def handler(req):
            seen.append(req);return httpx.Response(401,json={'message':'test-secret-only'})
        v=self.voice(handler)
        with self.assertRaises(ErreurVoix) as exc:_=[x async for x in v.flux('test')]
        self.assertEqual(exc.exception.code,'cartesia_http_401')
        self.assertNotIn('secret',str(exc.exception))
        self.assertEqual(len(seen),1)

    async def test_cancellation_closes_provider_stream(self):
        parts=Parts([b'ab',b'cd'],asyncio.Event())
        v=self.voice(lambda _:httpx.Response(200,stream=parts));gen=v.flux('test')
        self.assertEqual(await anext(gen),b'ab')
        task=asyncio.create_task(anext(gen));await asyncio.sleep(0);task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertTrue(parts.closed)

    async def test_cache_contains_fixed_public_fillers_only(self):
        seen=[]
        def handler(req):seen.append(req);return httpx.Response(200,stream=Parts([b'ab']))
        v=self.voice(handler)
        for text in ['Hmm…','Hmm…','Mon budget est privé.','Mon budget est privé.']:
            _=[x async for x in v.flux(text,'pensif')]
        self.assertEqual(len(seen),3)
        self.assertEqual(len(v._hesitations),1)

    async def test_legacy_wav_endpoint_and_free_startup(self):
        seen=[]
        def handler(req):seen.append(req);return httpx.Response(200,stream=Parts([b'abcd']))
        v=self.voice(handler);await v.prechauffer();self.assertEqual(seen,[])
        wav=await v.synthese('test')
        with wave.open(io.BytesIO(wav),'rb') as f:
            self.assertEqual(f.getparams()[:3],(1,2,24000))
            self.assertEqual(f.readframes(2),b'abcd')


class FakeVoice:
    def __init__(self):
        self.mode='ok';self.started=threading.Event();self.closed=threading.Event()
    async def prechauffer(self):pass
    async def close(self):pass
    def status(self):return {'ok':True,'provider':'cartesia','streaming':True}
    async def flux(self,text,ton):
        try:
            if self.mode=='error':raise ErreurVoix('cartesia_http_401')
            self.started.set()
            yield b'abcd'
            if self.mode=='hang':await asyncio.sleep(30)
            if self.mode=='partial':raise ErreurVoix('cartesia_network')
            yield b'ef'
        finally:self.closed.set()


class AudioRoute(unittest.TestCase):
    def setUp(self):
        self.root=tempfile.TemporaryDirectory();self.addCleanup(self.root.cleanup)
        self.voice=FakeVoice()
        self.client=TestClient(create_app(Path(self.root.name),Memory(),Flash(),NoContinuity(),self.voice),
                               base_url='http://127.0.0.1:8791')
        self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
    def post(self,path,**body):
        return self.client.post('/api/'+path,json=body,headers={'X-Appel-Local':'1'})

    def test_protocol_has_explicit_end_and_valid_pcm(self):
        r=self.post('say/stream',text='Bonjour')
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.headers['X-Audio-Protocol'],'pcm16le-framed')
        self.assertEqual(r.content,struct.pack('!I',4)+b'abcd'+struct.pack('!I',2)+b'ef'+b'\0'*4)

    def test_error_before_audio_is_http_failure(self):
        self.voice.mode='error';r=self.post('say/stream',text='Bonjour')
        self.assertEqual(r.status_code,503)
        self.assertNotIn('401',r.text)

    def test_error_after_audio_has_error_frame_not_success(self):
        self.voice.mode='partial';r=self.post('say/stream',text='Bonjour')
        self.assertEqual(r.content,struct.pack('!I',4)+b'abcd'+b'\xff'*4)

    def test_barge_in_cancels_active_provider(self):
        cid=self.post('start').json()['call_id']
        self.post('answer',call_id=cid,consent=True)
        self.voice.mode='hang';results=[]
        worker=threading.Thread(target=lambda:results.append(self.post('say/stream',text='Bonjour',call_id=cid,turn_id='t')))
        worker.start();self.addCleanup(worker.join,2)
        self.assertTrue(self.voice.started.wait(1))
        self.assertEqual(self.post('interrupt',call_id=cid,turn_id='t').status_code,200)
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertTrue(self.voice.closed.is_set())

    def test_audio_route_keeps_local_origin_guards(self):
        r=self.client.post('/api/say/stream',json={'text':'test'})
        self.assertEqual(r.status_code,403)
        r=self.client.post('/api/say/stream',json={'text':'test'},headers={'X-Appel-Local':'1','Origin':'https://example.com'})
        self.assertEqual(r.status_code,403)


if __name__=='__main__':unittest.main()
