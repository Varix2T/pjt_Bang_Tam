import unittest

from recommendations.search_intent import (
    IntentValidationError,
    canonical_subject,
    normalize_intent,
)


class SearchIntentTests(unittest.TestCase):
    def test_subject_and_qualifier(self):
        intent = normalize_intent(
            {
                'required_subjects': [
                    {
                        'subject': '강아지',
                        'qualifiers': ['귀여운'],
                        'source_quote': '귀여운 개가 나오는',
                    }
                ],
            },
            '귀여운 개가 나오는 게임',
        )

        subject = intent['required_subjects'][0]

        self.assertEqual(subject['subject'], 'dog')
        self.assertEqual(subject['qualifiers'], ['귀여운'])

    def test_substrings_are_not_dogs(self):
        self.assertEqual(canonical_subject('dogs'), 'dog')

        for word in ('Dogma', 'underdog', 'Watch Dogs', '개발'):
            with self.subTest(word=word):
                self.assertNotEqual(canonical_subject(word), 'dog')

    def test_named_game_is_not_an_animal_requirement(self):
        intent = normalize_intent(
            {
                'named_games': [
                    {
                        'name': 'Watch Dogs',
                        'source_quote': '와치독스',
                    }
                ],
            },
            '와치독스 같은 게임',
        )

        self.assertEqual(intent['required_subjects'], [])
        self.assertEqual(
            intent['named_games'][0]['name'],
            'Watch Dogs',
        )

    def test_excluded_subject(self):
        intent = normalize_intent(
            {
                'excluded_subjects': [
                    {
                        'subject': '개',
                        'qualifiers': [],
                        'source_quote': '개가 없는',
                    }
                ],
            },
            '개가 없는 게임',
        )

        self.assertEqual(intent['required_subjects'], [])
        self.assertEqual(
            intent['excluded_subjects'][0]['subject'],
            'dog',
        )

    def test_invented_source_quote_is_rejected(self):
        with self.assertRaises(IntentValidationError):
            normalize_intent(
                {
                    'required_subjects': [
                        {
                            'subject': 'dog',
                            'qualifiers': [],
                            'source_quote': '강아지를 돌보는',
                        }
                    ],
                },
                '우주 탐험 게임',
            )