"""Owner variants stay anchored to native proof and every competing guest."""
import math
import unittest

from interlocuteurs import Monde
from suivi_voix import learn_owner_reference,comparer


NATIVE=(1.,0.,0.)
VARIANT=(.8,.6,0.)


class OwnerReferenceLearning(unittest.TestCase):
    def learn(self,vector=VARIANT,canonical=NATIVE,references=None,guests=(),**kwargs):
        return learn_owner_reference(vector,canonical,[NATIVE] if references is None else references,guests,
                                     voiced_ms=kwargs.pop('voiced_ms',2200),verified=kwargs.pop('verified',True),**kwargs)

    def test_complete_verified_variant_is_added_without_mutating_native_or_input(self):
        refs=[NATIVE]
        result=self.learn(references=refs)
        self.assertEqual(result,[NATIVE,VARIANT]);self.assertEqual(refs,[NATIVE])
        self.assertEqual(NATIVE,(1.,0.,0.));self.assertEqual(comparer(VARIANT,result)['candidate'],'owner')

    def test_useful_speech_boundary_and_literal_verification_are_required(self):
        for duration in (0,1999,1999.9,float('nan'),float('inf'),True,'2200'):
            with self.subTest(duration=duration):self.assertEqual(self.learn(voiced_ms=duration),[NATIVE])
        for verified in (False,None,1,'verified'):
            with self.subTest(verified=verified):self.assertEqual(self.learn(verified=verified),[NATIVE])
        self.assertEqual(self.learn(voiced_ms=2000),[NATIVE,VARIANT])

    def test_invalid_nonfinite_nonunit_and_dimension_mismatch_refuse_learning(self):
        for vector in (None,(),(0.,0.,0.),(.8,.8,0.),(1.,0.),(float('nan'),0.,1.),
                       (float('inf'),0.,0.),(1.,0.,0.)*200):
            with self.subTest(vector_type=type(vector).__name__):self.assertEqual(self.learn(vector),[NATIVE])
        self.assertEqual(self.learn(canonical=(float('nan'),0.,0.)),[NATIVE])
        self.assertEqual(self.learn(canonical=(2.,0.,0.)),[NATIVE])

    def test_unavailable_or_invalid_retained_reference_is_not_a_permission_to_learn(self):
        self.assertEqual(self.learn(references=[NATIVE,None]),[NATIVE,None])
        self.assertEqual(self.learn(references=[VARIANT]),[VARIANT])
        self.assertEqual(self.learn(references=[NATIVE,(1.,0.)]),[NATIVE,(1.,0.)])

    def test_genuine_guest_with_stronger_current_match_blocks_owner_learning(self):
        guest=Monde('speaker_genuine',anchor=VARIANT,anchors=[VARIANT])
        self.assertEqual(comparer(VARIANT,[NATIVE],[guest])['candidate'],'speaker_genuine')
        self.assertEqual(self.learn(guests=[guest]),[NATIVE])

    def test_competing_guest_inside_separation_margin_forces_abstention(self):
        projection=.78;perpendicular=(-.6,.8,0.)
        guest_vector=tuple(projection*x+math.sqrt(1-projection**2)*y for x,y in zip(VARIANT,perpendicular))
        guest=Monde('speaker_similar',anchor=guest_vector)
        self.assertIsNone(comparer(VARIANT,[NATIVE],[guest])['candidate'])
        self.assertEqual(self.learn(guests=[guest]),[NATIVE])

    def test_no_transitive_drift_through_previously_learnt_variant(self):
        refs=[NATIVE,VARIANT];drift=(.69,math.sqrt(1-.69**2),0.)
        self.assertEqual(comparer(drift,refs)['candidate'],'owner')
        self.assertEqual(self.learn(drift,references=refs),refs)
        self.assertEqual(self.learn((-.8,.6,0.),references=refs),refs)

    def test_native_floor_stays_point_seven_even_without_competing_guest(self):
        weak=(.699,math.sqrt(1-.699**2),0.)
        self.assertEqual(self.learn(weak),[NATIVE])
        edge=(.70,math.sqrt(1-.70**2),0.)
        self.assertEqual(self.learn(edge),[NATIVE,edge])

    def test_duplicate_and_near_duplicate_references_do_not_expand_storage(self):
        self.assertEqual(self.learn(NATIVE),[NATIVE])
        duplicate=(.996,math.sqrt(1-.996**2),0.)
        self.assertEqual(self.learn(duplicate),[NATIVE])
        refs=[NATIVE,VARIANT]
        self.assertEqual(self.learn(VARIANT,references=refs),refs)

    def test_native_reference_and_only_three_recent_variants_are_retained(self):
        refs=[NATIVE];variants=[]
        for angle in (0.,1.3,2.6,3.9,5.2):
            current=(.8,.6*math.cos(angle),.6*math.sin(angle));variants.append(current)
            previous=list(refs);refs=self.learn(current,references=refs)
            self.assertLessEqual(len(refs),4);self.assertEqual(refs[0],NATIVE)
            self.assertEqual(previous[0],NATIVE)
        self.assertEqual(refs,[NATIVE,*variants[-3:]])

    def test_reference_list_cannot_grow_when_malformed_internal_history_is_supplied(self):
        refs=[NATIVE,*([VARIANT]*10)]
        self.assertLessEqual(len(self.learn(references=refs,verified=False)),4)
        self.assertEqual(len(refs),11)


if __name__=='__main__':unittest.main()
