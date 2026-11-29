import copy
import json
from types import SimpleNamespace
from unittest.mock import Mock
from django.test import SimpleTestCase
from .evidence_review import expand_terms, review_support


class EvidenceReviewTests(SimpleTestCase):
    def test_candidate_fusion_preserves_both_routes_without_duplicates(self):
        from .general_search import merge_candidate_routes
        def row(pk):
            return (SimpleNamespace(game_id=pk), [], ())
        merged = merge_candidate_routes([row(1), row(2), row(3)], [row(4), row(1), row(5)])
        self.assertEqual([r[0].game_id for r in merged], [1, 4, 2, 3, 5])

    def setUp(self):
        self.intent = {'query': '증거를 모으는 게임', 'conditions': [
            {'text': '증거를 모은다', 'source_quote': '증거를 모으는',
             'strength': 'required', 'terms': ['evidence'], 'aspect': 'mechanic'}]}
        self.checks = [{'index': 0, 'status': 'met', 'explanation': 'earlier model certainty',
                        'evidence': [{'field': 'description', 'quote': 'Characters have stories.'}]}]

    def test_expansion_does_not_rewrite_constraints_or_mutate_intent(self):
        before = copy.deepcopy(self.intent)
        call = Mock(return_value={'expansions': [{'index': 0, 'terms': ['clues', 'investigate']}]})
        expanded = expand_terms(self.intent, call)
        self.assertEqual(self.intent, before)
        self.assertIn('clues', expanded['conditions'][0]['terms'])
        self.assertEqual(expanded['conditions'][0]['text'], before['conditions'][0]['text'])

    def test_forged_expansion_index_rejected(self):
        with self.assertRaises(ValueError):
            expand_terms(self.intent, Mock(return_value={'expansions': [{'index': 8, 'terms': ['clue']}]}))

    def test_overlong_expansion_is_repaired_without_dropping_conditions(self):
        bad = {'expansions': [{'index': 0, 'terms': ['term' + str(i) for i in range(14)]}]}
        good = {'expansions': [{'index': 0, 'terms': ['clues', 'investigate']}]}
        call = Mock(side_effect=[bad, good])
        out = expand_terms(self.intent, call)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(out['conditions'][0]['text'], self.intent['conditions'][0]['text'])
        self.assertEqual(out['conditions'][0]['terms'], ['evidence', 'clues', 'investigate'])

    def test_review_rejects_relation_mismatch_instead_of_assigning_low_score(self):
        call = Mock(return_value={'checks': [{'index': 0, 'supported': False,
                    'centrality': 'incidental', 'reason': '배경 설명뿐이다'}],
                    'request_supported': False, 'ranking': None})
        score = review_support(self.intent, self.checks, call)
        self.assertIsNone(score)
        self.assertEqual(self.checks[0]['status'], 'unknown')

    def test_reviewer_is_not_shown_prior_model_reason_or_verdict(self):
        call = Mock(return_value={'checks': [{'index': 0, 'centrality': 'not_applicable', 'supported': False, 'reason': '행동 근거 없음'}],
                                  'request_supported': False})
        review_support(self.intent, self.checks, call)
        data = json.loads(call.call_args.args[0][1]['content'])
        self.assertNotIn('explanation', data['checks'][0])
        self.assertNotIn('status', data['checks'][0])
        self.assertEqual(self.checks[0]['status'], 'unknown')

    def test_string_true_is_not_accepted(self):
        with self.assertRaises(ValueError):
            review_support(self.intent, self.checks, Mock(return_value={
                'checks': [{'index': 0, 'supported': 'true'}], 'request_supported': True}))

    def test_incidental_feature_cannot_satisfy_core_mechanic(self):
        review_support(self.intent, self.checks, Mock(return_value={
            'checks': [{'index': 0, 'supported': True, 'centrality': 'incidental'}],
            'request_supported': True}))
        self.assertEqual(self.checks[0]['status'], 'unknown')

    def test_missing_condition_is_retried_without_automatic_acceptance(self):
        call = Mock(side_effect=[{'checks': [], 'request_supported': True},
            {'checks': [{'index': 0, 'supported': True, 'centrality': 'core'}],
             'request_supported': True}])
        review_support(self.intent, self.checks, call)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(self.checks[0]['status'], 'met')

    def test_reviewer_preserves_positive_evidence(self):
        review_support(self.intent, self.checks, Mock(return_value={
            'checks': [{'index': 0, 'centrality': 'core', 'supported': True}], 'request_supported': True}))
        self.assertEqual(self.checks[0]['status'], 'met')

    def test_optional_unknown_does_not_block_required_condition(self):
        self.intent['conditions'].append({'text': '편안하면 좋겠다', 'source_quote': '편안하면 좋겠다',
                                          'strength': 'preferred', 'terms': ['relax']})
        self.checks.append({'index': 1, 'status': 'met', 'evidence': []})
        review_support(self.intent, self.checks, Mock(return_value={
            'checks': [{'index': 0, 'centrality': 'core', 'supported': True}, {'index': 1, 'centrality': 'not_applicable', 'supported': False}],
            'request_supported': True}))
        self.assertEqual([c['status'] for c in self.checks], ['met', 'unknown'])

    def test_optional_supported_mode_need_not_be_core(self):
        self.intent['conditions'][0]['strength'] = 'preferred'
        review_support(self.intent, self.checks, Mock(return_value={
            'checks': [{'index': 0, 'supported': True, 'centrality': 'incidental'}],
            'request_supported': True}))
        self.assertEqual(self.checks[0]['status'], 'met')
