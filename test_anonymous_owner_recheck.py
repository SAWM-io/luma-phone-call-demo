"""Anonymous bilingual voice recovery requires a fresh native receipt.

All PCM, speaker vectors and remote decisions are synthetic. These regressions
make no microphone, speech-provider or Basira calls.
"""
import asyncio
from contextlib import contextmanager
import inspect
import math
import struct
import unittest
from unittest.mock import patch

from interlocuteurs import Monde
import test_clean_owner_capture as capture_fixture
import test_overlap_dialogue as fixture


FRENCH = (1., 0.)
ENGLISH = (.6, .8)
SID = 'speaker_english_anonymous'


def call_state(case):
    endpoint = next(route.endpoint for route in case.client.app.routes if route.path == '/api/start')
    return inspect.getclosurevars(endpoint).nonlocals['call']


@contextmanager
def anonymous_case(*, name=None, declared=False, conflict=False, native_accept=True):
    case = capture_fixture.CleanOwnerCapture()
    case.setUp()
    vectors = {1000: FRENCH, 2000: (0., 1.), 2100: ENGLISH}
    native_samples = []

    async def embed(pcm):
        return vectors[abs(struct.unpack('<h', pcm[:2])[0])]

    async def identify(pcm):
        marker = abs(struct.unpack('<h', pcm[:2])[0])
        case.mem.compares.append(len(pcm))
        native_samples.append(bytes(pcm))
        return marker == 1000 or marker == 2100 and native_accept

    case.mem.identify = identify
    case.native_samples = native_samples
    try:
        with patch.object(case.voices, 'embed', side_effect=embed):
            case.known_owner()
            case.model.words[2100] = 'We can continue discussing the current project and its technical constraints.'

            def seed_anonymous_world():
                # This stable temporary world was collected before native
                # verification supplied the first French owner reference.
                call = call_state(case)
                world = Monde(SID, name=name, anchor=ENGLISH, anchors=[ENGLISH],
                              claimed_other=declared, conflict_owner=conflict)
                world.voiced = 180
                world.sample.extend(fixture.audio(2100, 3600))
                world.checked_bytes = len(world.sample)
                call.worlds.guests[SID] = world
                call.worlds.active = SID
                call.identity = 'guest'
                call.name = name
                call.profile = ''
                call.verified_turn = False
                call.recognition = 'temporary_speaker'
                call.epoch += 1
                return call.owner_profile

            case.original_profile = case.client.portal.call(seed_anonymous_world)
            case.model.calls.clear()
            case.native_before = len(case.mem.compares)
            yield case
    finally:
        case.doCleanups()


