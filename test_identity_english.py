"""Direct bilingual name declarations never prove biometric identity."""
import unittest

from identite import identite_declaree


class EnglishIdentity(unittest.TestCase):
    def test_explicit_and_unambiguous_spoken_self_introductions(self):
        for text,name in (
            ('My name is Alice.','Alice'),('Hello, my name is alice.','Alice'),
            ("I'm Alice.",'Alice'),('I am Alice, I will continue our discussion.','Alice'),
            ('This is Alice speaking.','Alice'),('This is Alice on the phone.','Alice'),
            ('My name is Anne-Marie.','Anne-Marie'),("I'm O'Connor.","O'Connor"),
            ("I'm Chat GPT.",'ChatGPT'),('My name is chat gpt.','ChatGPT'),
        ):
            with self.subTest(text=text):
                self.assertEqual(identite_declaree(text,'Luqman'),{'decision':'autre','prenom':name})

    def test_expected_name_in_english_is_only_a_declaration(self):
        for text in ("I'm Luqman.",'I am Lukman.','My name is Luqman.','This is Luqman speaking.'):
            with self.subTest(text=text):self.assertEqual(identite_declaree(text,'Luqman')['decision'],'meme')
        self.assertEqual(identite_declaree('My name is Anne Marie.','Anne-Marie')['decision'],'meme')
        self.assertEqual(identite_declaree('My name is Anne-Marie.','Anne')['decision'],'autre')

    def test_direct_denial_and_expected_persons_relation_close_the_claim(self):
        for text in ("I'm not Luqman.",'I am not Luqman.','I am no longer Luqman.',
                     "This isn't Luqman.",'This is not Luqman.',
                     'I am his colleague.',"I'm her sister.","I'm Luqman's colleague."):
            with self.subTest(text=text):
                self.assertEqual(identite_declaree(text,'Luqman'),{'decision':'autre','prenom':None})
        self.assertEqual(identite_declaree("I'm not Luqman, my name is Alice.",'Luqman'),
                         {'decision':'autre','prenom':'Alice'})

    def test_adjectives_professions_and_objects_are_not_names_even_if_capitalized(self):
        for text in ("I'm fine.","I'm Fine.",'I am interested.','I am Ready.',"I'm happy.",
                     'I am a doctor.','I am Doctor.','I am an engineer.','I am Important.',
                     'This is important.','This is Alice.','This is a lamp.',"I'm Lamp.",
                     'I am with Alice.','I am talking to Alice.','I am calling for Alice.'):
            with self.subTest(text=text):self.assertEqual(identite_declaree(text,'Luqman')['decision'],'aucune')

    def test_third_party_introductions_and_possessives_do_not_name_the_speaker(self):
        for text in ('Let me introduce Alice.','I would like you to meet Alice.',
                     "I'm Alice's colleague.","This is Alice's colleague speaking.",
                     'My colleague is Alice.','My name is Alice is what he said.',
                     'He said my name is Alice.','Alice said I am Bob.',
                     "I'm Alice, she said.",'I will say my name is Alice tomorrow.'):
            with self.subTest(text=text):self.assertEqual(identite_declaree(text,'Luqman')['decision'],'aucune')

    def test_quoted_and_reported_names_and_denials_cannot_replace_current_identity(self):
        for text in ('"My name is Alice."','« Je m’appelle Alice. »',"'I'm Alice.'",'‘I’m Alice.’',
                     'He said "I am Alice" yesterday.',"She said I'm not Luqman.",
                     "Il a dit : je m'appelle Alice.","I said my name is Alice."):
            with self.subTest(text=text):self.assertEqual(identite_declaree(text,'Luqman'),{'decision':'aucune','prenom':None})
        self.assertEqual(identite_declaree("He said I'm Bob, but my name is Alice.",'Luqman'),
                         {'decision':'autre','prenom':'Alice'})

    def test_lone_english_name_is_accepted_only_after_a_current_name_prompt(self):
        for text,name in (('Alice.','Alice'),('Alice speaking.','Alice'),('Chat GPT.','ChatGPT'),('Luqman.','Luqman')):
            with self.subTest(text=text):
                self.assertEqual(identite_declaree(text,'Luqman')['decision'],'aucune')
                result=identite_declaree(text,'Luqman',reponse_prenom=True)
                self.assertEqual(result['prenom'],name)
        for text in ('Fine.','Ready.','Doctor.',"Alice's colleague.",'I.','You.','English.'):
            with self.subTest(text=text):self.assertEqual(identite_declaree(text,'Luqman',reponse_prenom=True)['decision'],'aucune')

    def test_existing_french_declarations_and_denials_keep_their_contract(self):
        for text,expected in (
            ('Je m’appelle Kamille.',{'decision':'meme','prenom':'Kamille'}),
            ('Je suis sa sœur.',{'decision':'autre','prenom':None}),
            ('Ce n’est pas Camille.',{'decision':'autre','prenom':None}),
            ('Je m’appelle Chat GPT, je prends le relais.',{'decision':'autre','prenom':'ChatGPT'}),
            ('C’est Alice à l’appareil.',{'decision':'autre','prenom':'Alice'}),
            ('Je suis intéressé.',{'decision':'aucune','prenom':None}),
            ('C’est trop cher.',{'decision':'aucune','prenom':None}),
        ):
            with self.subTest(text=text):self.assertEqual(identite_declaree(text,'Camille'),expected)


if __name__=='__main__':unittest.main()
