"""Sticky conversational names do not authorize a new take's private memory.

Synthetic audio and fake providers only; no microphone, Cloud or model API.
"""
import asyncio
import base64
from contextlib import contextmanager
import inspect
import math
import struct
import time
import unittest
from unittest.mock import patch

from interlocuteurs import Monde
import test_clean_owner_capture as capture_fixture
import test_overlap_dialogue as fixture
from test_live_speakers import LiveTranscription


OWNER=(1.,0.)
WEAK=(.55,math.sqrt(1-.55**2))
OTHER=(0.,1.)
ANTI=(.2,math.sqrt(1-.2**2))


def state(case):
    endpoint=next(route.endpoint for route in case.client.app.routes if route.path=='/api/start')
    return inspect.getclosurevars(endpoint).nonlocals['call']


@contextmanager
def known_case():
    case=capture_fixture.CleanOwnerCapture();case.setUp()
    async def embed(pcm):
        return {1000:OWNER,2000:OTHER,2100:WEAK}[abs(struct.unpack('<h',pcm[:2])[0])]
    try:
        with patch.object(case.voices,'embed',side_effect=embed):
            case.known_owner()
            case.model.words[2100]='Can we continue with the same project and its schedule?'
            case.model.calls.clear()
            yield case
    finally:case.doCleanups()


class FutureServerClock:
    """Advance only server policy time, leaving asyncio's actual clock intact."""
    def monotonic(self):return time.monotonic()+300
    def __getattr__(self,name):return getattr(time,name)


