from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings

from .general_search import search_general_intent
from .relevance_ranking import rank_results, score_components, validate_rankings, checked_grade, ranking_request


def condition(strength='required', db_filter=None):
    return {'text': '작물 재배', 'source_quote': '작물 재배', 'aspect': 'mechanic',
            'strength': strength, 'terms': ['crops'], 'db_filter': db_filter}


def result(pk, preference=None):
    checks = [{'index': 0, 'status': 'met', 'explanation': '작물 재배',
               'evidence': [{'field': 'description', 'quote': 'Grow crops.'}]}]
    if preference is not None:
        checks.append({'index': 1, 'status': preference, 'evidence': []})
    return {'game_id': pk, 'semantic_evidence': {'checks': checks}}


def grade(pk, specificity=4, prominence=4, evidence_quality=4):
    return {'game_id': pk, 'specificity': specificity, 'prominence': prominence,
            'evidence_quality': evidence_quality, 'reason': '직접 확인한 재배 근거',
            'required_mismatches': [],
            'evidence_refs': [{'condition_index': 0, 'evidence_index': 0}]}


class RelevanceRankingTests(SimpleTestCase):
    def setUp(self):
        self.intent = {'query': '작물 재배', 'conditions': [condition()]}

    def test_stronger_match_ranks_first_even_with_larger_id(self):
        provider = Mock(side_effect=[{'rankings': [grade(1, 3, 2, 3)]}, {'rankings': [grade(99)]}])
        rows = rank_results(self.intent, [result(1), result(99)], provider)
        self.assertEqual([(r['game_id'], r['match_score']) for r in rows], [(99, 100), (1, 68)])

    def test_true_ties_stay_equal(self):
        provider = Mock(side_effect=[{'rankings': [grade(2)]}, {'rankings': [grade(1)]}])
        rows = rank_results(self.intent, [result(2), result(1)], provider)
        self.assertEqual([r['match_score'] for r in rows], [100, 100])

    def test_input_order_and_other_results_do_not_normalize_score(self):
        target = grade(42, 3, 3, 3)
        one = rank_results(self.intent, [result(42)], Mock(return_value={'rankings': [target]}))
        many = rank_results(self.intent, [result(42), result(1)],
                            Mock(side_effect=[{'rankings': [target]}, {'rankings': [grade(1)]}]))
        self.assertEqual(one[0]['match_score'], 75)
        self.assertEqual(many[1]['match_score'], 75)

    def test_preference_changes_rank_without_rejecting_game(self):
        self.intent['conditions'].append(condition('preferred'))
        rows = rank_results(self.intent, [result(1, 'unknown'), result(2, 'met')],
                            Mock(side_effect=[{'rankings': [grade(1)]}, {'rankings': [grade(2)]}]))
        self.assertEqual([(r['game_id'], r['match_score']) for r in rows], [(2, 100), (1, 80)])

    def test_every_semantic_dimension_is_monotonic(self):
        for dimension in ('specificity', 'prominence', 'evidence_quality'):
            values = []
            for value in range(5):
                grades = grade(1)
                grades[dimension] = value
                values.append(score_components(grades)[0])
            self.assertEqual(values, sorted(set(values)))

    def test_db_only_has_no_basis_to_fabricate_score_differences(self):
        self.intent['conditions'][0]['db_filter'] = {'field': 'is_singleplayer', 'op': 'eq', 'value': True}
        provider = Mock()
        rows = rank_results(self.intent, [result(1), result(2)], provider)
        self.assertEqual([r['match_score'] for r in rows], [100, 100])
        provider.assert_not_called()

    def test_invalid_rankings_are_rejected(self):
        mutations = [lambda r: r.update(game_id=999), lambda r: r.update(specificity=True),
                     lambda r: r.update(prominence=5), lambda r: r.update(evidence_refs=[]),
                     lambda r: r.update(evidence_refs=[{'condition_index': 0, 'evidence_index': 99}]),
                     lambda r: r.update(reason='')]
        for mutate in mutations:
            row = grade(1)
            mutate(row)
            with self.subTest(row=row), self.assertRaises(ValueError):
                validate_rankings({'rankings': [row]}, {1: {(0, 0)}})
        for rows in ([], [grade(1), grade(1)]):
            with self.assertRaises(ValueError):
                validate_rankings({'rankings': rows}, {1: {(0, 0)}})

    def test_bad_provider_output_is_retried_then_fails_without_fake_score(self):
        provider = Mock(return_value={'rankings': []})
        with self.assertRaises(ValueError):
            rank_results(self.intent, [result(1)], provider)
        self.assertEqual(provider.call_count, 2)

    def test_every_required_condition_needs_ranking_evidence(self):
        with self.assertRaises(ValueError):
            validate_rankings({'rankings': [grade(1)]}, {1: {(0, 0), (1, 0)}})

    def test_placeholder_reason_is_not_an_actual_explanation(self):
        row = grade(1)
        row['reason'] = '인용에 근거한 실제 평가 이유를 여기에 작성'
        with self.assertRaises(ValueError):
            validate_rankings({'rankings': [row]}, {1: {(0, 0)}})

    def test_surrounding_source_is_available_for_disambiguation(self):
        import json
        provider = Mock(return_value={'rankings': [grade(1)]})
        context = {'description': 'An investigation aboard an alien spacecraft.'}
        rank_results(self.intent, [result(1)], provider, contexts={1: context})
        payload = json.loads(provider.call_args.args[0][1]['content'])
        self.assertEqual(payload['games'][0]['source_context'], context)

    @override_settings(SEARCH_EXPAND_TERMS=False, SEARCH_RANK_RESULTS=True, SEARCH_VERIFY_WORKERS=1, SEARCH_ADAPTIVE_ENABLED=False)
    def test_rank_after_eligibility_and_before_limit(self):
        games = [SimpleNamespace(game_id=i, search_features={}) for i in (1, 2, 3)]
        verified = [deepcopy(result(i)['semantic_evidence']) for i in (1, 2, 3)]
        verified[1]['checks'][0]['status'] = 'unknown'
        for row in verified:
            row['features'] = []
        provider = Mock(side_effect=[{'rankings': [grade(1, 2, 2, 2)]}, {'rankings': [grade(3)]}])
        for game in games:
            game.title = str(game.game_id)
        with patch('recommendations.general_search.retrieve_candidates', return_value=[(g, 1, 1) for g in games]), \
             patch('recommendations.general_search.verify_game', side_effect=verified), \
             patch('recommendations.general_search.search_json', provider):
            search = search_general_intent(self.intent, limit=1)
        self.assertEqual([r['game_id'] for r in search['results']], [3])
        import json
        sent = [json.loads(c.args[0][1]['content']) for c in provider.call_args_list]
        self.assertEqual([p['games'][0]['game_id'] for p in sent], [1, 3])
        self.assertTrue(all(len(p['games']) == 1 for p in sent))

    def test_same_game_receives_identical_request_regardless_of_candidates(self):
        captured = []
        def provider(messages, **kwargs):
            import json
            payload = json.loads(messages[1]['content'])
            self.assertEqual(len(payload['games']), 1)
            pk = payload['games'][0]['game_id']
            if pk == 42:
                captured.append(messages)
            return {'rankings': [grade(pk)]}
        rank_results(self.intent, [result(42)], provider)
        rank_results(self.intent, [result(1), result(42), result(99)], provider)
        self.assertEqual(captured[0], captured[1])

    def test_precomputed_grade_avoids_scoring_again_when_sorting(self):
        row = result(1)
        row['semantic_evidence']['ranking_grade'] = grade(1, 3, 3, 3)
        call = Mock()
        self.assertEqual(rank_results(self.intent, [row], call)[0]['match_score'], 75)
        call.assert_not_called()

    def test_tag_only_evidence_cannot_earn_full_detailed_evidence_score(self):
        row = result(1)
        row['semantic_evidence']['checks'][0]['evidence'][0]['field'] = 'source_tag'
        request = ranking_request(self.intent, 1, row['semantic_evidence']['checks'])
        scored = checked_grade(grade(1), request)
        self.assertEqual(scored['evidence_quality'], 3)
        self.assertEqual(scored['prominence'], 3)
        self.assertEqual(scored['evidence_cap'], 'classification_only')

    def test_reference_pairs_are_normalized_without_inventing_evidence(self):
        request = ranking_request(self.intent, 1, result(1)['semantic_evidence']['checks'])
        value = grade(1)
        value['evidence_refs'] = [[0, 0]]
        self.assertEqual(checked_grade(value, request)['evidence_refs'],
                         [{'condition_index': 0, 'evidence_index': 0}])
        for refs in ([[0, 99]], [[True, 0]], [[0, 0, 1]], [['0', '0']]):
            value['evidence_refs'] = refs
            with self.assertRaises(ValueError):
                checked_grade(value, request)

    def test_mismatch_requires_a_real_required_condition_and_reference(self):
        request = ranking_request(self.intent, 1, result(1)['semantic_evidence']['checks'])
        value = grade(1)
        value['required_mismatches'] = [{'condition_index': 5, 'reason': '없는 조건',
            'evidence_refs': [{'condition_index': 0, 'evidence_index': 0}]}]
        with self.assertRaises(ValueError):
            checked_grade(value, request)

    def test_single_game_top_level_mismatch_array_is_unambiguous(self):
        value = grade(1)
        value.pop('required_mismatches')
        call = Mock(return_value={'rankings': [value], 'required_mismatches': []})
        self.assertEqual(rank_results(self.intent, [result(1)], call)[0]['match_score'], 100)
        self.assertEqual(call.call_count, 1)
        with self.assertRaises(ValueError):
            rank_results(self.intent, [result(1)], Mock(return_value={'rankings': [value]}))

    def test_scorer_is_not_shown_the_eligibility_verdict_or_reason(self):
        import json
        row = result(1)
        row['semantic_evidence']['checks'][0]['explanation'] = 'prior verdict secret'
        provider = Mock(return_value={'rankings': [grade(1)]})
        rank_results(self.intent, [row], provider)
        payload = provider.call_args.args[0][1]['content']
        self.assertNotIn('prior verdict secret', payload)
        self.assertNotIn('status', json.loads(payload)['games'][0])
