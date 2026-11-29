from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from games.models import Game
from .gms import GMSError
from .models import RecommendationLog, RecommendationResult
from .semantic_search import SearchConstraintError


@override_settings(RECOMMEND_USE_LLM=True, SEARCH_CACHE_ENABLED=False, SEARCH_EXPAND_TERMS=False, SEARCH_REVIEW_SUPPORT=False, SEARCH_RANK_RESULTS=False, SEARCH_ADAPTIVE_ENABLED=False)
class RecommendationAPITests(TestCase):
    @override_settings(SEARCH_REVIEW_SUPPORT=True, SEARCH_RANK_RESULTS=True)
    def test_explicit_required_mismatch_blocks_even_a_high_score(self):
        review = {'checks': [{'index': 0, 'supported': True, 'centrality': 'core'}],
                  'request_supported': True}
        refs = [{'condition_index': 0, 'evidence_index': 0}]
        ranking = {'rankings': [{'game_id': self.game.pk, 'specificity': 4, 'prominence': 4,
            'evidence_quality': 4, 'reason': '검사 응답 내부의 모순도 차단해야 한다', 'evidence_refs': refs,
            'required_mismatches': [{'condition_index': 0, 'reason': '요청한 관계를 입증하지 못한다',
                                      'evidence_refs': refs}]}]}
        with patch('recommendations.general_search.gms.chat_json',
                   side_effect=[self.intent, self.audit, review, ranking]):
            response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['results'], [])

    @override_settings(SEARCH_REVIEW_SUPPORT=True, SEARCH_RANK_RESULTS=True)
    def test_low_prominence_alone_does_not_reject_an_eligible_result(self):
        review = {'checks': [{'index': 0, 'supported': True, 'centrality': 'core'}],
                  'request_supported': True}
        ranking = {'rankings': [{'game_id': self.game.pk, 'specificity': 3, 'prominence': 1,
            'evidence_quality': 3, 'reason': '통과 조건과 중심성은 별도',
            'evidence_refs': [{'condition_index': 0, 'evidence_index': 0}], 'required_mismatches': []}]}
        with patch('recommendations.general_search.gms.chat_json',
                   side_effect=[self.intent, self.audit, review, ranking]):
            response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['results'][0]['match_score'], 60)

    @override_settings(SEARCH_EXPAND_TERMS=True, SEARCH_REVIEW_SUPPORT=True, SEARCH_RANK_RESULTS=True, SEARCH_ADAPTIVE_ENABLED=True)
    def test_route_runs_expansion_and_independent_review(self):
        expansion = {'expansions': [{'index': 0, 'terms': ['cultivate', 'crops']}]}
        review = {'checks': [{'index': 0, 'centrality': 'core', 'supported': True, 'reason': '재배 행동 확인'}],
                  'request_supported': True}
        ranking = {'rankings': [{'game_id': self.game.pk, 'specificity': 4, 'prominence': 3,
                   'evidence_quality': 3, 'reason': '짧고 직접적인 재배 설명',
                   'required_mismatches': [],
                   'evidence_refs': [{'condition_index': 0, 'evidence_index': 0}]}]}
        with patch('recommendations.general_search.gms.chat_json',
                   side_effect=[self.intent, expansion, self.audit, review, ranking]) as call:
            response = self.post()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(call.call_count, 5)
        self.assertEqual(response.data['results'][0]['match_score'], 88)
        history = self.client.get(f"/api/v1/recommend/logs/{response.data['log_id']}/")
        self.assertEqual(history.data, response.data)
        self.assertTrue(response.data['results'][0]['semantic_evidence']['checks'][0]['independent_review']['supported'])

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='search-test', email='search@example.com',
            nickname='search-test', birth_date='2000-01-01')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.game = Game.objects.create(title='Farm', description='Grow crops.')
        self.intent = {'conditions': [{'text': '농사', 'source_quote': '농사',
            'strength': 'required', 'terms': ['crops'], 'db_filter': None}], 'unresolved': []}
        self.audit = {'audits': [{'index': 0, 'verdict': 'supported', 'missing': [],
            'evidence_ids': ['description:0'], 'reason': '작물을 재배합니다.'}],
            'request_verdict': 'supported'}

    def post(self, prompt='농사'):
        return self.client.post('/api/v1/recommend/', {'prompt_input': prompt}, format='json')

    def test_real_route_engine_persistence_and_history(self):
        self.audit['game_features'] = [{'kind': 'mechanic', 'label': '작물 재배',
            'aliases': ['crop cultivation'], 'role': 'core', 'evidence_ids': ['description:0']}]
        # Only the external provider is mocked: routing, engine, DB and serializer run.
        with patch('recommendations.general_search.gms.chat_json', side_effect=[self.intent, self.audit]) as call:
            response = self.post()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(response.data['search_metadata']['status'], 'complete')
        row = response.data['results'][0]
        self.assertEqual(row['game']['id'], self.game.pk)
        self.assertEqual(row['semantic_evidence']['checks'][0]['evidence'][0]['quote'], 'Grow crops.')
        history = self.client.get(f"/api/v1/recommend/logs/{response.data['log_id']}/")
        self.assertEqual(history.data, response.data)
        self.game.refresh_from_db()
        self.assertEqual(self.game.search_features['features'][0]['label'], '작물 재배')

    def test_invalid_feature_does_not_poison_profile(self):
        self.audit['game_features'] = [{'kind': 'mechanic', 'label': '작물 재배',
            'aliases': [], 'role': 'core', 'evidence_ids': ['invented']}]
        with patch('recommendations.general_search.gms.chat_json', side_effect=[self.intent, self.audit]):
            response = self.post()
        self.assertEqual(response.status_code, 200)
        self.game.refresh_from_db()
        self.assertEqual(self.game.search_features, {})

    def test_query_does_not_replace_completed_general_profile(self):
        from games.services.search_features import fingerprint
        profile = {'index_complete': True, 'source_hash': fingerprint(self.game),
                   'features': [{'kind': 'mechanic', 'label': '농장 경영',
                                 'aliases': ['farm'], 'role': 'core', 'evidence': []}]}
        self.game.search_features = profile
        self.game.save(update_fields=['search_features'])
        self.audit['game_features'] = [{'kind': 'theme', 'label': '작물',
            'aliases': [], 'role': 'incidental', 'evidence_ids': ['description:0']}]
        with patch('recommendations.general_search.gms.chat_json', side_effect=[self.intent, self.audit]):
            response = self.post()
        self.assertEqual(response.status_code, 200)
        self.game.refresh_from_db()
        self.assertEqual(self.game.search_features, profile)

    def test_provider_failure_creates_no_random_results_or_log(self):
        with patch('recommendations.general_search.gms.chat_json', side_effect=GMSError('private provider detail')):
            response = self.post()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('private', str(response.data))
        self.assertFalse(RecommendationLog.objects.exists())
        self.assertFalse(RecommendationResult.objects.exists())

    def test_unsupported_and_invalid_requests(self):
        with patch('recommendations.services.extract_general_intent', side_effect=SearchConstraintError('unsupported')):
            self.assertEqual(self.post().status_code, 422)
        for value in ['', 42, ['농사'], 'a' * 2001]:
            self.assertEqual(self.post(value).status_code, 400)
        self.assertFalse(RecommendationLog.objects.exists())

    def test_partial_verification_is_persisted(self):
        Game.objects.create(title='Second farm', description='Grow crops.')
        with override_settings(SEARCH_MAX_CANDIDATES=1), patch(
            'recommendations.general_search.gms.chat_json', side_effect=[self.intent, self.audit]):
            response = self.post()
        self.assertEqual(response.status_code, 200)
        metadata = response.data['search_metadata']
        self.assertEqual(metadata['status'], 'partial')
        self.assertEqual(metadata['unchecked_count'], 1)

    def test_unconfirmed_game_is_not_replaced_with_random_game(self):
        self.audit['audits'][0].update(verdict='insufficient', missing=['농사'])
        self.audit['request_verdict'] = 'insufficient'
        with patch('recommendations.general_search.gms.chat_json', side_effect=[self.intent, self.audit]):
            response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['results'], [])
        self.assertEqual(response.data['search_metadata']['status'], 'no_results')

    def test_legacy_history_has_no_false_verification(self):
        log = RecommendationLog.objects.create(user=self.user, prompt_input='old')
        response = self.client.get(f'/api/v1/recommend/logs/{log.pk}/')
        self.assertEqual(response.data['search_metadata'], {})

    def test_login_required(self):
        self.client.force_authenticate(user=None)
        self.assertIn(self.post().status_code, [401, 403])