class StickySpeakerController(unittest.TestCase):
    def invoke(self,case,route,tid,*,marker=2100,ms=1200):
        if route=='dialogue':return case.turn(fixture.audio(marker,ms),tid=tid)
        return case.listen(tid,marker,ms)

    def focus(self,case,result=None):
        row=result if result is not None else case.client.get('/api/supervision').json()
        return row['conversation_speaker']

    def assert_owner_focus(self,case,focus):
        self.assertEqual(focus['speaker_id'],'owner')
        self.assertEqual(focus['label'],state(case).contact)
        self.assertIs(focus['private_authorized'],False)
        self.assertIs(focus['identity_authorization'],False)

    def assert_pending_shared(self,case,route,result,*,allow_no_model=False):
        self.assert_owner_focus(case,self.focus(case,result))
        self.assertIs(self.focus(case,result)['confirmation_pending'],True)
        self.assertFalse(state(case).verified_turn)
        if route=='listen':
            self.assertTrue(all(not row['verified'] for row in result['separated_transcripts']))
            result=case.respond()
            self.assert_owner_focus(case,self.focus(case,result))
        self.assertNotEqual(result.get('speaker_scope'),'person/private')
        if not case.model.calls and allow_no_model:
            self.assert_owner_focus(case,self.focus(case))
            return
        generated=case.model.calls[-1]
        self.assertTrue(generated['opts']['guest'])
        self.assertEqual(generated['history'],[])
        self.assertEqual(generated['memories'],[])
        self.assertIsNone(generated['speaker']['verified_name'])
        self.assert_owner_focus(case,generated['speaker']['conversation_speaker'])
        self.assertNotIn('PRIVATE_OWNER_HISTORY',str(generated))
        self.assertNotIn('PRIVATE_OWNER_RECALL',str(generated))
        self.assert_owner_focus(case,self.focus(case))

    def test_weak_clean_english_keeps_known_conversational_owner_without_private_authority(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),known_case() as case:
                before=len(case.mem.compares)
                result=self.invoke(case,route,'weak_english')
                self.assert_pending_shared(case,route,result)
                self.assertEqual(len(case.mem.compares),before)

    def test_missing_half_second_embedding_keeps_name_and_private_scope_closed(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),known_case() as case:
                before=len(case.mem.compares)
                result=self.invoke(case,route,'short_clean',ms=500)
                self.assert_pending_shared(case,route,result)
                self.assertEqual(len(case.mem.compares),before)

    def test_conversation_focus_does_not_expire_after_two_minutes_of_silence(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),known_case() as case:
                with patch('serveur.time',FutureServerClock()):
                    result=self.invoke(case,route,'after_silence')
                    self.assert_pending_shared(case,route,result)

    def test_uncertain_raw_retains_name_but_associates_no_new_words(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),known_case() as case:
                case.provider.mode='uncertain'
                result=self.invoke(case,route,'uncertain_raw')
                self.assert_pending_shared(case,route,result,allow_no_model=True)
                self.assertIs(self.focus(case,result)['association_allowed'],False)

    def test_strong_other_known_guest_cannot_keep_owner_focus(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),known_case() as case:
                def other():
                    call=state(case)
                    call.worlds.guests['speaker_other']=Monde('speaker_other',name='Alice',anchor=OTHER,anchors=[OTHER])
                case.client.portal.call(other)
                result=self.invoke(case,route,'known_other',marker=2000,ms=2200)
                self.assertNotEqual(self.focus(case,result)['speaker_id'],'owner')
                self.assertFalse(state(case).verified_turn)
                if route=='listen':case.respond()
                self.assertEqual(case.model.calls[-1]['memories'],[])
                self.assertNotIn('PRIVATE_OWNER_HISTORY',str(case.model.calls[-1]))

    def test_handoff_or_raw_overlap_clears_previous_owner_focus(self):
        for route in ('dialogue','listen'):
            for kind in ('handoff','overlap'):
                with self.subTest(route=route,kind=kind),known_case() as case:
                    if kind=='handoff':case.model.words[1000]='I am handing you over to Alice.'
                    else:case.provider.mode='overlap'
                    result=self.invoke(case,route,'barrier',marker=1000,ms=2200)
                    self.assertNotEqual(self.focus(case,result)['speaker_id'],'owner')
                    if kind=='overlap' or route=='listen':
                        self.assertFalse(state(case).verified_turn)
                        self.assertEqual(state(case).owner_capture_proof,{})

    def test_complete_clean_long_foreign_take_cannot_preserve_owner_focus(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),known_case() as case:
                result=self.invoke(case,route,'long_new_voice',marker=2000,ms=2400)
                self.assertNotEqual(self.focus(case,result)['speaker_id'],'owner')
                self.assertFalse(state(case).verified_turn)
                self.assertEqual(state(case).owner_capture_proof,{})
                if route=='listen':case.respond()
                self.assertEqual(case.model.calls[-1]['memories'],[])
                self.assertNotIn('PRIVATE_OWNER_HISTORY',str(case.model.calls[-1]))

    def progress(self,ws):
        while True:
            item=ws.receive_json()
            if item.get('type')=='speaker_progress':return item

    def test_one_short_anti_owner_preview_does_not_irreversibly_discard_full_weak_take(self):
        with known_case() as case:
            tid='short_anti_full_weak';raw=fixture.audio(2100,2400)
            async def embed(pcm):return ANTI if len(pcm)<64000 else WEAK
            with patch.object(case.voices,'embed',side_effect=embed),patch('serveur.TranscriptionFlux',LiveTranscription):
                with case.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
                        headers={'Origin':'http://127.0.0.1:8791'}) as ws:
                    ws.send_json({'call_id':case.cid,'turn_id':tid})
                    ws.send_bytes(raw[:32000]);self.progress(ws)
                    self.assertFalse(state(case).live_sessions[tid].get('had_voice_change',False))
                    ws.send_bytes(raw[32000:]);self.progress(ws)
                    ws.send_json({'type':'end'})
                result=case.listen(tid,2100,2400)
            self.assert_pending_shared(case,'listen',result)
            self.assertFalse(state(case).live_sessions[tid].get('had_voice_change',False))

    def test_full_clean_owner_is_reevaluated_after_one_short_anti_owner_preview(self):
        with known_case() as case:
            tid='short_anti_full_owner';raw=fixture.audio(1000,2400)
            async def embed(pcm):return ANTI if len(pcm)<64000 else OWNER
            with patch.object(case.voices,'embed',side_effect=embed),patch('serveur.TranscriptionFlux',LiveTranscription):
                with case.client.websocket_connect('ws://127.0.0.1:8791/api/audio',
                        headers={'Origin':'http://127.0.0.1:8791'}) as ws:
                    ws.send_json({'call_id':case.cid,'turn_id':tid})
                    ws.send_bytes(raw[:32000]);self.progress(ws)
                    self.assertFalse(state(case).live_sessions[tid].get('had_voice_change',False))
                    ws.send_bytes(raw[32000:]);self.progress(ws)
                    ws.send_json({'type':'end'})
                result=case.listen(tid,1000,2400)
            self.assertTrue(result['separated_transcripts'][0]['verified'])
            self.assertTrue(state(case).verified_turn)
            self.assert_owner_focus(case,self.focus(case,result))
            answer=case.respond()
            self.assertEqual(answer['speaker_scope'],'person/private')


if __name__=='__main__':unittest.main()