class AnonymousOwnerRecheck(unittest.TestCase):
    def invoke(self, case, route, tid='english_recheck'):
        if route == 'dialogue':
            return case.turn(fixture.audio(2100, 3600), tid=tid)
        return case.listen(tid, 2100, 3600)

    def assert_closed(self, case, route, result):
        self.assertNotEqual(result['identity'], 'owner')
        if route == 'listen':
            self.assertTrue(all(not row['verified'] for row in result['separated_transcripts']))
            case.respond()
        for generated in case.model.calls:
            self.assertTrue(generated['opts'].get('guest'))
            self.assertEqual(generated['memories'], [])
            self.assertIsNone(generated['speaker']['verified_name'])
            self.assertNotIn('PRIVATE_OWNER_HISTORY', str(generated))
            self.assertNotIn('PRIVATE_OWNER_RECALL', str(generated))

    def test_native_accepted_english_restores_same_owner_and_retains_native_variant(self):
        for route in ('dialogue', 'listen'):
            with self.subTest(route=route), anonymous_case() as case:
                result = self.invoke(case, route)
                case.client.portal.call(asyncio.sleep, .02)
                self.assertEqual(len(case.mem.compares), case.native_before + 1)
                self.assertEqual(case.native_samples[-1], fixture.audio(2100, 3600))
                self.assertEqual(case.mem.profile, case.original_profile)
                self.assertEqual(case.mem.adds, [])
                call = case.client.portal.call(lambda: call_state(case))
                self.assertEqual((call.identity, call.profile), ('owner', case.original_profile))
                self.assertTrue(call.verified_turn)
                self.assertEqual(call.voice_anchor, FRENCH)
                self.assertEqual(call.owner_references, [FRENCH, ENGLISH])
                if route == 'listen':
                    self.assertTrue(result['separated_transcripts'][0]['verified'])
                    self.assertEqual(result['separated_transcripts'][0]['speaker_id'], 'owner')
                    self.assertTrue(call.owner_capture_proof)
                    result = case.respond()
                self.assertEqual((result['identity'], result['speaker_scope']), ('owner', 'person/private'))
                self.assertFalse(case.model.calls[-1]['opts'].get('guest', False))
                self.assertIn('PRIVATE_OWNER_HISTORY', str(case.model.calls[-1]['history']))

    def test_rejected_native_comparison_keeps_anonymous_voice_shared_only(self):
        for route in ('dialogue', 'listen'):
            with self.subTest(route=route), anonymous_case(native_accept=False) as case:
                result = self.invoke(case, route)
                self.assertEqual(len(case.mem.compares), case.native_before + 1)
                self.assert_closed(case, route, result)
                self.assertEqual(case.client.portal.call(lambda: list(call_state(case).owner_references)), [FRENCH])

    def test_named_foreign_or_contradictory_world_never_opens_owner(self):
        for route in ('dialogue', 'listen'):
            for kind, kwargs in (('named_foreign', {'name': 'Alice'}),
                                 ('declared_other', {'declared': True}),
                                 ('identity_conflict', {'conflict': True})):
                with self.subTest(route=route, kind=kind), anonymous_case(**kwargs) as case:
                    result = self.invoke(case, route)
                    self.assertEqual(len(case.mem.compares), case.native_before)
                    self.assert_closed(case, route, result)

    def test_overlap_uncertain_or_handoff_never_native_rechecks_into_owner(self):
        for route in ('dialogue', 'listen'):
            for kind in ('overlap', 'uncertain', 'handoff', 'handoff_phone'):
                with self.subTest(route=route, kind=kind), anonymous_case() as case:
                    if kind == 'handoff':
                        case.model.words[2100] = 'I am handing you over to Alice.'
                    elif kind == 'handoff_phone':
                        case.model.words[2100] = 'I am passing the phone to Alice; she is taking over now.'
                    else:
                        case.provider.mode = kind
                        case.provider.track_markers = (2100, 2000)
                    result = self.invoke(case, route)
                    self.assertEqual(len(case.mem.compares), case.native_before)
                    self.assert_closed(case, route, result)

    def test_ambiguous_full_takes_cannot_bypass_cooldown_after_active_world_is_cleared(self):
        for route in ('dialogue', 'listen'):
            with self.subTest(route=route), anonymous_case(native_accept=False) as case:
                # This clean vector resembles both the owner and the anonymous
                # guest, but their margin is below .06: it has no assignment.
                async def ambiguous(pcm):
                    marker = abs(struct.unpack('<h', pcm[:2])[0])
                    return FRENCH if marker == 1000 else (.9, math.sqrt(1 - .9 ** 2))

                with patch.object(case.voices, 'embed', side_effect=ambiguous):
                    for index, ms in enumerate((3200, 3300, 3400)):
                        tid = 'ambiguous_fresh_' + str(index)
                        if route == 'dialogue':
                            result = case.turn(fixture.audio(2100, ms), tid=tid)
                        else:
                            result = case.listen(tid, 2100, ms)
                        self.assertNotEqual(result['identity'], 'owner')
                self.assertEqual(len(case.mem.compares), case.native_before + 1,
                                 'Abstaining and clearing the active speaker must not reset the native retry budget.')
                self.assertEqual(case.mem.adds, [])


if __name__ == '__main__':
    unittest.main()
