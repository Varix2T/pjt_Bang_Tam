from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from recommendations import gms
from recommendations.semantic_validation import (
    SemanticValidationError,
    validate_requirement,
)


def requirement():
    return {
        'subject': 'dog',
        'qualifiers': ['귀여운'],
        'title_evidence': [
            {'field': 'title', 'text': 'Happy Puppies'},
        ],
        'description_evidence': [
            {
                'field': 'description',
                'sentence': 'Care for cute puppies.',
                'context': 'Care for cute puppies.',
            },
        ],
        'evidence_truncated': False,
    }


def confirmed_response():
    return {
        'status': 'confirmed',
        'evidence': {
            'id': 'd0',
            'quote': 'Care for cute puppies.',
        },
        'qualifier_evidence': [
            {
                'qualifier': '귀여운',
                'evidence': {
                    'id': 'd0',
                    'quote': 'cute puppies',
                },
            },
        ],
        'title_literal': True,
        'title_evidence': {
            'id': 't0',
            'quote': 'Happy Puppies',
        },
    }


@override_settings(RECOMMEND_USE_LLM=True)
class SemanticValidationTests(SimpleTestCase):
    def test_confirmed_condition_keeps_verified_quotes(self):
        with patch(
            'recommendations.semantic_validation.gms.chat_json',
            return_value=confirmed_response(),
        ):
            result = validate_requirement(requirement())

        self.assertEqual(result['status'], 'confirmed')
        self.assertTrue(result['title_literal'])

    def test_no_description_does_not_call_gms(self):
        item = requirement()
        item['description_evidence'] = []

        with patch(
            'recommendations.semantic_validation.gms.chat_json',
        ) as chat:
            result = validate_requirement(item)

        self.assertEqual(result['status'], 'unknown')
        self.assertFalse(result['title_literal'])
        chat.assert_not_called()

    def test_invented_quote_is_rejected(self):
        response = confirmed_response()
        response['evidence']['quote'] = 'A dog follows the player.'

        with patch(
            'recommendations.semantic_validation.gms.chat_json',
            return_value=response,
        ):
            with self.assertRaises(SemanticValidationError):
                validate_requirement(requirement())

    def test_missing_qualifier_evidence_is_rejected(self):
        response = confirmed_response()
        response['qualifier_evidence'] = []

        with patch(
            'recommendations.semantic_validation.gms.chat_json',
            return_value=response,
        ):
            with self.assertRaises(SemanticValidationError):
                validate_requirement(requirement())

    def test_unknown_does_not_approve_title(self):
        with patch(
            'recommendations.semantic_validation.gms.chat_json',
            return_value={
                'status': 'unknown',
                'title_literal': True,
            },
        ):
            result = validate_requirement(requirement())

        self.assertEqual(result['status'], 'unknown')
        self.assertFalse(result['title_literal'])

    def test_explicit_negative_evidence(self):
        item = requirement()
        item['description_evidence'] = [{
            'sentence': 'There are no dogs in this game.',
            'context': 'There are no dogs in this game.',
        }]

        response = {
            'status': 'contradicted',
            'evidence': {
                'id': 'd0',
                'quote': 'There are no dogs in this game.',
            },
            'qualifier_evidence': [],
            'title_literal': False,
            'title_evidence': None,
        }

        with patch(
            'recommendations.semantic_validation.gms.chat_json',
            return_value=response,
        ):
            result = validate_requirement(item)

        self.assertEqual(result['status'], 'contradicted')

    def test_api_failure_is_not_hidden_as_success(self):
        with patch(
            'recommendations.semantic_validation.gms.chat_json',
            side_effect=gms.GMSError('test failure'),
        ):
            with self.assertRaises(SemanticValidationError):
                validate_requirement(requirement())