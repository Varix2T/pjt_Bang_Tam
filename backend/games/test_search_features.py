from types import SimpleNamespace
from django.test import SimpleTestCase
from games.services.search_features import validate_features, fingerprint, current_features
from unittest.mock import patch
from games.services.feature_index import extract_features
from django.test import TestCase
from django.core.management import call_command
from games.models import Game
from io import StringIO


class SearchFeatureTests(SimpleTestCase):
    def test_index_extraction_has_no_search_conditions_and_retries_invalid_schema(self):
        game = SimpleNamespace(description='Restore an ecosystem.', description_ko='', source_tags=[])
        source = {'description:0': {'id': 'description:0', 'field': 'description', 'quote': game.description}}
        response = {'features': [{'kind': 'mechanic', 'label': '생태계 복원',
            'aliases': ['ecosystem restoration'], 'role': 'core', 'evidence_ids': ['description:0']}]}
        with patch('recommendations.general_search.evidence_sources', return_value=source), patch(
            'recommendations.general_search.search_json', side_effect=[{'audits': []}, response]) as call:
            result = extract_features(game)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result[0]['label'], '생태계 복원')

    def test_groundless_game_can_be_indexed_without_inventing_features(self):
        game = SimpleNamespace(description='', description_ko='', source_tags=[])
        with patch('recommendations.general_search.evidence_sources', return_value={}), patch(
            'recommendations.general_search.search_json', return_value={'features': []}):
            self.assertEqual(extract_features(game), [])

    def test_open_vocabulary_and_normalized_aliases(self):
        for label in ['시간 되감기 퍼즐', '생태계 복원', '법정 논증', '자동화', '리듬']:
            sources = {'description:0': {'id': 'description:0', 'quote': label, 'field': 'description'}}
            item = {'kind': 'mechanic', 'label': label, 'aliases': ['Example', 'example'],
                    'role': 'core', 'evidence_ids': ['description:0']}
            result = validate_features([item, item], sources)
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]['aliases'], ['example'])
            self.assertEqual(result[0]['evidence'][0]['quote'], label)

    def test_forged_source_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_features([{'kind': 'mechanic', 'label': 'new', 'role': 'core',
                                'evidence_ids': ['invented']}], {})

    def test_quality_cannot_be_stored_as_mere_presence(self):
        with self.assertRaises(ValueError):
            validate_features([{'kind': 'quality', 'label': 'excellent visuals',
                                'role': 'incidental', 'evidence_ids': ['d']}], {'d': {'quote': 'Visuals.'}})

    def test_description_and_tags_invalidate_old_profile(self):
        game = SimpleNamespace(description='Original', description_ko='', source_tags=[])
        game.search_features = {'source_hash': fingerprint(game), 'features': [{'label': 'test'}]}
        self.assertTrue(current_features(game))
        game.description = 'Changed'
        self.assertEqual(current_features(game), [])

        game.description = 'Original'
        game.source_tags = [{'name': 'changed'}]
        self.assertEqual(current_features(game), [])


class FeatureIndexCommandTests(TestCase):
    def test_completed_empty_profile_is_not_charged_again(self):
        game = Game.objects.create(title='No description')
        with patch('games.management.commands.index_game_features.extract_features', return_value=[]) as call:
            call_command('index_game_features', run=True, workers=1, stdout=StringIO())
            call_command('index_game_features', run=True, workers=1, stdout=StringIO())
        self.assertEqual(call.call_count, 1)
        game.refresh_from_db()
        self.assertTrue(game.search_features['index_complete'])
