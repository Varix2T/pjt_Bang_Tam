import unittest

from recommendations.semantic_guards import enforce_semantic_guards
from recommendations.subject_matching import find_subject_terms


def approved(quote, qualifier_quote):
    return {
        'subject': 'dog',
        'qualifiers': ['귀여운'],
        'status': 'confirmed',
        'evidence': {
            'id': 'd0',
            'quote': quote,
        },
        'qualifier_evidence': [{
            'qualifier': '귀여운',
            'evidence': {
                'id': 'd0',
                'quote': qualifier_quote,
            },
        }],
        'title_literal': False,
        'title_evidence': None,
    }


class SemanticGuardTests(unittest.TestCase):
    def test_korean_count_is_not_dog(self):
        self.assertEqual(
            find_subject_terms('다섯 개의 용 영역이 있다.', 'dog'),
            [],
        )

    def test_unrelated_primary_quote_is_rejected(self):
        result = enforce_semantic_guards(approved(
            'In that world, a small patch of darkness was born.',
            'dogs, people and machines fly through the air.',
        ))

        self.assertEqual(result['status'], 'unknown')

    def test_flying_dogs_do_not_prove_cuteness(self):
        quote = 'Dogs, people and machines fly through the air.'
        result = enforce_semantic_guards(approved(quote, quote))

        self.assertEqual(result['status'], 'unknown')

    def test_loyal_dog_does_not_prove_cuteness(self):
        quote = 'With you every step is your loyal dog companion.'
        result = enforce_semantic_guards(approved(quote, quote))

        self.assertEqual(result['status'], 'unknown')

    def test_explicit_cute_puppies_pass_guard(self):
        quote = 'Care for cute puppies in your shelter.'
        result = enforce_semantic_guards(approved(quote, quote))

        self.assertEqual(result['status'], 'confirmed')

    def test_negative_cuteness_is_not_approved(self):
        quote = 'These dogs are not cute.'
        result = enforce_semantic_guards(approved(quote, quote))

        self.assertEqual(result['status'], 'unknown')