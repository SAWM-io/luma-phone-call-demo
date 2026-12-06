"""Owner variants are learnt only through complete, clean controller decisions."""
from contextlib import contextmanager
import inspect
import math
import struct
import unittest
from unittest.mock import patch

import test_clean_owner_capture as capture_fixture
import test_overlap_dialogue as fixture


NATIVE=(1.,0.,0.)
VARIANT=(.8,.6,0.)
LATER=(.6,.8,0.)


@contextmanager
def owner_case(extra=None):
    case=capture_fixture.CleanOwnerCapture();case.setUp()
    vectors={1000:NATIVE,2000:(0.,1.,0.),2100:VARIANT,2200:LATER}
    vectors.update(extra or {})
    async def embed(pcm):return vectors[abs(struct.unpack('<h',pcm[:2])[0])]
    try:
        with patch.object(case.voices,'embed',side_effect=embed):
            case.model.words.update({2100:'Je poursuis les détails techniques de notre dossier.',
                                     2200:'On continue sur ce même dossier avec une autre phrase.'})
            case.known_owner();yield case
    finally:case.doCleanups()


def state(case):
    route=next(route for route in case.client.app.routes if route.path=='/api/start')
    return inspect.getclosurevars(route.endpoint).nonlocals['call']


def refs(case):return case.client.portal.call(lambda:list(state(case).owner_references))


class OwnerLearningController(unittest.TestCase):
    def test_complete_clean_dialogue_learns_variant_then_reuses_without_transitive_learning(self):
        with owner_case() as case:
            native_calls=len(case.mem.compares)
            first=case.turn(fixture.audio(2100,2200))
            self.assertEqual(first['identity'],'owner');self.assertEqual(refs(case),[NATIVE,VARIANT])
            second=case.turn(fixture.audio(2200,2200))
            self.assertEqual((second['identity'],second['speaker_scope']),('owner','person/private'))
            self.assertEqual(refs(case),[NATIVE,VARIANT])
            self.assertEqual(len(case.mem.compares),native_calls);self.assertEqual(case.mem.adds,[])
            self.assertEqual(case.client.portal.call(lambda:state(case).voice_anchor),NATIVE)

    def test_complete_clean_capture_learns_and_later_capture_keeps_private_owner_scope(self):
        with owner_case() as case:
            native_calls=len(case.mem.compares)
            first=case.listen('clean_variant',2100,2200)
            self.assertTrue(first['separated_transcripts'][0]['verified'])
            self.assertEqual(refs(case),[NATIVE,VARIANT])
            later=case.listen('later_variant',2200,2200)
            self.assertTrue(later['separated_transcripts'][0]['verified'])
            self.assertEqual(refs(case),[NATIVE,VARIANT])
            answer=case.respond()
            self.assertEqual((answer['identity'],answer['speaker_scope']),('owner','person/private'))
            self.assertEqual(len(case.mem.compares),native_calls);self.assertEqual(case.mem.adds,[])

    def test_short_verified_owner_turns_do_not_learn(self):
        for route in ('dialogue','listen'):
            with self.subTest(route=route),owner_case() as case:
                if route=='dialogue':result=case.turn(fixture.audio(2100,1400))
                else:result=case.listen('short_variant',2100,1400)
                self.assertEqual(result['identity'],'owner')
                self.assertEqual(refs(case),[NATIVE])

    def test_declared_guest_even_with_owner_like_vector_does_not_learn_owner_reference(self):
        with owner_case() as case:
            case.model.words[2100]='Je m’appelle Alice, je prends le relais.'
            guest=case.turn(fixture.audio(2100,2200))
            self.assertEqual(guest['identity'],'guest');self.assertEqual(refs(case),[NATIVE])
            self.assertNotEqual(case.client.portal.call(lambda:state(case).identity),'owner')

    def test_overlap_and_handoff_never_enrich_owner_references(self):
        for route in ('dialogue','listen'):
            for kind in ('overlap','handoff'):
                with self.subTest(route=route,kind=kind),owner_case() as case:
                    native_calls=len(case.mem.compares)
                    if kind=='overlap':
                        case.provider.mode='overlap';case.provider.track_markers=(2100,2000)
                    else:
                        case.model.words[2100]='Je passe le téléphone à Alice, elle prend le relais.'
                    if route=='dialogue':case.turn(fixture.audio(2100,2200))
                    else:case.listen('blocked_learning',2100,2200)
                    self.assertEqual(refs(case),[NATIVE])
                    self.assertEqual(len(case.mem.compares),native_calls)

    def test_known_genuine_guest_competing_near_variant_keeps_private_memory_closed(self):
        competing=(.72,math.sqrt(1-.72**2),0.)
        with owner_case({2100:competing}) as case:
            case.model.words[2000]='Je m’appelle Alice et je prends le relais.'
            guest=case.turn(fixture.audio(2000,1400));self.assertEqual(guest['identity'],'guest')
            worlds=case.client.portal.call(lambda:list(state(case).worlds.guests.values()))
            self.assertTrue(any(world.anchor is not None and not world.conflict_owner and not world.owner_reference for world in worlds))
            before=len(case.mem.compares);reads=len(case.mem.reads)
            result=case.turn(fixture.audio(2100,2200))
            self.assertNotEqual(result['identity'],'owner')
            self.assertTrue(case.model.calls[-1]['opts']['guest'])
            self.assertEqual(case.model.calls[-1]['memories'],[])
            self.assertNotIn('PRIVATE_OWNER_HISTORY',str(case.model.calls[-1]))
            self.assertNotIn('PRIVATE_OWNER_RECALL',str(case.model.calls[-1]))
            self.assertEqual(refs(case),[NATIVE])
            self.assertEqual((len(case.mem.compares),len(case.mem.reads)),(before,reads))


if __name__=='__main__':unittest.main()
