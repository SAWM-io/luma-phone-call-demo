"""Coalesced native checks improve future references, never past authority.

Synthetic audio and fake services only. No Cloud, model API or microphone.
"""
import asyncio
from contextlib import contextmanager
import math
import struct
import threading
import unittest
from unittest.mock import patch

import test_overlap_dialogue as fixture
from test_sticky_speaker_controller import known_case, state, OWNER, WEAK


@contextmanager
def validation_case(*, accepted=True, delayed=False, vectors=None):
    with known_case() as case:
        case.native_started=threading.Event();case.native_release=threading.Event()
        case.native_finished=threading.Event();case.validation_samples=[]
        if not delayed:case.native_release.set()
        mapping={1000:OWNER,2000:(0.,1.),2100:WEAK,2200:WEAK,2300:WEAK,2400:WEAK}
        mapping.update(vectors or {})
        async def embed(pcm):return mapping[abs(struct.unpack('<h',pcm[:2])[0])]
        async def identify(pcm):
            case.mem.compares.append(len(pcm));case.validation_samples.append(bytes(pcm))
            case.native_started.set()
            try:
                while not case.native_release.is_set():await asyncio.sleep(.005)
                return accepted
            finally:case.native_finished.set()
        case.mem.identify=identify
        for marker in (2100,2200,2300,2400):
            case.model.words[marker]='Here is another technical point about our current project.'
        case.baseline_native=len(case.mem.compares)
        case.baseline_journal=case.journal.run('SELECT COUNT(*) FROM turns WHERE profile=?',('owner',))[0][0]
        try:
            with patch.object(case.voices,'embed',side_effect=embed):yield case
        finally:case.native_release.set()


