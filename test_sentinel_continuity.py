"""Short-fragment gaps preserve soft focus; fresh full proof remains mandatory.

Synthetic PCM and controlled embeddings only. No external API or microphone.
"""
import base64
import math
import unittest
from unittest.mock import patch

from interlocuteurs import Monde
import test_overlap_dialogue as fixture
import test_adaptive_audio_sentinel as sentinel
from test_adaptive_audio_sentinel import PartialASR


class SentinelContinuity(unittest.TestCase):
    setUp=sentinel.AdaptiveSentinel.setUp
    open_app=sentinel.AdaptiveSentinel.open_app
    post=sentinel.AdaptiveSentinel.post
    new_call=sentinel.AdaptiveSentinel.new_call
    turn=sentinel.AdaptiveSentinel.turn
    known_owner=sentinel.AdaptiveSentinel.known_owner
    state=sentinel.AdaptiveSentinel.state
    ready_owner=sentinel.AdaptiveSentinel.ready_owner
    websocket=sentinel.AdaptiveSentinel.websocket
    progress=sentinel.AdaptiveSentinel.progress

    def test_missing_one_second_embedding_rechecks_same_take_without_guest_learning(self):
        self.ready_owner();tid='weak_then_full';original=self.voices.embed;durations=[]
        async def embed(pcm):
            duration=len(pcm)//32;durations.append(duration)
            return None if duration<1400 else await original(pcm)
        before=(len(self.mem.compares),len(self.mem.writes),self.state().epoch)
        bank=self.state().voice_bank.view()
        raw=fixture.audio(1000,2000)
        with patch.object(self.voices,'embed',side_effect=embed),patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid})
                ws.send_bytes(raw[:32000]);self.progress(ws)
                plan=self.state().monitor.snapshot()
                self.assertTrue(plan['continuity_hold']);self.assertTrue(plan['compare_all'])
                self.assertFalse(plan['private_authorized'])
                self.assertEqual(self.state().voice_bank.view(),bank)
                self.assertNotIn(tid,self.state().safe_owner_preview)
                ws.send_bytes(raw[32000:]);self.progress(ws)
                self.assertEqual(durations,[1000,1000,2000])
                self.assertFalse(self.state().monitor.snapshot()['continuity_hold'])
                self.assertEqual(self.state().monitor.snapshot()['mode'],'single')
                self.assertIn(tid,self.state().safe_owner_preview)
                self.assertEqual(self.state().worlds.guests,{})
                self.assertEqual(self.state().voice_bank.view(),bank)
                self.assertEqual(self.model.calls,[])
                self.assertEqual((len(self.mem.compares),len(self.mem.writes),self.state().epoch),before)
                ws.send_json({'type':'end'})
        result=self.post('listen',call_id=self.cid,turn_id=tid,audio=base64.b64encode(raw).decode())
        result.raise_for_status()
        self.assertTrue(result.json()['separated_transcripts'][0]['verified'])
        self.assertEqual(self.state().owner_capture_proof['turn_id'],tid)

    def test_definite_new_tail_cannot_be_overridden_by_an_owner_prefix(self):
        self.ready_owner();tid='new_tail';original=self.voices.embed;durations=[]
        def known_challenger():
            vector=(0.,1.,0.)+(0.,)*253
            self.state().worlds.guests['speaker_other']=Monde('speaker_other',anchor=vector,anchors=[vector])
        self.client.portal.call(known_challenger)
        async def embed(pcm):
            durations.append(len(pcm)//32);return await original(pcm)
        with patch.object(self.voices,'embed',side_effect=embed),patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid})
                ws.send_bytes(fixture.audio(1000,1000));self.progress(ws)
                ws.send_bytes(fixture.audio(2000,1000));self.progress(ws)
                self.assertEqual(durations,[1000,1000],'A clear different tail must not retry the owner-dominated prefix.')
                self.assertTrue(self.state().live_sessions[tid]['had_voice_change'])
                self.assertFalse(self.state().monitor.snapshot()['continuity_hold'])
                self.assertNotIn(tid,self.state().safe_owner_preview)
                ws.send_json({'type':'end'})

    def test_competing_guest_ambiguity_cannot_use_soft_focus_or_prefix_retry(self):
        self.ready_owner();tid='ambiguous_tail';original=self.voices.embed;durations=[]
        async def embed(pcm):
            durations.append(len(pcm)//32)
            if len(durations)==1:return await original(pcm)
            return (.68,.70,math.sqrt(1-.68**2-.70**2))+(0.,)*253
        def competitor():
            vector=(0.,1.,0.)+(0.,)*253
            self.state().worlds.guests['speaker_other']=Monde('speaker_other',anchor=vector,anchors=[vector])
        with patch.object(self.voices,'embed',side_effect=embed),patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid})
                ws.send_bytes(fixture.audio(1000,1000));self.progress(ws)
                self.client.portal.call(competitor)
                ws.send_bytes(fixture.audio(1000,1000));self.progress(ws)
                self.assertEqual(durations,[1000,1000])
                self.assertFalse(self.state().monitor.snapshot()['continuity_hold'])
                self.assertEqual(self.state().monitor.snapshot()['mode'],'switching')
                self.assertNotIn(tid,self.state().safe_owner_preview)
                ws.send_json({'type':'end'})

    def test_longer_current_take_revealing_another_voice_closes_soft_focus(self):
        self.ready_owner();tid='fuller_other_voice';original=self.voices.embed;durations=[]
        async def embed(pcm):
            durations.append(len(pcm)//32)
            if len(durations)==1:return await original(pcm)
            if len(pcm)<64000:return None
            return (0.,1.,0.)+(0.,)*253
        with patch.object(self.voices,'embed',side_effect=embed),patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid})
                ws.send_bytes(fixture.audio(1000,1000));self.progress(ws)
                ws.send_bytes(fixture.audio(2000,1000));self.progress(ws)
                self.assertEqual(durations[:3],[1000,1000,2000])
                self.assertTrue(self.state().live_sessions[tid]['had_voice_change'])
                self.assertFalse(self.state().monitor.snapshot()['continuity_hold'])
                self.assertNotIn(tid,self.state().safe_owner_preview)
                ws.send_json({'type':'end'})

    def test_rounded_margin_cannot_hide_a_genuine_competing_voice(self):
        self.ready_owner();tid='rounding_ambiguity';durations=[]
        owner=(.71,math.sqrt(1-.71**2),0.)+(0.,)*253
        other=(.65002,0.,math.sqrt(1-.65002**2))+(0.,)*253
        def references():
            self.state().voice_anchor=owner;self.state().owner_references=[owner]
            self.state().worlds.guests['speaker_other']=Monde('speaker_other',anchor=other,anchors=[other])
        self.client.portal.call(references)
        async def embed(pcm):
            durations.append(len(pcm)//32)
            return owner if len(durations)==1 else (1.,0.,0.)+(0.,)*253
        with patch.object(self.voices,'embed',side_effect=embed),patch('serveur.TranscriptionFlux',PartialASR):
            with self.websocket() as ws:
                ws.send_json({'call_id':self.cid,'turn_id':tid})
                ws.send_bytes(fixture.audio(1000,1000));self.progress(ws)
                ws.send_bytes(fixture.audio(1000,1000));self.progress(ws)
                self.assertEqual(self.state().voice_tracking['margin'],.06,'Display rounding masks a raw .05998 ambiguity.')
                self.assertEqual(durations,[1000,1000])
                self.assertFalse(self.state().monitor.snapshot()['continuity_hold'])
                self.assertEqual(self.state().monitor.snapshot()['mode'],'switching')
                self.assertNotIn(tid,self.state().safe_owner_preview)
                ws.send_json({'type':'end'})
