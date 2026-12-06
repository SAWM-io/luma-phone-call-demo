"""Cancelable local streaming STT, PCM framing shared with the Swift helper."""
import asyncio
import json
from pathlib import Path
import struct
from temps_reel import CALL_LANGUAGE

class TranscriptionFlux:
    def __init__(self, callback):
        self.callback=callback; self.proc=None; self.reader=None
        self.text='';self.final=False;self.total=0
        self.locale='en-US' if CALL_LANGUAGE.get()=='en' else 'fr-FR'

    async def start(self):
        self.proc=await asyncio.create_subprocess_exec(str(Path(__file__).with_name('transcrire_flux')),
            '--locale',self.locale,
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        async def read():
            while line:=await self.proc.stdout.readline():
                row=json.loads(line)
                self.text=row['text']; self.final=row['final']
                await self.callback(self.text,self.final)
        self.reader=asyncio.create_task(read())

    async def feed(self,data):
        if len(data)%2 or len(data)>64000: raise ValueError('PCM framing')
        self.total+=len(data)
        if self.total>16000*2*22: raise ValueError('Utterance too long')
        self.proc.stdin.write(struct.pack('!I',len(data))+data)
        await self.proc.stdin.drain()

    async def finish(self):
        self.proc.stdin.write(b'\0\0\0\0');await self.proc.stdin.drain()
        await asyncio.wait_for(self.reader,5)
        await asyncio.wait_for(self.proc.wait(),1)
        if self.proc.returncode: raise RuntimeError('Streaming STT unavailable')
        return self.text

    async def close(self):
        if self.reader:
            self.reader.cancel()
            try: await self.reader
            except (asyncio.CancelledError,RuntimeError,ValueError): pass
        if self.proc and self.proc.returncode is None:
            self.proc.kill();await self.proc.wait()
