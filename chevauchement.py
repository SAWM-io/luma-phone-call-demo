"""Local overlap detection and optional two-speaker separation, never identity proof.

Only the isolated worker imports ONNX Runtime. Audio stays in RAM and retains
its original mono PCM16LE/16 kHz timeline. Noncausal models are chunked, not
advertised as causal streaming; uncertain/unavailable never means clean audio.
"""
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import sys
import time

SAMPLE_RATE=16000
MAX_BYTES=384000  # 12 s; reject longer requests instead of analysing a prefix.
MIN_BYTES=32000
DETECTOR_SHA256='057ee564753071c0b09b5b611648b50ac188d50846bff5f01e9f7bbf1591ea25'
# Set only to the independently verified extracted ONNX digest, never a manifest value.
SEPARATOR_SHA256='22185d8e13bf5251c0eeab09e52099ac76c063cd9a5e5df1f5c242f535f6f151'
PADDED_EXPORT_SHA256='22185d8e13bf5251c0eeab09e52099ac76c063cd9a5e5df1f5c242f535f6f151'
FRAME=struct.Struct('!I')
REQUEST=struct.Struct('!IB')
MAX_META=4096


def result(status,*,overlap_ms=0,speech_ms=0,compute_ms=0,tracks=None,reason=None):
    out={'status':status,'overlap_ms':overlap_ms,'speech_ms':speech_ms,
         'compute_ms':round(compute_ms,2)}
    if tracks is not None:out['tracks']=tracks
    if reason:out['reason']=reason
    return out


def probabilities(rows):
    """The seven outputs are powerset logits/log-probabilities, not speakers."""
    values=[]
    for row in rows:
        if len(row)!=7:raise ValueError('detector classes')
        row=[float(x) for x in row]
        if not all(math.isfinite(x) for x in row):raise ValueError('detector finite')
        top=max(row);exps=[math.exp(x-top) for x in row];total=sum(exps)
        values.append([x/total for x in exps])
    if not values:raise ValueError('empty detector')
    return values


def summarize_windows(windows,sample_count):
    """Fuse overlapping 10 s windows onto the ORIGINAL 20 ms audio bins.

    Each tuple is (start_sample, window_samples, seven-class frame logits).
    Pyannote's receptive field is 991 samples and its frame stride is 270.
    Speaker slot permutations do not affect silence or pair probabilities.
    """
    if not isinstance(sample_count,int) or not 1<=sample_count<=MAX_BYTES//2:
        raise ValueError('sample count')
    bins=(sample_count+319)//320
    paired=[0.]*bins;spoken=[0.]*bins;weights=[0.]*bins
    for start,length,rows in windows:
        if type(start) is not int or type(length) is not int or start<0 or length<991 or start+length>sample_count:
            raise ValueError('window timeline')
        ps=probabilities(rows)
        expected=(length-991)//270+1
        if abs(len(ps)-expected)>2:raise ValueError('detector frames')
        first=start//320;last=(start+length+319)//320
        for i in range(first,last):
            midpoint=(max(i*320,start)+min((i+1)*320,start+length))/2-start
            frame=max(0,min(len(ps)-1,round((midpoint-495)/270)))
            # Downweight the noncausal window edges when another window covers them.
            weight=max(.1,min(1.,midpoint/8000,(length-midpoint)/8000))
            p=ps[frame]
            paired[i]+=sum(p[4:7])*weight;spoken[i]+=(1-p[0])*weight;weights[i]+=weight
    if not windows or any(x<=0 for x in weights):raise ValueError('uncovered audio')
    overlap=speech=ambiguous=0.
    for i,weight in enumerate(weights):
        duration=min(320,sample_count-i*320)/16
        pair=paired[i]/weight;voice=spoken[i]/weight
        if pair>=.5:overlap+=duration
        elif pair>=.25:ambiguous+=duration
        if voice>=.5:speech+=duration
    status='overlap' if overlap>=200 else 'uncertain' if overlap+ambiguous>=200 else 'clean'
    duration=sample_count/16
    return result(status,overlap_ms=min(round(overlap),duration),speech_ms=min(round(speech),duration))