class FocusValidationController(unittest.TestCase):
    def invoke(self,case,route,index,*,marker=None,ms=1100):
        marker=marker or 2100+100*index
        tid='focus_short_'+str(index)
        if route=='dialogue':return case.turn(fixture.audio(marker,ms),tid=tid)
        return case.listen(tid,marker,ms)

    def settle(self,case):case.client.portal.call(asyncio.sleep,.03)

    def assert_no_retroactive_authority(self,case):
        call=state(case)
        self.assertFalse(call.verified_turn)
        self.assertEqual(call.owner_capture_proof,{})
        rows=[row for row in call.fil.context() if row['role']=='user' and row['turn_id'].startswith('focus_short_')]
        self.assertEqual(len(rows),3)
        self.assertTrue(all(not row['verified'] and row['speaker_id']!='owner' for row in rows))
        self.assertEqual(case.journal.run('SELECT COUNT(*) FROM turns WHERE profile=?',('owner',))[0][0],
                         case.baseline_journal)
        for generated in case.model.calls:
            self.assertEqual(generated['history'],[])
            self.assertEqual(generated['memories'],[])
            self.assertIsNone(generated['speaker']['verified_name'])

    def delayed_third_take(self,case,route):
        # A request running on a separate thread lets the test detect a wrongly
        # awaited native check while still releasing and joining it on failure.
        done=threading.Event();holder=[]
        def request():
            try:holder.append(self.invoke(case,route,2))
            except BaseException as exc:holder.append(exc)
            finally:done.set()
        thread=threading.Thread(target=request)
        thread.start()
        try:
            self.assertTrue(case.native_started.wait(1),'Three coherent useful takes should start a background native comparison.')
            self.assertTrue(done.wait(1),'The audio/model request must complete while native verification is still blocked.')
            self.assertFalse(case.native_release.is_set())
            self.assertFalse(case.native_finished.is_set())
        except BaseException:
            case.native_release.set();thread.join(2);raise
        thread.join(2)
        self.assertFalse(thread.is_alive())
        if isinstance(holder[0],BaseException):raise holder[0]
        return holder[0]

    def test_native_validation_is_nonblocking_and_only_a_subsequent_take_can_open_private_memory(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),validation_case(delayed=True) as case:
                self.invoke(case,route,0);self.invoke(case,route,1)
                self.assertEqual(case.validation_samples,[])
                result=self.delayed_third_take(case,route)
                self.assertNotEqual(result['identity'],'owner')
                if route=='listen':
                    result=case.respond()
                    self.assertNotEqual(result['speaker_scope'],'person/private')
                self.assert_no_retroactive_authority(case)
                expected=b''.join(fixture.audio(marker,1100) for marker in (2100,2200,2300))
                self.assertEqual(case.validation_samples,[expected])
                case.native_release.set();self.assertTrue(case.native_finished.wait(1));self.settle(case)
                self.assertEqual(state(case).owner_references,[OWNER,WEAK])
                self.assert_no_retroactive_authority(case)
                before=len(case.mem.compares)
                current=self.invoke(case,route,3,ms=1200)
                if route=='listen':
                    self.assertTrue(current['separated_transcripts'][0]['verified'])
                    current=case.respond()
                self.assertEqual(current['speaker_scope'],'person/private')
                self.assertEqual(current['identity'],'owner')
                self.assertEqual(len(case.mem.compares),before,'A newly current exact match should reuse the native-approved variant locally.')
                self.assertIn('PRIVATE_OWNER_HISTORY',str(case.model.calls[-1]['history']))
                self.assertEqual(case.mem.adds,[])

    def test_rejected_background_result_never_adds_a_reference_or_relabels_prior_words(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),validation_case(accepted=False) as case:
                for index in range(3):self.invoke(case,route,index)
                self.assertTrue(case.native_finished.wait(1));self.settle(case)
                self.assertEqual(len(case.validation_samples),1)
                self.assertEqual(state(case).owner_references,[OWNER])
                self.assert_no_retroactive_authority(case)

    def test_incoherent_weak_takes_cannot_be_concatenated_into_a_native_sample(self):
        incompatible=(.55,-math.sqrt(1-.55**2))
        for route in ('dialogue','listen'):
            with self.subTest(route=route),validation_case(vectors={2200:incompatible}) as case:
                for index in range(3):self.invoke(case,route,index)
                self.settle(case)
                self.assertEqual(case.validation_samples,[])
                self.assertEqual(state(case).owner_references,[OWNER])
                self.assert_no_retroactive_authority(case)

    def test_background_validation_obeys_twelve_second_cooldown_and_three_attempt_budget(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),validation_case(accepted=False) as case:
                now=[0.]
                case.client.portal.call(lambda:setattr(state(case).native_rechecks,'_clock',lambda:now[0]))
                serial=0
                for stamp,expected in ((0,1),(0,1),(12,2),(24,3),(36,3)):
                    now[0]=stamp
                    for _ in range(3):
                        self.invoke(case,route,serial,marker=2100,ms=1000+serial*20)
                        serial+=1
                    self.settle(case)
                    self.assertEqual(len(case.validation_samples),expected)
                    self.assertFalse(state(case).verified_turn)
                    self.assertEqual(state(case).owner_references,[OWNER])

    def test_fresh_clean_short_takes_after_raw_uncertainty_can_validate_future_reference_only(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),validation_case() as case:
                case.provider.mode='uncertain'
                if route=='dialogue':case.turn(fixture.audio(2100,600),tid='raw_gap')
                else:case.listen('raw_gap',2100,600)
                focus=state(case).focus.snapshot()
                self.assertEqual(focus['speaker_id'],'owner')
                self.assertFalse(focus['association_allowed'])
                self.assertEqual(case.validation_samples,[])
                case.provider.mode='clean'
                for index in range(3):self.invoke(case,route,index)
                self.assertTrue(case.native_finished.wait(1),
                                'New coherent clean speech after a raw gap must be eligible for background validation.')
                self.settle(case)
                self.assertEqual(len(case.validation_samples),1)
                self.assertEqual(state(case).owner_references,[OWNER,WEAK])
                self.assert_no_retroactive_authority(case)
                gaps=[row for row in state(case).fil.context() if row['turn_id']=='raw_gap' and row['role']=='user']
                if route=='dialogue':self.assertEqual(len(gaps),1)
                else:self.assertEqual(gaps,[],'Untranscribed uncertain capture must not invent heard speech.')
                for gap in gaps:
                    self.assertEqual(gap['speaker_id'],'unknown')
                    self.assertFalse(gap['verified'])
                    self.assertFalse(gap.get('candidate_speaker_id'))
                current=self.invoke(case,route,3,ms=1200)
                if route=='listen':
                    self.assertTrue(current['separated_transcripts'][0]['verified'])
                    current=case.respond()
                self.assertEqual(current['identity'],'owner')
                self.assertEqual(current['speaker_scope'],'person/private')

    def test_handoff_overlap_contradiction_or_uncertain_audio_discards_pending_candidate_audio(self):
        for route in ('dialogue','listen'):
            for kind in ('handoff','overlap','contradiction','uncertain'):
                with self.subTest(route=route,kind=kind),validation_case() as case:
                    self.invoke(case,route,0);self.invoke(case,route,1)
                    if kind=='handoff':case.model.words[2300]='I am handing you over to Alice.'
                    elif kind=='contradiction':case.model.words[2300]='My name is Alice, I am not Camille.'
                    else:case.provider.mode=kind
                    self.invoke(case,route,2)
                    self.settle(case)
                    self.assertEqual(case.validation_samples,[])
                    self.assertEqual(state(case).owner_references,[OWNER])
                    self.assertFalse(state(case).verified_turn)

    def test_late_accepted_background_result_after_barrier_profile_or_call_change_is_discarded(self):
        for route in ('dialogue','listen'):
            for kind in ('handoff','overlap','contradiction','different','profile','call'):
                with self.subTest(route=route,kind=kind),validation_case(delayed=True) as case:
                    self.invoke(case,route,0);self.invoke(case,route,1)
                    self.delayed_third_take(case,route)
                    if kind=='handoff':
                        case.model.words[2400]='I am handing you over to Alice.'
                        self.invoke(case,route,3,ms=900)
                    elif kind=='overlap':
                        case.provider.mode='overlap'
                        self.invoke(case,route,3,ms=900)
                    elif kind=='contradiction':
                        case.model.words[2400]='My name is Alice, I am not Camille.'
                        self.invoke(case,route,3,ms=900)
                    elif kind=='different':self.invoke(case,route,3,marker=2000,ms=2200)
                    elif kind=='profile':case.mem.profile='replacement-profile'
                    else:
                        case.post('hangup',call_id=case.cid,callback=False).raise_for_status()
                        case.new_call()
                    case.native_release.set();self.settle(case)
                    self.assertNotIn(WEAK,state(case).owner_references)
                    self.assertFalse(state(case).verified_turn)
                    self.assertEqual(state(case).owner_capture_proof,{})


if __name__=='__main__':unittest.main()
