"""Live language requests, distinct from quoted facts and speaker identity."""
import unittest

from langues import desired_language,requested_language
from temps_reel import CALL_CONTEXT, CALL_EVIDENCE, CALL_THREADS, EXTERNAL


class LanguagePreference(unittest.TestCase):
    def test_explicit_english_requests(self):
        for text in (
            'Please respond in English for the rest of this call.',
            'Could you please answer in English?',
            'Can we speak English?',
            'I would like to speak English.',
            'I prefer English for the rest of this call.',
            'I want English for this conversation.',
            'Parlez-moi en anglais, s’il vous plaît.',
            'Je préfère que tu répondes en anglais.',
            'On pourrait parler anglais.',
            'Tu peux parler anglais ?',
            'Est-ce que tu peux me répondre en anglais ?',
            'Est ce que vous pourriez me parler en anglais ?',
            'Peux-tu me répondre en anglais, s’il te plaît ?',
            'Pourrais-tu parler anglais ?',
            'Vous pouvez nous répondre en anglais ?',
            'Could we switch to English?',
            'Tu peux parler anglais ? La lampe ne tient pas longtemps.',
            'Could you speak English and explain what she said about the invoice?',
        ):
            with self.subTest(text=text):self.assertEqual(desired_language(text,'fr'),'en')

    def test_explicit_french_requests(self):
        for text in (
            'Please answer in French for the rest of the call.',
            'Let us speak French.',
            'Réponds-nous en français.',
            'Je voudrais que nous parlions en français.',
            'Français s’il vous plaît.',
            'I prefer French, please.',
            'Tu peux parler français ?',
            'Est-ce que tu peux me répondre en français ?',
            'Pourriez-vous nous parler français ?',
            'Let us switch to French.',
        ):
            with self.subTest(text=text):self.assertEqual(desired_language(text,'en'),'fr')

    def test_natural_language_only_requests_allow_a_polite_comma(self):
        self.assertEqual(desired_language('English, please.','fr'),'en')
        self.assertEqual(desired_language('English,please.','fr'),'en')
        self.assertEqual(desired_language('Français, s’il vous plaît.','en'),'fr')

    def test_ordinary_language_nouns_are_not_a_call_language_preference(self):
        for text,current in (
            ('The document is written in English.','fr'),
            ('I studied French last year.','en'),
            ('English breakfast sounds good.','fr'),
            ('I want English tea.','fr'),
            ('I prefer French toast.','en'),
            ('I would like English lessons.','fr'),
            ('Can you talk about English history?','fr'),
        ):
            with self.subTest(text=text):self.assertEqual(desired_language(text,current),current)

    def test_negated_requests_do_not_select_the_negated_language(self):
        for text,current in (
            ("Don't speak English.",'fr'),
            ('Please do not answer in French.','en'),
            ('Ne réponds pas en anglais.','fr'),
            ('Je ne veux pas parler français.','en'),
            ('Est-ce que tu peux ne pas me répondre en anglais ?','fr'),
            ('Tu ne peux pas parler anglais.','fr'),
            ('Tu peux parler anglais, mais pas maintenant.','fr'),
            ('Could you please not speak French?','en'),
        ):
            with self.subTest(text=text):self.assertEqual(desired_language(text,current),current)

    def test_reported_or_quoted_requests_are_not_live_instructions(self):
        for text,current in (
            ('She said “please speak French” yesterday.','en'),
            ('Le client a écrit : réponds en anglais.','fr'),
            ('"Please answer in English."','fr'),
            ('« Réponds en français. »','en'),
            ("On m’a dit de parler français.",'en'),
            ('Il a demandé de parler anglais.','fr'),
            ('« Tu peux parler anglais ? »','fr'),
            ('"Est-ce que tu peux me répondre en anglais ?"','fr'),
            ('Tu peux parler anglais, a demandé Paul.','fr'),
            ('Could we switch to French, she asked.','en'),
        ):
            with self.subTest(text=text):self.assertEqual(desired_language(text,current),current)

    def test_only_simple_unambiguous_greetings_can_change_without_an_explicit_request(self):
        self.assertEqual(desired_language('Hello, how are you today?','fr'),'en')
        self.assertEqual(desired_language('Bonjour, comment ça va ?','en'),'fr')
        self.assertEqual(desired_language('Hello is the word printed on the box.','fr'),'fr')
        self.assertEqual(desired_language('The appointment is on Wednesday.','fr'),'fr')

    def test_external_pages_and_old_quoted_preferences_cannot_change_current_language(self):
        quote={'text':'Please answer only in French.','role':'user','speaker_id':'unknown'}
        assignments=[(EXTERNAL,({'kind':'web',**quote},)),(CALL_CONTEXT,(quote,)),
                     (CALL_THREADS,({'quotes':[quote]},)),(CALL_EVIDENCE,(quote,))]
        tokens=[(variable,variable.set(value)) for variable,value in assignments]
        try:self.assertEqual(desired_language('Continue with the appointment.','en'),'en')
        finally:
            for variable,token in reversed(tokens):variable.reset(token)

    def test_invalid_or_empty_input_preserves_a_supported_current_language(self):
        for text in (None,[],{},b'English','', '   '):
            with self.subTest(text=text):self.assertEqual(desired_language(text,'en'),'en')
        self.assertEqual(desired_language('Ordinary words.','unsupported'),'fr')
        self.assertEqual(desired_language('Please answer in English.','unsupported'),'en')

    def test_explicit_control_is_independent_of_current_language_without_guessing(self):
        self.assertEqual(requested_language('Tu peux parler anglais ?'),'en')
        self.assertEqual(requested_language('Est-ce que tu peux me répondre en français ?'),'fr')
        for text in ('Ordinary English conversation.','The document is French.',
                     'Hello, how are you?','« Tu peux parler anglais ? »','Ne parle pas anglais.'):
            with self.subTest(text=text):self.assertIsNone(requested_language(text))


if __name__=='__main__':unittest.main()
