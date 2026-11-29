from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from recommendations import gms
from recommendations.intent_extraction import (
    IntentExtractionError,
    extract_semantic_intent,
)
from recommendations.search_intent import IntentValidationError


def empty_intent():
    return {
        'required_subjects': [],
        'excluded_subjects': [],
        'subject_operator': 'all',
        'named_games': [],
        'genres': [],
        'moods': [],
        'exclude_moods': [],
        'player_modes': [],
        'platforms': [],
        'price_max': None,
        'is_korean': None,
        'unresolved_constraints': [],
    }


@override_settings(RECOMMEND_USE_LLM=True)
class IntentExtractionTests(SimpleTestCase):
    def setUp(self):
        vocabulary_patch = patch(
            'recommendations.intent_extraction._load_vocabularies',
            return_value={
                'genres': ['Adventure'],
                'moods': ['귀여운', '공포'],
                'platforms': ['PC'],
            },
        )
        vocabulary_patch.start()
        self.addCleanup(vocabulary_patch.stop)

    def test_cute_is_attached_to_dog(self):
        data = empty_intent()
        data['required_subjects'] = [{
            'subject': '강아지',
            'qualifiers': ['귀여운'],
            'source_quote': '귀여운 개가 나오는',
        }]

        with patch(
            'recommendations.intent_extraction.gms.chat_json',
            return_value=data,
        ):
            intent = extract_semantic_intent('귀여운 개가 나오는 게임')

        self.assertEqual(intent['required_subjects'][0]['subject'], 'dog')
        self.assertEqual(
            intent['required_subjects'][0]['qualifiers'],
            ['귀여운'],
        )
        self.assertEqual(intent['moods'], [])

    def test_named_game_does_not_create_animal_condition(self):
        data = empty_intent()
        data['named_games'] = [{
            'name': 'Watch Dogs',
            'source_quote': '와치독스',
        }]

        with patch(
            'recommendations.intent_extraction.gms.chat_json',
            return_value=data,
        ):
            intent = extract_semantic_intent('와치독스 같은 게임')

        self.assertEqual(intent['required_subjects'], [])
        self.assertEqual(intent['named_games'][0]['name'], 'Watch Dogs')

    def test_missing_fields_are_rejected(self):
        with patch(
            'recommendations.intent_extraction.gms.chat_json',
            return_value={},
        ):
            with self.assertRaises(IntentValidationError):
                extract_semantic_intent('강아지가 나오는 게임')

    def test_unknown_genre_is_not_silently_dropped(self):
        data = empty_intent()
        data['genres'] = ['UnknownGenre']

        with patch(
            'recommendations.intent_extraction.gms.chat_json',
            return_value=data,
        ):
            with self.assertRaises(IntentValidationError):
                extract_semantic_intent('모험 게임')

    def test_gms_failure_is_not_replaced_with_random_results(self):
        with patch(
            'recommendations.intent_extraction.gms.chat_json',
            side_effect=gms.GMSError('test failure'),
        ):
            with self.assertRaises(IntentExtractionError):
                extract_semantic_intent('강아지가 나오는 게임')