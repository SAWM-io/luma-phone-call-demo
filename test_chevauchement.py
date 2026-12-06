"""Overlap is model evidence, never a DSP guess or an identity permission."""
import asyncio
import json
import math
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock,patch

import numpy as np

from chevauchement import (Chevauchement,FRAME,REQUEST,MAX_BYTES,checked_asset,
                          probabilities,summarize_windows,_separate,rescale_tracks,result,
                          PADDED_EXPORT_SHA256)


def rows(label,length=16000):
    logits=[-20.]*7;logits[label]=20.
    return [logits]*((length-991)//270+1)


class Powerset(unittest.TestCase):
    def test_fractional_millisecond_audio_never_reports_beyond_its_end(self):
        count=16009
        outcome=summarize_windows([(0,count,rows(4,count))],count)
        self.assertEqual(outcome['status'],'overlap')
        self.assertLessEqual(outcome['overlap_ms'],count/16)
        self.assertLessEqual(outcome['speech_ms'],count/16)

    def test_only_pair_classes_represent_simultaneous_speakers(self):
        for label in range(7):
            with self.subTest(label=label):
                outcome=summarize_windows([(0,16000,rows(label))],16000)
                self.assertEqual(outcome['status'],'overlap' if label>=4 else 'clean')
                self.assertEqual(outcome['overlap_ms'],1000 if label>=4 else 0)
                self.assertEqual(outcome['speech_ms'],1000 if label else 0)

    def test_logits_and_log_probabilities_normalize_stably(self):
        values=probabilities([[10000.,9999.,-10000.,0.,0.,0.,0.]])[0]
        self.assertAlmostEqual(sum(values),1.)
        self.assertGreater(values[0],values[1])
        desired=[.1,.4,.05,.05,.2,.1,.1]
        self.assertTrue(np.allclose(probabilities([[math.log(x) for x in desired]])[0],desired))

    def test_ambiguous_pair_posterior_abstains_instead_of_claiming_clean(self):
        logits=[math.log(x) for x in (.1,.45,.025,.025,.2,.1,.1)]
        outcome=summarize_windows([(0,16000,[logits]*len(rows(0)))],16000)
        self.assertEqual(outcome['status'],'uncertain')
        self.assertEqual(outcome['overlap_ms'],0)
        self.assertEqual(outcome['speech_ms'],1000)

    def test_fusion_retains_original_timeline_without_double_counting(self):
        window=(0,160000,rows(4,160000))
        outcome=summarize_windows([window,window],160000)
        self.assertEqual(outcome['overlap_ms'],10000)
        self.assertEqual(outcome['speech_ms'],10000)
        mixed=summarize_windows([(0,160000,rows(1,160000)),
                                 (32000,160000,rows(4,160000))],192000)
        self.assertEqual(mixed['status'],'overlap')
        self.assertGreater(mixed['overlap_ms'],0)
        self.assertLess(mixed['overlap_ms'],10000)
        self.assertEqual(mixed['speech_ms'],12000)

    def test_invalid_or_uncovered_detector_output_is_rejected(self):
        cases=[[],[(0,16000,[])],[(0,16000,[[0.]*6]*len(rows(0)))],
               [(0,16000,[[float('nan')]*7]*len(rows(0)))],
               [(320,15680,rows(4,15680))],[(0,16000,rows(0)[:2])]]
        for windows in cases:
            with self.subTest(case=len(windows)):
                with self.assertRaises(ValueError):summarize_windows(windows,16000)

    def test_asset_hash_comes_from_a_trusted_constant_not_a_sidecar(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'model.onnx';path.write_bytes(b'known fixture')
            self.assertTrue(checked_asset(path,hashlib.sha256(b'known fixture').hexdigest()))
            self.assertFalse(checked_asset(path,'0'*64))
            self.assertFalse(checked_asset(path,None))


class SeparatorOutput(unittest.TestCase):
    def setUp(self):
        time=np.arange(16000,dtype=np.float64)/16000
        self.a=.1*np.sin(2*np.pi*220*time)
        self.b=.08*np.sin(2*np.pi*370*time)
        self.mixture=(self.a+self.b).astype(np.float32)

    def session(self,output):
        return SimpleNamespace(get_inputs=lambda:[SimpleNamespace(name='mix',shape=[1,1,'samples'],type='tensor(float)')],
                               run=lambda *a:[output])

    def test_two_tracks_keep_exact_sample_count_and_arbitrary_source_order(self):
        output=np.stack((self.b*-1e6,self.a*2e5))[None,:,:]
        tracks=_separate(self.session(output),self.mixture,np)
        self.assertEqual([len(x) for x in tracks],[32000,32000])
        restored=[np.frombuffer(track,dtype='<i2').astype(float)/32767 for track in tracks]
        self.assertTrue(np.allclose(restored[0],self.b,atol=1/32767))
        self.assertTrue(np.allclose(restored[1],self.a,atol=1/32767))

    def test_joint_restoration_is_gain_and_polarity_invariant(self):
        ordinary=rescale_tracks(self.mixture,np.stack((self.a,self.b)),np)
        arbitrary=rescale_tracks(self.mixture,np.stack((-1e6*self.a,2e5*self.b)),np)
        self.assertTrue(np.allclose(ordinary,arbitrary,atol=1e-8))
        self.assertTrue(np.allclose(arbitrary.sum(axis=0),self.mixture,atol=1e-8))

    def test_opposite_near_collinear_stems_cannot_pass_by_cancelling(self):
        # Such stems can fit the mixture while still containing both speakers.
        corrupt=np.stack((1e6*self.a,-1e6*self.a+self.b))
        with self.assertRaisesRegex(ValueError,'cancellation'):
            rescale_tracks(self.mixture,corrupt,np)

    def test_missing_second_source_and_poor_reconstruction_are_rejected(self):
        weak_mix=self.a+self.b*1e-4
        with self.assertRaisesRegex(ValueError,'weak'):
            rescale_tracks(weak_mix,np.stack((self.a,self.b)),np)
        third=.1*np.sin(2*np.pi*511*np.arange(16000)/16000)
        with self.assertRaisesRegex(ValueError,'reconstruction'):
            rescale_tracks(self.mixture+third,np.stack((self.a,self.b)),np)

    def test_documented_right_padding_only_for_the_pinned_two_dimensional_export(self):
        output=np.pad(np.stack((self.a,self.b)),((0,0),(0,7)))[None,:,:]
        known=self.session(output)
        known.get_inputs=lambda:[SimpleNamespace(name='mixture',shape=[1,'samples'],type='tensor(float)')]
        with patch('chevauchement.SEPARATOR_SHA256',PADDED_EXPORT_SHA256):
            tracks=_separate(known,self.mixture,np)
            self.assertEqual([len(x) for x in tracks],[32000,32000])
            with self.assertRaisesRegex(ValueError,'shape'):
                _separate(self.session(output),self.mixture,np)
        with patch('chevauchement.SEPARATOR_SHA256','0'*64):
            with self.assertRaisesRegex(ValueError,'shape'):_separate(known,self.mixture,np)

    def test_wrong_length_nan_or_unbounded_output_cannot_be_used(self):
        for output in (np.zeros((1,2,16001)),np.zeros((1,3,16000)),
                       np.full((1,2,16000),np.nan),np.full((1,2,16000),1e13),
                       np.zeros((1,2,16000))):
            with self.assertRaises(ValueError):_separate(self.session(output),self.mixture,np)

    def test_restored_full_scale_is_bounded_before_pcm_clipping(self):
        with self.assertRaisesRegex(ValueError,'amplitude'):
            rescale_tracks(self.mixture*20,np.stack((self.a,self.b)),np)


def wire(status='clean',tracks=(),**changes):
    payload=result(status,speech_ms=1000,overlap_ms=1000 if status=='overlap' else 0,compute_ms=2)
    payload.update(changes);payload['track_lengths']=[len(x) for x in tracks]
    metadata=json.dumps(payload).encode()
    return FRAME.pack(len(metadata))+metadata+b''.join(tracks)


class Input:
    def __init__(self):self.data=[]
    def write(self,data):self.data.append(data)
    async def drain(self):pass


class Process:
    def __init__(self,data=b'',reader=None):
        self.stdin=Input();self.stdout=reader or asyncio.StreamReader()
        if reader is None:self.stdout.feed_data(data);self.stdout.feed_eof()
        self.returncode=None;self.killed=False
    def kill(self):self.killed=True;self.returncode=-9
    async def communicate(self):return b'',b''


class Provider(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);(root/'runtime').mkdir();(root/'segmentation.onnx').write_bytes(b'fake-worker-only')
        self.provider=Chevauchement(root,python=sys.executable)
        self.addAsyncCleanup(self.provider.close)
        self.pcm=struct.pack('<h',1000)*16000

    async def test_short_long_odd_or_nonbytes_audio_is_not_truncated_or_sent(self):
        with patch('asyncio.create_subprocess_exec',new_callable=AsyncMock) as spawn:
            for pcm in (bytes(31998),bytes(MAX_BYTES+2),bytes(32001),'audio'):
                self.assertEqual((await self.provider.analyser(pcm))['status'],'uncertain')
            spawn.assert_not_called()

    async def test_missing_models_is_unavailable_without_starting_worker(self):
        self.provider.detector.unlink()
        with patch('asyncio.create_subprocess_exec',new_callable=AsyncMock) as spawn:
            self.assertEqual((await self.provider.analyser(self.pcm))['status'],'unavailable')
            spawn.assert_not_called()

    async def test_clean_result_uses_original_pcm_and_cpu_worker_protocol(self):
        process=Process(wire())
        with patch('asyncio.create_subprocess_exec',new_callable=AsyncMock,return_value=process) as spawn:
            outcome=await self.provider.analyser(self.pcm)
        self.assertEqual(outcome['status'],'clean');self.assertNotIn('tracks',outcome)
        self.assertEqual(process.stdin.data,[REQUEST.pack(len(self.pcm),0)+self.pcm])
        self.assertIn('--worker',spawn.call_args.args)

    async def test_two_separated_tracks_are_accepted_only_when_requested(self):
        tracks=[self.pcm,bytes(len(self.pcm))]
        process=Process(wire('overlap',tracks))
        with patch('asyncio.create_subprocess_exec',new_callable=AsyncMock,return_value=process):
            outcome=await self.provider.analyser(self.pcm,separate=True)
        self.assertEqual(outcome['tracks'],tracks)
        self.assertEqual(outcome['status'],'overlap')

    async def test_malformed_partial_or_inconsistent_worker_results_fail_closed(self):
        malformed=[FRAME.pack(5000),FRAME.pack(20)+b'{}',wire('other'),wire(speech_ms=-1),
                   wire(overlap_ms=300),wire('overlap',speech_ms=10),
                   wire('overlap',[bytes(32002),bytes(32002)]),wire('clean',[self.pcm,self.pcm])]
        for data in malformed:
            process=Process(data)
            with patch('asyncio.create_subprocess_exec',new_callable=AsyncMock,return_value=process):
                outcome=await self.provider.analyser(self.pcm)
            self.assertEqual(outcome['status'],'unavailable')
            self.assertNotIn('tracks',outcome);self.assertTrue(process.killed)

    async def test_timeout_kills_worker_and_next_request_restarts(self):
        reader=SimpleNamespace(readexactly=AsyncMock(side_effect=TimeoutError))
        failed=Process(reader=reader);replacement=Process(wire())
        with patch('asyncio.create_subprocess_exec',new_callable=AsyncMock,side_effect=[failed,replacement]) as spawn:
            self.assertEqual((await self.provider.analyser(self.pcm))['status'],'unavailable')
            self.assertTrue(failed.killed)
            self.assertEqual((await self.provider.analyser(self.pcm))['status'],'clean')
            self.assertEqual(spawn.await_count,2)

    async def test_cancellation_terminates_worker_and_propagates(self):
        reading=asyncio.Event()
        async def hold(_):
            reading.set();await asyncio.Event().wait()
        process=Process(reader=SimpleNamespace(readexactly=hold))
        with patch('asyncio.create_subprocess_exec',new_callable=AsyncMock,return_value=process):
            task=asyncio.create_task(self.provider.analyser(self.pcm))
            await asyncio.wait_for(reading.wait(),1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):await task
        self.assertTrue(process.killed);self.assertIsNone(self.provider.proc)


if __name__=='__main__':unittest.main()
