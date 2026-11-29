from copy import deepcopy
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, TestCase, override_settings

from .candidate_pool import build_pool, continue_verifying
from .general_search import search_general_intent, verify_game, search_json, evidence_sources
from .search_runtime import SearchBudget, SearchBudgetExceeded, ranking_stage, search_scope
from .verification_cache import cache_context, remember, restore
from .test_general_search import condition, game


def row(pk, required=1, feature=0, weight=1):
    return (game(pk, 'Grow crops.'), [{'index': 0, 'terms': ['crops']}],
            (required, feature, weight, 1))


class CandidatePoolTests(SimpleTestCase):
    def test_protects_feature_route_and_drops_zero_evidence_tail(self):
        original = [row(i, weight=100-i) for i in range(1, 50)] + [row(100, 0, 0)]
        expanded = [row(i, feature=int(i == 40), weight=100-i) for i in range(1, 50)]
        pool, metadata = build_pool(original, expanded, limit=30)
        ids = [r[0].game_id for r in pool]
        self.assertIn(40, ids[:20])
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn(100, metadata['candidate_ids'])

    def test_ten_results_does_not_stop_boundary_probe(self):
        pool, metadata = build_pool([row(i) for i in range(60)], [], 60)
        more, reason = continue_verifying(pool, metadata, 20, 10, 10, 10)
        self.assertTrue(more)
        self.assertEqual(reason, 'boundary_probe')

    def test_weak_tail_stops_without_filling_ten_results(self):
        pool, metadata = build_pool([row(i) for i in range(60)], [], 60)
        more, reason = continue_verifying(pool, metadata, 30, 1, 0, 10)
        self.assertFalse(more)
        self.assertEqual(reason, 'low_retrieval_support_tail')

    def test_strong_features_beyond_30_still_checked_after_ten_results(self):
        pool, metadata = build_pool([row(i, feature=1) for i in range(60)],
                                    [row(i, feature=1) for i in range(60)], 60)
        more, reason = continue_verifying(pool, metadata, 30, 10, 0, 10)
        self.assertTrue(more)
        self.assertEqual(reason, 'promising_unchecked_candidates')

    @override_settings(SEARCH_ADAPTIVE_ENABLED=True, SEARCH_RANK_RESULTS=False, SEARCH_VERIFY_WORKERS=1)
    def test_adaptive_search_continues_past_30_for_strong_tail(self):
        pool, metadata = build_pool([row(i) for i in range(65)], [], 65)
        for value in metadata['candidates'].values():
            value['score'] = 1
            value['feature_hits'] = 1
        def verify(g, intent):
            return {'checks': [{'index': 0, 'status': 'met' if g.game_id == 45 else 'unknown',
                                'explanation': '', 'evidence': []}], 'features': []}
        with patch('recommendations.general_search.prepare_candidate_pool', return_value=(pool, metadata)), \
             patch('recommendations.general_search.verify_game', side_effect=verify):
            result = search_general_intent({'conditions': [condition('재배', ['crops'])]}, max_candidates=60)
        self.assertEqual([r['game_id'] for r in result['results']], [45])
        self.assertEqual(result['checked_count'], 60)
        self.assertEqual(result['stop_reason'], 'candidate_limit')
        self.assertTrue(result['partial'])


