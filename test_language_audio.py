"""Per-call audio languages: isolated context, no provider calls in unit tests."""
import asyncio
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time
import unittest
from unittest.mock import AsyncMock,patch

import httpx

from audio_flux import TranscriptionFlux
from temps_reel import CALL_LANGUAGE
from voix_cartesia import VoixCartesia
from test_cartesia import CONFIG,Parts


class Languages(unittest.IsolatedAsyncioTestCase):
    async def test_cartesia_french_english_and_hesitation_caches_are_separate(self):
        sent=[]
        def handler(request):
            payload=json.loads(request.content);sent.append(payload)
            pcm=b'\x01\x00' if payload['language']=='en' else b'\x02\x00'
            return httpx.Response(200,stream=Parts([pcm]))
        voice=VoixCartesia(dict(CONFIG),httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        self.addAsyncCleanup(voice.close)
        async def speak(language,text):
            token=CALL_LANGUAGE.set(language)
            try:return b''.join([part async for part in voice.flux(text,'pensif')])
            finally:CALL_LANGUAGE.reset(token)
        self.assertEqual(await speak('en','Hmm…'),b'\x01\x00')
        self.assertEqual(await speak('fr','Hmm…'),b'\x02\x00')
        self.assertEqual(await speak('en','Hmm…'),b'\x01\x00')
        self.assertEqual([x['language'] for x in sent],['en','fr'])
        self.assertEqual(await speak('en','An uncached ordinary sentence.'),b'\x01\x00')
        self.assertEqual(await speak('en','An uncached ordinary sentence.'),b'\x01\x00')
        self.assertEqual(len(sent),4)
        self.assertEqual(len(voice._hesitations),2)

    async def test_parallel_cartesia_calls_keep_their_own_language_context(self):
        seen=[]
        def handler(request):
            seen.append(json.loads(request.content)['language'])
            return httpx.Response(200,stream=Parts([b'\x01\x00']))
        voice=VoixCartesia(dict(CONFIG),httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        self.addAsyncCleanup(voice.close)
        async def call(language):
            token=CALL_LANGUAGE.set(language)
            try:
                await asyncio.sleep(0)
                return b''.join([part async for part in voice.flux('A separate call.')])
            finally:CALL_LANGUAGE.reset(token)
        await asyncio.gather(call('en'),call('fr'))
        self.assertCountEqual(seen,['en','fr'])
        self.assertEqual(CALL_LANGUAGE.get(),'fr')

    async def test_stream_helper_freezes_the_call_locale_at_creation(self):
        class Input:
            def write(self,data):pass
            async def drain(self):pass
        class Process:
            def __init__(self):
                self.stdin=Input();self.stdout=asyncio.StreamReader();self.returncode=0
                self.stdout.feed_data(b'{"text":"Hello","final":true}\n');self.stdout.feed_eof()
            async def wait(self):return 0
        async def partial(text,final):pass
        for language,locale in [('en','en-US'),('fr','fr-FR')]:
            token=CALL_LANGUAGE.set(language)
            try:helper=TranscriptionFlux(partial)
            finally:CALL_LANGUAGE.reset(token)
            with patch('asyncio.create_subprocess_exec',new_callable=AsyncMock,return_value=Process()) as spawn:
                await helper.start()
                self.assertEqual(await helper.finish(),'Hello')
                self.assertEqual(spawn.call_args.args[-2:],('--locale',locale))
                await helper.close()


@unittest.skipUnless(os.getenv('LUMA_TEST_NATIVE_LANGUAGES')=='1','explicit local Apple ASR qualification')
class NativeLanguages(unittest.IsolatedAsyncioTestCase):
    async def test_installed_english_dictation_and_french_file_and_progressive_helpers(self):
        binary=os.getenv('LUMA_TEST_TRANSCRIRE','/private/tmp/luma-v18-transcrire')
        streaming=os.getenv('LUMA_TEST_TRANSCRIRE_FLUX','/private/tmp/luma-v18-transcrire-flux')
        installed=json.loads(subprocess.check_output([binary,'--list-locales'],text=True))
        self.assertIn('en_US',installed['dictation_transcriber'])
        self.assertIn('DictationTranscriber en_US',subprocess.check_output([binary,'--locale','en-US','--probe'],text=True))
        self.assertIn('fr_',subprocess.check_output([binary,'--probe'],text=True))
        invalid=subprocess.run([binary,'--locale','de-DE','--probe'],capture_output=True)
        self.assertEqual(invalid.returncode,2)
        records=[]
        fixtures=[('en-US','Samantha','Hello, I would like to check the renewal date of our contract and prepare the next meeting.',{'renewal','contract','meeting'}),
                  ('fr-FR','Thomas','Bonjour, je voudrais vérifier la date de renouvellement de notre contrat et préparer la prochaine réunion.',{'renouvellement','contrat','réunion'})]
        with tempfile.TemporaryDirectory(prefix='luma-native-languages-') as tmp:
            for locale,voice,words,required in fixtures:
                aiff=Path(tmp)/(locale+'.aiff');wav=Path(tmp)/(locale+'.wav')
                subprocess.run(['/usr/bin/say','-v',voice,'-r','155','-o',str(aiff),words],check=True)
                subprocess.run(['/opt/homebrew/bin/ffmpeg','-nostdin','-v','error','-i',str(aiff),'-ar','16000','-ac','1',str(wav)],check=True)
                pcm=subprocess.check_output(['/opt/homebrew/bin/ffmpeg','-nostdin','-v','error','-i',str(wav),'-f','s16le','pipe:1'])
                self.assertGreater(len(pcm),32000)
                begun=time.perf_counter()
                proc=await asyncio.create_subprocess_exec(binary,'--locale',locale,str(wav),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                stdout,_=await asyncio.wait_for(proc.communicate(),15)
                self.assertEqual(proc.returncode,0)
                text=stdout.decode().strip()
                self.assertTrue(required.issubset(set(re.findall(r'[^\W_]+',text.casefold()))),text)
                file_ms=round((time.perf_counter()-begun)*1000,1)
                proc=await asyncio.create_subprocess_exec(streaming,'--locale',locale,stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                emitted=[];nonempty=asyncio.Event()
                async def collect():
                    while line:=await proc.stdout.readline():
                        row=json.loads(line);emitted.append(row)
                        if row.get('text'):nonempty.set()
                reader=asyncio.create_task(collect());begun=time.perf_counter()
                try:
                    for position in range(0,len(pcm),16000):
                        chunk=pcm[position:position+16000]
                        proc.stdin.write(struct.pack('!I',len(chunk))+chunk)
                        await proc.stdin.drain();await asyncio.sleep(.025)
                    try:await asyncio.wait_for(nonempty.wait(),2)
                    except TimeoutError:pass
                    partial_before_end=any(x.get('text') and not x.get('final') for x in emitted)
                    proc.stdin.write(b'\0\0\0\0');await proc.stdin.drain()
                    await asyncio.wait_for(reader,15);await asyncio.wait_for(proc.wait(),1)
                    self.assertEqual(proc.returncode,0)
                    final=next(x['text'] for x in reversed(emitted) if x.get('final'))
                    self.assertTrue(required.issubset(set(re.findall(r'[^\W_]+',final.casefold()))),final)
                    records.append({'locale':locale,'file_ms':file_ms,'stream_ms':round((time.perf_counter()-begun)*1000,1),
                                    'partial_before_end':partial_before_end,'file_text':text,'stream_text':final})
                finally:
                    if proc.returncode is None:proc.kill();await proc.wait()
                    if not reader.done():reader.cancel()
        print(json.dumps({'local_only':True,'models_downloaded':False,'languages':records},ensure_ascii=False))


if __name__=='__main__':unittest.main()
