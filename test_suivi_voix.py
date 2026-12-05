"""Similarity indices are evidence, not identity probabilities or owner-name permissions."""
import math
import unittest
from interlocuteurs import Monde
from suivi_voix import comparer
from identite import identite_declaree

class Matching(unittest.TestCase):
    def test_owner_and_guest_are_ranked_with_a_separation_margin(self):
        guest=Monde('guest',anchor=(0.,1.))
        result=comparer((1.,0.),[(1.,0.)],[guest])
        self.assertEqual(result['candidate'],'owner')
        self.assertEqual(result['margin'],1)
        self.assertFalse(result['calibrated_probability'])

    def test_similar_voices_abstain_instead_of_forcing_a_winner(self):
        guest=Monde('guest',anchor=(.83,math.sqrt(1-.83**2)))
        result=comparer((1.,0.),[(.85,math.sqrt(1-.85**2))],[guest])
        self.assertIsNone(result['candidate'])
        self.assertAlmostEqual(result['margin'],.02)

    def test_verified_owner_can_use_multiple_authoritative_references(self):
        result=comparer((1.,0.),[(.5,math.sqrt(.75)),(.91,math.sqrt(1-.91**2))])
        self.assertEqual(result['candidate'],'owner')

    def test_missing_audio_has_no_invented_scores(self):
        self.assertEqual(comparer(None,[(1.,0.)])['candidates'],[])

    def test_owner_voice_alias_is_not_a_second_biometric_identity(self):
        guest=Monde('alias',anchor=(1.,0.),conflict_owner=True)
        self.assertEqual(comparer((1.,0.),[(1.,0.)],[guest])['candidate'],'owner')

    def test_acknowledgements_are_not_declared_people(self):
        for text in ["c’est OK", "c'est top", "c'est parfait", "je suis OK", "c'est super normalement"]:
            self.assertEqual(identite_declaree(text,'Luqman')['decision'],'aucune',text)
        self.assertEqual(identite_declaree("Je m'appelle Okba.",'Luqman')['prenom'],'Okba')

if __name__=='__main__':unittest.main()