def checked_asset(path,expected):
    if not expected or len(expected)!=64:return False
    try:
        with Path(path).open('rb') as handle:
            return hashlib.file_digest(handle,'sha256').hexdigest()==expected
    except OSError:return False


def _session_input(session,samples,np):
    inputs=session.get_inputs()
    if len(inputs)!=1 or inputs[0].type!='tensor(float)':raise ValueError('model input')
    shape=inputs[0].shape
    if not 1<=len(shape)<=3:raise ValueError('model rank')
    for dimension in shape[:-1]:
        if isinstance(dimension,int) and dimension!=1:raise ValueError('model batch')
    length=shape[-1]
    wanted=length if isinstance(length,int) else len(samples)
    if not len(samples)<=wanted<=MAX_BYTES//2:raise ValueError('model length')
    data=np.pad(samples,(0,wanted-len(samples))) if wanted>len(samples) else samples
    return inputs[0].name,data.reshape((1,)*(len(shape)-1)+(wanted,)),wanted


def rescale_tracks(samples,tracks,np):
    """Resolve SI-SDR gain/polarity ambiguity against the original mixture.

    Asteroid also restores output gain before PCM export (asteroid/separate.py
    and dsp/normalization.py). This uses a joint float64 least-squares fit,
    rejecting cancellation, weak sources and poor reconstruction instead of
    making arbitrary model amplitudes audible with independent peak scaling.
    These are signal-quality guards, never evidence of a person's identity.
    """
    mixture=np.asarray(samples,dtype=np.float64)
    estimates=np.asarray(tracks,dtype=np.float64)
    if mixture.ndim!=1 or estimates.shape!=(2,len(mixture)) or not len(mixture):
        raise ValueError('rescaling shape')
    if not np.isfinite(mixture).all() or not np.isfinite(estimates).all():
        raise ValueError('rescaling finite')
    if float(np.max(np.abs(estimates)))>1e12:raise ValueError('separator amplitude')
    mixture=mixture-mixture.mean()
    centred=estimates-estimates.mean(axis=1,keepdims=True)
    energy=np.sqrt(np.mean(centred*centred,axis=1))
    mixture_rms=float(np.sqrt(np.mean(mixture*mixture)))
    if mixture_rms<1e-6 or np.any(energy<1e-15):raise ValueError('silent source')
    normalized=centred/energy[:,None]
    correlation=float(np.mean(normalized[0]*normalized[1]))
    if abs(correlation)>.95:raise ValueError('source cancellation')
    gains,_,rank,singular=np.linalg.lstsq(normalized.T,mixture,rcond=None)
    if rank!=2 or len(singular)!=2 or singular[-1]<=singular[0]*1e-6:
        raise ValueError('rescaling rank')
    scaled=normalized*gains[:,None]
    residual=float(np.sqrt(np.mean((mixture-scaled.sum(axis=0))**2)))/mixture_rms
    if not math.isfinite(residual) or residual>.25:raise ValueError('mixture reconstruction')
    rms=np.sqrt(np.mean(scaled*scaled,axis=1))
    if np.any(rms<max(1e-4,mixture_rms*.05)):raise ValueError('weak source')
    if not np.isfinite(scaled).all() or float(np.max(np.abs(scaled)))>1.2:
        raise ValueError('scaled amplitude')
    return scaled