@override_settings(SEARCH_CACHE_ENABLED=True, SEARCH_REVIEW_SUPPORT=True)
class VerificationCacheTests(SimpleTestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.settings_override = override_settings(SEARCH_VERIFICATION_CACHE_DIR=self.directory.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.game = game(1, 'Grow crops.')
        self.intent = {'query': '농사', 'conditions': [condition('농사', ['crops'])]}
        self.sources = evidence_sources(self.game)
        self.checks = [{'index': 0, 'status': 'met', 'evidence_ids': ['description:0'],
                        'evidence': [self.sources['description:0']], 'audit': {'index': 0}}]

    def context(self, intent=None, sources=None, policy='v1'):
        return cache_context(self.game, intent or self.intent, sources or self.sources, policy)

    def test_same_conditions_reuse_checks_but_db_predicate_is_fresh(self):
        remember(self.context(), self.checks)
        other = deepcopy(self.intent)
        other['query'] = '가격이 1000원 이하면서 농사'
        other['conditions'].insert(0, {**condition('1000원 이하', []), 'db_filter': {'field':'final_price','op':'lte','value':1000}})
        checks = [{'index':0,'status':'not_met','checked_by':'database'}, {'index':1,'status':'unknown'}]
        self.assertTrue(restore(self.context(intent=other), checks, self.sources))
        self.assertEqual(checks[0]['status'], 'not_met')
        self.assertEqual(checks[1]['index'], 1)
        self.assertEqual(checks[1]['audit']['index'], 1)

    def test_negation_source_and_policy_changes_invalidate(self):
        remember(self.context(), self.checks)
        negative = deepcopy(self.intent)
        negative['conditions'][0]['text'] = '농사가 없는'
        new_sources = deepcopy(self.sources)
        new_sources['description:0']['quote'] = 'No farming.'
        for context in [self.context(intent=negative), self.context(sources=new_sources), self.context(policy='v2')]:
            self.assertFalse(restore(context, deepcopy(self.checks), self.sources))

    def test_joint_request_rejection_is_not_cached(self):
        self.checks[0]['request_audit'] = {'verdict': 'insufficient'}
        remember(self.context(), self.checks)
        self.assertFalse(restore(self.context(), self.checks, self.sources))

    @override_settings(SEARCH_RANK_RESULTS=False)
    def test_hit_still_reviews_new_query_relationships(self):
        audit = {'audits':[{'index':0,'verdict':'supported','missing':[],
                           'evidence_ids':['description:0'],'reason':'재배 행동'}], 'request_verdict':'supported'}
        accepted = {'checks':[{'index':0,'supported':True,'centrality':'core','reason':'직접 근거'}], 'request_supported':True}
        rejected = {'checks':[{'index':0,'supported':False,'centrality':'unknown','reason':'관계 근거 부족'}], 'request_supported':False}
        with patch('recommendations.general_search.search_json', side_effect=[audit, accepted, rejected]) as call:
            first = verify_game(self.game, self.intent)
            second = verify_game(self.game, {**self.intent, 'query':'같은 행동이지만 다른 원문 관계'})
        self.assertEqual(call.call_count, 3)  # second search skips audit, never independent review
        self.assertEqual(first['checks'][0]['status'], 'met')
        self.assertEqual(second['checks'][0]['status'], 'unknown')


class BudgetTests(SimpleTestCase):
    @override_settings(SEARCH_CACHE_ENABLED=False, SEARCH_MAX_GMS_CALLS=3)
    def test_reserves_final_ranking_call_without_fake_provider_calls(self):
        with search_scope() as budget, patch('recommendations.general_search.gms.chat_json', return_value={}) as call:
            for _ in range(2):
                search_json([{'role':'user','content':'test'}])
            with self.assertRaises(SearchBudgetExceeded):
                search_json([{'role':'user','content':'test'}])
            with ranking_stage():
                search_json([{'role':'user','content':'rank'}])
            self.assertEqual(call.call_count, 3)
            self.assertEqual(budget.snapshot()['calls'], 3)

    @override_settings(SEARCH_TIMEOUT_SECONDS=0)
    def test_deadline_stops_new_calls(self):
        budget = SearchBudget()
        with self.assertRaises(SearchBudgetExceeded):
            budget.reserve([{'role':'user','content':'test'}])
        self.assertEqual(budget.calls, 0)

    @override_settings(SEARCH_MAX_INPUT_TOKENS=100, SEARCH_RANKING_RESERVE_TOKENS=30)
    def test_token_budget_reserves_room_for_ranking(self):
        message = [{'role':'user','content':'a' * 54}]  # 50 estimated input tokens
        with search_scope() as budget:
            budget.reserve(message)
            with self.assertRaises(SearchBudgetExceeded):
                budget.reserve(message)
            with ranking_stage():
                budget.reserve(message)
        self.assertEqual(budget.estimated_input_tokens, 100)


class RetrievalAssessmentTests(TestCase):
    def test_quality_evaluation_requires_independent_unchanged_gold_evidence(self):
        from games.models import Game
        from evaluate_search import constraint_issues
        game = Game.objects.create(title='Example', description='An outstanding soundtrack.')
        constraint = {'mood_name': '음악이 좋은', 'reviewed_description_evidence': {
            str(game.pk): {'field': 'description', 'quote': 'An outstanding soundtrack.'}}}
        self.assertEqual(constraint_issues(game, constraint), [])
        game.description = 'A soundtrack exists.'
        self.assertTrue(constraint_issues(game, constraint))
        self.assertTrue(constraint_issues(game, {'mood_name': '음악이 좋은'}))

    def test_candidate_rejection_and_result_limit_are_distinguished(self):
        from games.models import Game
        from evaluate_search import assess
        ids = [Game.objects.create(title=f'Game {i}').pk for i in range(4)]
        case = {'expected': ids, 'expected_mode': 'all', 'forbidden': [], 'constraints': {}}
        raw = {'results': [{'game_id': ids[3]}], 'partial': True,
               'retrieval': {'candidate_ids': ids[1:]},
               'diagnostics': [{'game_id': ids[1], 'admitted': False},
                               {'game_id': ids[2], 'admitted': True},
                               {'game_id': ids[3], 'admitted': True}]}
        result = assess(case, raw, 10)['candidate_evaluation']
        self.assertEqual(result['not_checked'], [ids[0]])
        self.assertEqual(result['rejected_by_verification'], [ids[1]])
        self.assertEqual(result['outside_result_limit'], [ids[2]])
