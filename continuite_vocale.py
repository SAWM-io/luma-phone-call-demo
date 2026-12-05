"""Ephemeral within-call continuity from a sample already verified by Basira.

This never enrols a new identity and never stores a local template on disk.
Short/noisy/ambiguous samples abstain. It is not authentication or liveness.
"""
import asyncio
import hashlib
import os
from pathlib import Path
import struct
import sys

FRAME=struct.Struct('!I')
VECTOR=struct.Struct('<256d')
MATCH=.70
DIFFERENT=.38
MIN_BYTES=22400  # 700 ms of useful PCM, in addition to the remote-verified anchor.

def worker(model_path,expected_sha):
    import numpy as np
    import sherpa_onnx
    path=Path(model_path)
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=expected_sha or sherpa_onnx.__version__!='2.0.1': return 3
    engine=sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(
        model=str(path),num_threads=1,provider='cpu'))
    if engine.dim!=256:return 3
    def exact(n):
        data=b''
        while len(data)<n:
            part=sys.stdin.buffer.read(n-len(data))
            if not part:break
            data+=part
        return data
    while head:=exact(4):
        if len(head)!=4:return 2
        n,=FRAME.unpack(head)
        if n>384000 or n%2:return 2
        raw=exact(n)
        if len(raw)!=n:return 2
        result=b''
        if n>=MIN_BYTES:
            samples=np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768
            if np.sqrt(np.mean(samples*samples))>.002:
                stream=engine.create_stream();stream.accept_waveform(sample_rate=16000,waveform=samples);stream.input_finished()
                if engine.is_ready(stream):
                    vector=np.asarray(engine.compute(stream),dtype=np.float64)
                    norm=float(np.linalg.norm(vector))
                    if vector.shape==(256,) and np.isfinite(vector).all() and norm>1e-6:
                        result=(vector/norm).astype('<f8').tobytes()
        sys.stdout.buffer.write(FRAME.pack(len(result))+result);sys.stdout.buffer.flush()
        raw=b'';samples=None;stream=None;vector=None;result=b''
    return 0

class ContinuiteVocale:
    def __init__(self):
        from voix_locale import MODEL,PYTHON,MODEL_SHA256
        self.model=Path(os.getenv('LUMA_SPEAKER_MODEL',str(MODEL))).expanduser()
        self.python=Path(os.getenv('LUMA_SPEAKER_PYTHON',str(PYTHON))).expanduser()
        self.sha=MODEL_SHA256
        self.proc=None;self.lock=asyncio.Lock()

    def available(self):return self.model.is_file() and self.python.is_file()

    async def close(self):
        proc,self.proc=self.proc,None
        if proc:
            if proc.returncode is None:proc.kill()
            await proc.communicate()

    async def embed(self,pcm):
        if not self.available() or len(pcm)<MIN_BYTES or len(pcm)%2:return None
        async with self.lock:
            try:
                async with asyncio.timeout(3):
                    if not self.proc or self.proc.returncode is not None:
                        self.proc=await asyncio.create_subprocess_exec(str(self.python),'-IB',str(Path(__file__).resolve()),
                            '--worker',str(self.model),self.sha,stdin=asyncio.subprocess.PIPE,
                            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
                    data=pcm[:384000]
                    self.proc.stdin.write(FRAME.pack(len(data))+data);await self.proc.stdin.drain()
                    size,=FRAME.unpack(await self.proc.stdout.readexactly(4))
                    if size==0:return None
                    if size!=VECTOR.size:raise ValueError('Embedding frame')
                    vector=VECTOR.unpack(await self.proc.stdout.readexactly(size))
                    if not .999<sum(x*x for x in vector)<1.001:raise ValueError('Embedding norm')
                    return vector
            except asyncio.CancelledError:
                await self.close();raise
            except (OSError,ValueError,TimeoutError,EOFError):
                await self.close();return None

    async def warm(self):await self.embed(bytes(32000))

    async def check(self,pcm,anchor):
        vector=await self.embed(pcm)
        if not vector or not anchor:return {'decision':'uncertain','score':None}
        return self.score(vector,anchor)

    @staticmethod
    def score(vector,anchor):
        score=sum(a*b for a,b in zip(vector,anchor))
        return {'decision':'match' if score>=MATCH else 'different' if score<=DIFFERENT else 'uncertain','score':score}

if __name__=='__main__':
    if len(sys.argv)==4 and sys.argv[1]=='--worker':raise SystemExit(worker(sys.argv[2],sys.argv[3]))
    raise SystemExit(2)