def _separate(session,samples,np):
    name,data,wanted=_session_input(session,samples,np)
    outputs=session.run(None,{name:data})
    if len(outputs)!=1:raise ValueError('separator outputs')
    tracks=np.asarray(outputs[0])
    if tracks.ndim==3 and tracks.shape[0]==1:tracks=tracks[0]
    if tracks.ndim!=2:raise ValueError('separator rank')
    if tracks.shape[1]==2 and tracks.shape[0]!=2:tracks=tracks.T
    padding=(tracks.shape[1]-wanted) if tracks.shape[0]==2 else -1
    # Only the independently pinned two-dimensional export documents possible
    # right padding. Other graphs must return the exact original sample count.
    known_padding=(SEPARATOR_SHA256==PADDED_EXPORT_SHA256 and
                   session.get_inputs()[0].name=='mixture' and
                   len(session.get_inputs()[0].shape)==2 and 0<=padding<=32)
    if tracks.shape!=(2,wanted) and not known_padding:raise ValueError('separator shape')
    tracks=tracks[:,:len(samples)]
    tracks=rescale_tracks(samples,tracks,np)
    # Source ordering is arbitrary. No speaker identity is attached to these tracks.
    return [(np.clip(track,-1.,1.)*32767).astype('<i2').tobytes() for track in tracks]


def worker(runtime,detector_path,separator_path):
    """Binary framed stdin/stdout only. Never write raw audio or model output to disk."""
    sys.path.insert(0,str(Path(runtime).resolve()))
    import numpy as np
    import onnxruntime as ort
    ort.disable_telemetry_events()
    if not checked_asset(detector_path,DETECTOR_SHA256):return 3
    options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
    options.log_severity_level=4
    detector=ort.InferenceSession(str(detector_path),sess_options=options,providers=['CPUExecutionProvider'])
    separator=None
    separator_ready=checked_asset(separator_path,SEPARATOR_SHA256)
    def exact(n):
        parts=[];left=n
        while left:
            part=sys.stdin.buffer.read(left)
            if not part:break
            parts.append(part);left-=len(part)
        return b''.join(parts)
    while header:=exact(REQUEST.size):
        if len(header)!=REQUEST.size:return 2
        size,wants_tracks=REQUEST.unpack(header)
        if size>MAX_BYTES or size%2 or wants_tracks not in (0,1):return 2
        raw=exact(size)
        if len(raw)!=size:return 2
        began=time.perf_counter();tracks=[]
        try:
            if size<MIN_BYTES:
                outcome=result('uncertain',reason='short_audio')
            else:
                samples=np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768.
                if not np.any(samples):outcome=result('clean')
                else:
                    starts=[0] if len(samples)<=160000 else [0,len(samples)-160000]
                    windows=[]
                    for start in starts:
                        audio=samples[start:start+160000]
                        name,data,wanted=_session_input(detector,audio,np)
                        # The pinned export has a dynamic sample axis; reject a
                        # different graph rather than inventing padding timestamps.
                        if wanted!=len(audio):raise ValueError('detector padding')
                        outputs=detector.run(None,{name:data})
                        if len(outputs)!=1:raise ValueError('detector outputs')
                        scores=np.asarray(outputs[0])
                        if scores.ndim!=3 or scores.shape[0]!=1 or scores.shape[2]!=7:
                            raise ValueError('detector output shape')
                        windows.append((start,len(audio),scores[0].tolist()))
                    outcome=summarize_windows(windows,len(samples))
                if wants_tracks and outcome['status']=='overlap':
                    if not separator_ready:outcome['reason']='separator_unavailable'
                    else:
                        try:
                            if separator is None:
                                separator=ort.InferenceSession(str(separator_path),sess_options=options,providers=['CPUExecutionProvider'])
                            tracks=_separate(separator,samples,np)
                        except (RuntimeError,ValueError,TypeError):outcome['reason']='separation_failed'
        except Exception:
            outcome=result('unavailable',reason='analysis_failed');tracks=[]
        outcome['compute_ms']=round((time.perf_counter()-began)*1000,2)
        outcome['track_lengths']=[len(track) for track in tracks]
        metadata=json.dumps(outcome,separators=(',',':'),allow_nan=False).encode()
        sys.stdout.buffer.write(FRAME.pack(len(metadata))+metadata)
        for track in tracks:sys.stdout.buffer.write(track)
        sys.stdout.buffer.flush()
        raw=b'';samples=None;tracks=[];windows=None;outputs=None;data=None
    return 0


