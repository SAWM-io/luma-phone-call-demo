"""Guest voice references abstain on ambiguity and belong only to one call."""
import math
import unittest

from interlocuteurs import MondesAppel


def at(degrees):
    radians=math.radians(degrees)
    return (math.cos(radians),math.sin(radians))


class GuestReferences(unittest.TestCase):
    def test_conflicted_alias_is_reused_after_neutral_abstention(self):
        worlds=MondesAppel();owner=at(0)
        alias=worlds.guest(owner,'Alice',conflict=True,owner_refs=[owner])
        worlds.active=None
        again=worlds.guest(owner,conflict=True,owner_refs=[owner])
        self.assertIs(again,alias)
        self.assertTrue(again.conflict_owner)
        self.assertEqual(len(worlds.guests),1)

    def test_reference_variation_keeps_first_canonical_and_cannot_drift(self):
        worlds=MondesAppel();guest=worlds.guest(at(0),'Alice')
        for angle in (10,20,30,40):
            self.assertTrue(worlds.bind_reference(guest.key,at(angle)))
        self.assertEqual(guest.anchor,at(0))
        self.assertEqual(guest.anchors[0],at(0))
        self.assertEqual(len(guest.anchors),4)
        before=list(guest.anchors)
        # Near the newest variant, but far from the original declared voice.
        self.assertFalse(worlds.bind_reference(guest.key,at(60)))
        self.assertEqual(guest.anchors,before)

    def test_uncertain_or_missing_voice_neither_forks_nor_returns_old_guest(self):
        worlds=MondesAppel();guest=worlds.guest(at(0),'Alice')
        guest.history=[{'role':'user','content':'Une préférence propre à Alice.'}]
        guest.sample.extend(b'previous-voice')
        for observation in (at(55),None):
            self.assertIsNone(worlds.guest(observation))
        self.assertEqual(list(worlds.guests),[guest.key])
        self.assertEqual(len(guest.history),1)
        self.assertEqual(bytes(guest.sample),b'previous-voice')
        self.assertEqual(guest.anchors,[at(0)])

    def test_real_different_guest_is_separate_and_confident_return_is_matched(self):
        worlds=MondesAppel();alice=worlds.guest(at(0),'Alice')
        alice.history=[{'role':'user','content':'Bleu.'}]
        bruno=worlds.guest(at(90),'Bruno')
        self.assertNotEqual(alice.key,bruno.key)
        self.assertEqual(bruno.history,[])
        self.assertIs(worlds.guest(at(5)),alice)
        self.assertEqual(alice.name,'Alice')

    def test_equal_known_guest_candidates_abstain_without_forking(self):
        worlds=MondesAppel();worlds.guest(at(0),'Alice');worlds.guest(at(90),'Bruno')
        self.assertIsNone(worlds.guest(at(45)))
        self.assertEqual(len(worlds.guests),2)

    def test_explicit_name_without_audio_can_receive_only_its_late_reference(self):
        worlds=MondesAppel();guest=worlds.guest(None,'ChatGPT')
        self.assertEqual(guest.name,'ChatGPT');self.assertIsNone(guest.anchor)
        self.assertTrue(worlds.bind_reference(guest.key,at(90)))
        self.assertIs(worlds.guest(at(85)),guest)
        before=list(guest.anchors)
        self.assertFalse(worlds.bind_reference(guest.key,at(0)))
        self.assertEqual(guest.anchors,before)
        self.assertFalse(worlds.bind_reference('no-longer-present',at(90)))

    def test_owner_competitor_prevents_guest_attribution_and_reference_pollution(self):
        worlds=MondesAppel();guest=worlds.guest(at(40),'Alice')
        owner=[at(41)]
        self.assertIsNone(worlds.guest(at(0),owner_refs=owner))
        self.assertFalse(worlds.bind_reference(guest.key,at(0),owner_refs=owner))
        self.assertEqual(guest.anchors,[at(40)])
        self.assertEqual(len(worlds.guests),1)

    def test_closer_guest_beats_a_similar_owner_with_the_same_margin(self):
        worlds=MondesAppel();guest=worlds.guest(at(65),'ChatGPT')
        self.assertIs(worlds.guest(at(44),owner_refs=[at(0)]),guest)
        self.assertFalse(guest.conflict_owner)

    def test_owner_voice_cannot_seed_an_unnamed_guest(self):
        worlds=MondesAppel()
        self.assertIsNone(worlds.guest(at(0),owner_refs=[at(0)]))
        self.assertEqual(worlds.guests,{})

    def test_late_declared_owner_voice_marks_conflict_and_stays_temporary(self):
        worlds=MondesAppel();guest=worlds.guest(None,'Alice')
        self.assertTrue(worlds.bind_reference(guest.key,at(0),owner_refs=[at(0)]))
        self.assertTrue(guest.conflict_owner)
        self.assertIs(worlds.guest(at(0),owner_refs=[at(0)]),guest)
        view=worlds.view()[0]
        self.assertFalse(view['persistent']);self.assertEqual(view['scope'],'call/speaker')

    def test_late_reference_cannot_duplicate_an_existing_other_guest(self):
        worlds=MondesAppel();first=worlds.guest(at(90),'Alice')
        later=worlds.guest(None,'Bruno')
        self.assertFalse(worlds.bind_reference(later.key,at(90)))
        self.assertIsNone(later.anchor)
        self.assertEqual(first.name,'Alice')

    def test_call_clear_revokes_guest_references_and_history(self):
        worlds=MondesAppel();guest=worlds.guest(at(90),'ChatGPT')
        guest.history.append({'role':'user','content':'Sujet de cet appel.'})
        guest.sample.extend(b'ephemeral')
        worlds.clear()
        self.assertFalse(worlds.bind_reference(guest.key,at(90)))
        self.assertEqual(worlds.view(),[]);self.assertEqual(guest.anchors,[])
        self.assertEqual(guest.history,[]);self.assertEqual(guest.sample,bytearray())
        self.assertIsNone(guest.anchor)

    def test_invalid_vectors_are_not_learned(self):
        worlds=MondesAppel();guest=worlds.guest(None,'Alice')
        for vector in ((float('nan'),0.),(1.,1.),(),None):
            self.assertFalse(worlds.bind_reference(guest.key,vector))
        self.assertIsNone(guest.anchor);self.assertEqual(guest.anchors,[])


if __name__=='__main__':unittest.main()
