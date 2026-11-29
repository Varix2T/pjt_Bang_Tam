from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from games.models import Game
from recommendations.search_intent import normalize_intent
from recommendations.semantic_search import (
    SearchConstraintError,
    search_by_intent,
)


def dog_intent():
    return normalize_intent(
        {
            'required_subjects': [{
                'subject': 'dog',
                'qualifiers': ['귀여운'],
                'source_quote': '귀여운 개',
            }],
        },
        '귀여운 개 게임',
    )


def verified(game_id, status='confirmed', title_literal=False):
    return {
        'game_id': game_id,
        'required_subjects': [{
            'subject': 'dog',
            'qualifiers': ['귀여운'],
            'status': status,
            'title_literal': title_literal,
        }],
        'excluded_subjects': [],
    }


class SemanticSearchTests(TestCase):
    def test_title_and_description_rank_above_description_only(self):
        description_only = Game.objects.create(
            title='Animal Shelter',
            description='Care for cute puppies.',
        )
        title_and_description = Game.objects.create(
            title='Happy Puppies',
            description='Care for cute puppies.',
        )

        def validate(evidence):
            game_id = evidence['game_id']
            return verified(
                game_id,
                title_literal=(
                    game_id == title_and_description.game_id
                ),
            )

        with patch(
            'recommendations.semantic_search.validate_game_evidence',
            side_effect=validate,
        ):
            result = search_by_intent(dog_intent())

        self.assertEqual(
            [row['game_id'] for row in result['results']],
            [
                title_and_description.game_id,
                description_only.game_id,
            ],
        )
        self.assertEqual(
            [row['match_score'] for row in result['results']],
            [95, 80],
        )

    def test_unknown_is_not_returned(self):
        game = Game.objects.create(
            title='Digital Dogs',
            description='The dogs are software agents.',
        )

        with patch(
            'recommendations.semantic_search.validate_game_evidence',
            return_value=verified(game.game_id, status='unknown'),
        ):
            result = search_by_intent(dog_intent())

        self.assertEqual(result['results'], [])

    def test_price_and_coop_are_required(self):
        Game.objects.create(
            title='Expensive Puppies',
            description='Care for cute puppies.',
            final_price=Decimal('30000'),
            is_coop=True,
        )
        Game.objects.create(
            title='Solo Puppies',
            description='Care for cute puppies.',
            final_price=Decimal('10000'),
            is_coop=False,
        )

        intent = dog_intent()
        intent['price_max'] = 20000
        intent['player_modes'] = ['coop']

        with patch(
            'recommendations.semantic_search.validate_game_evidence',
        ) as validate:
            result = search_by_intent(intent)

        self.assertEqual(result['results'], [])
        validate.assert_not_called()

    def test_candidate_limit_is_reported(self):
        for index in range(3):
            Game.objects.create(
                title=f'Puppy Adventure {index}',
                description='Care for cute puppies.',
            )

        def validate(evidence):
            return verified(evidence['game_id'])

        with patch(
            'recommendations.semantic_search.validate_game_evidence',
            side_effect=validate,
        ) as validator:
            result = search_by_intent(
                dog_intent(),
                max_candidates=1,
            )

        self.assertEqual(validator.call_count, 1)
        self.assertTrue(result['partial'])
        self.assertEqual(result['unchecked_count'], 2)

    def test_unresolved_condition_is_not_ignored(self):
        intent = dog_intent()
        intent['unresolved_constraints'] = ['정확히 3명이 함께 플레이']

        with self.assertRaises(SearchConstraintError):
            search_by_intent(intent)

    def test_named_game_similarity_is_not_silently_ignored(self):
        intent = dog_intent()
        intent['named_games'] = [{
            'name': 'Watch Dogs',
            'source_quote': '와치독스',
        }]

        with self.assertRaises(SearchConstraintError):
            search_by_intent(intent)