class Chevauchement:
    def __init__(self,model_dir=None,python=None,runtime=None,detector_path=None,separator_path=None):
        default=Path.home()/'Library/Application Support/SAWM/Appel local/overlap'
        self.root=Path(model_dir or os.getenv('LUMA_OVERLAP_DIR',str(default))).expanduser()
        self.python=Path(python or os.getenv('LUMA_OVERLAP_PYTHON',sys.executable)).expanduser()
        self.runtime=Path(runtime or os.getenv('LUMA_OVERLAP_RUNTIME',str(self.root/'runtime'))).expanduser()
        self.detector=Path(detector_path or self.root/'segmentation.onnx').expanduser()
        self.separator=Path(separator_path or self.root/'separation.onnx').expanduser()
        self.proc=None;self.lock=asyncio.Lock()

    def available(self):
        return self.python.is_file() and self.detector.is_file() and self.runtime.is_dir()

    async def close(self):
        proc,self.proc=self.proc,None
        if proc:
            if proc.returncode is None:
                try:proc.kill()
                except ProcessLookupError:pass
            await proc.communicate()

    async def analyser(self,pcm,separate=False):
        if not isinstance(pcm,bytes) or len(pcm)%2 or not MIN_BYTES<=len(pcm)<=MAX_BYTES:
            return result('uncertain',reason='audio_bounds')
        if not self.available():return result('unavailable',reason='models_unavailable')
        async with self.lock:
            try:
                async with asyncio.timeout(8):
                    if not self.proc or self.proc.returncode is not None:
                        self.proc=await asyncio.create_subprocess_exec(str(self.python),'-IB',str(Path(__file__).resolve()),
                            '--worker',str(self.runtime),str(self.detector),str(self.separator),
                            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.DEVNULL)
                    self.proc.stdin.write(REQUEST.pack(len(pcm),bool(separate))+pcm)
                    await self.proc.stdin.drain()
                    length,=FRAME.unpack(await self.proc.stdout.readexactly(FRAME.size))
                    if not 0<length<=MAX_META:raise ValueError('metadata frame')
                    outcome=json.loads(await self.proc.stdout.readexactly(length))
                    if not isinstance(outcome,dict) or outcome.get('status') not in ('clean','overlap','uncertain','unavailable'):
                        raise ValueError('analysis status')
                    duration=len(pcm)/32
                    for field in ('overlap_ms','speech_ms','compute_ms'):
                        value=outcome.get(field)
                        if type(value) not in (int,float) or not math.isfinite(value) or value<0:
                            raise ValueError('analysis numeric')
                        if field!='compute_ms' and value>duration:raise ValueError('analysis duration')
                    if outcome['overlap_ms']>outcome['speech_ms']:raise ValueError('speech duration')
                    if outcome['status']=='clean' and outcome['overlap_ms']>=200:raise ValueError('clean overlap')
                    if outcome['status']=='overlap' and outcome['overlap_ms']<200:raise ValueError('overlap duration')
                    lengths=outcome.pop('track_lengths',None)
                    if lengths not in ([],[len(pcm),len(pcm)]):raise ValueError('track lengths')
                    if lengths and (not separate or outcome['status']!='overlap'):raise ValueError('unexpected tracks')
                    if lengths:outcome['tracks']=[await self.proc.stdout.readexactly(n) for n in lengths]
                    return outcome
            except asyncio.CancelledError:
                await self.close();raise
            except (OSError,ValueError,TypeError,TimeoutError,EOFError,asyncio.IncompleteReadError,ConnectionError):
                await self.close()
                return result('unavailable',reason='analysis_failed')


if __name__=='__main__':
    if len(sys.argv)==5 and sys.argv[1]=='--worker':raise SystemExit(worker(*sys.argv[2:]))
    raise SystemExit(2)
