"""Lower call-local guest continuity never lowers owner proof or reference learning."""
import math
import unittest

from accumulation_voix import VoiceAccumulator
from continuite_vocale import MATCH
from interlocuteurs import MondesAppel,Monde
from suivi_voix import comparer,GUEST_MATCH,MARGIN
from test_accumulation_voix import item,unit


def at_score(score):return (score,math.sqrt(1-score*score),0.)


class GuestThresholds(unittest.TestCase):
    def test_guest_continuity_uses_point66_while_owner_floor_remains_point70(self):
        probe=(1.,0.,0.)
        guest=Monde('speaker_guest',anchor=at_score(.67))
        result=comparer(probe,[],[guest])
        self.assertEqual(result['candidate'],guest.key)
        self.assertEqual(result['match_threshold'],.66)
        self.assertEqual(result['owner_match_threshold'],.70)
        self.assertEqual(result['guest_match_threshold'],.66)
        self.assertEqual(MATCH,.70);self.assertEqual(GUEST_MATCH,.66)
        self.assertIsNone(comparer(probe,[at_score(.69)])['candidate'])
        self.assertEqual(comparer(probe,[at_score(.71)])['candidate'],'owner')

    def test_guest_cutoff_and_competing_person_margin_are_not_weakened(self):
        probe=(1.,0.,0.)
        self.assertEqual(comparer(probe,[],[Monde('speaker_a',anchor=at_score(.66))])['candidate'],'speaker_a')
        self.assertIsNone(comparer(probe,[],[Monde('speaker_a',anchor=at_score(.659))])['candidate'])
        ambiguous=comparer(probe,[at_score(.64)],[Monde('speaker_a',anchor=at_score(.68))])
        self.assertIsNone(ambiguous['candidate']);self.assertEqual(ambiguous['margin_threshold'],MARGIN)

    def test_world_returns_weak_existing_guest_without_teaching_its_reference(self):
        worlds=MondesAppel();guest=worlds.guest((1.,0.,0.),'Alice')
        before=tuple(guest.anchors)
        returned=worlds.guest(at_score(.67),owner_refs=[(0.,0.,1.)])
        self.assertIs(returned,guest)
        self.assertEqual(tuple(guest.anchors),before);self.assertEqual(guest.anchor,(1.,0.,0.))
        self.assertFalse(worlds.bind_reference(guest.key,at_score(.67)))
        self.assertIsNone(worlds.guest(at_score(.65)))
        self.assertEqual(len(worlds.guests),1)

    def test_two_coherent_independent_seconds_can_be_ready_but_one_second_cannot(self):
        bank=VoiceAccumulator()
        first=bank.observe_single(item(unit(0),1,ms=1000),'first',0,1000)[0]
        self.assertFalse(first['ready']);self.assertEqual(first['observations'],1)
        second=bank.observe_single(item(unit(0),2,ms=1000),'second',1000,2000)[0]
        self.assertEqual(second['speaker_id'],first['speaker_id'])
        self.assertTrue(second['ready']);self.assertEqual(second['unique_ms'],2000)
        self.assertEqual(second['observations'],2)

    def test_lower_guest_score_cannot_supply_a_new_observation_or_ready_template(self):
        bank=VoiceAccumulator();first=bank.observe_single(item((1.,0.,0.),1,ms=1500),'first',0,1500)[0]
        sid=first['speaker_id'];refs=bank.references(sid)
        weak=bank.observe_single(item(at_score(.67),2,ms=1500),'weak',1500,3000)[0]
        self.assertEqual(weak['speaker_id'],sid);self.assertEqual(weak['reason'],'reference_match_only')
        self.assertFalse(weak['ready']);self.assertEqual(weak['unique_ms'],1500)
        self.assertEqual(weak['observations'],1);self.assertEqual(bank.references(sid),refs)
        self.assertEqual(bank.ready_audio(sid),b'')

    def test_near_owner_cannot_turn_into_a_guest_clone_or_train_an_owner(self):
        bank=VoiceAccumulator();bank.set_candidates([{'speaker_id':'owner','references':[(1.,0.,0.)]}])
        near=bank.observe_single(item(at_score(.69),1),'near_owner',0,1500)[0]
        self.assertEqual(near['status'],'ambiguous');self.assertEqual(bank.view(),[])
        owner=bank.observe_single(item(at_score(.71),2),'owner_candidate',1500,3000)[0]
        self.assertEqual(owner['candidate_id'],'owner');self.assertIsNone(owner['speaker_id'])
        self.assertFalse(owner['ready']);self.assertEqual(bank.view(),[])
        self.assertEqual(bank.references('owner'),());self.assertEqual(bank.ready_audio('owner'),b'')

    def test_weak_existing_guest_cannot_seed_a_self_matching_bank_canonical(self):
        bank=VoiceAccumulator()
        bank.set_candidates([{'speaker_id':'speaker_existing','references':[(1.,0.,0.)]}])
        weak=bank.observe_single(item(at_score(.67),1),'weak_seed',0,1500)[0]
        self.assertEqual(weak['candidate_id'],'speaker_existing')
        self.assertEqual(weak['status'],'candidate');self.assertIsNone(weak['speaker_id'])
        self.assertFalse(weak['ready']);self.assertEqual(bank.view(),[])
        self.assertEqual(bank.references('speaker_existing'),())
        self.assertEqual(bank.ready_audio('speaker_existing'),b'')
        self.assertEqual(bank._seen,{});self.assertEqual(bank._receipts,{})
        strong=bank.observe_single(item(at_score(.75),2,ms=1000),'strong_seed',1500,2500)[0]
        self.assertIsNotNone(strong['speaker_id']);self.assertEqual(strong['candidate_id'],'speaker_existing')
        again=bank.observe_single(item(at_score(.76),3,ms=1000),'coherent',2500,3500)[0]
        self.assertEqual(again['speaker_id'],strong['speaker_id'])
        self.assertTrue(again['ready']);self.assertEqual(again['observations'],2)

    def test_pair_ambiguity_still_cannot_merge_simultaneous_voices(self):
        bank=VoiceAccumulator();bank.observe_single(item((1.,0.,0.),1),'first',0,1500)
        pair=[item(at_score(.67),2,quality='separated'),item(at_score(.68),3,quality='separated')]
        before=bank.view()
        result=bank.observe_pair(pair,'simultaneous',1500,3000)
        self.assertTrue(all(row['status']=='ambiguous' for row in result))
        self.assertEqual(bank.view(),before)


if __name__=='__main__':unittest.main()
