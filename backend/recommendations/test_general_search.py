from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from recommendations.general_search import (
    extract_general_intent, retrieve_candidates, search_general_intent, verify_game, audit_checks, search_json, uncovered_request,
)
from recommendations.db_constraints import validate_predicate, required_db_passes
from recommendations.semantic_search import SearchConstraintError


def condition(text, terms, strength='required'):
    return {'text': text, 'source_quote': text, 'terms': terms, 'strength': strength}


def game(pk, description):
    return SimpleNamespace(game_id=pk, title='Example', title_ko='',
                           description=description, description_ko='', final_price=1000,
                           is_singleplayer=True, is_multiplayer=False, is_coop=False,
                           is_korean=True)


def insufficient_audit():
    return {'audits': [{'index': 0, 'verdict': 'insufficient', 'missing': ['근거'],
                        'evidence_ids': [], 'reason': '근거 부족'}],
            'request_verdict': 'insufficient'}


@override_settings(SEARCH_CACHE_ENABLED=False, SEARCH_EXPAND_TERMS=False, SEARCH_REVIEW_SUPPORT=False, SEARCH_RANK_RESULTS=False, SEARCH_ADAPTIVE_ENABLED=False)
class GeneralSearchTests(SimpleTestCase):
    def test_transient_provider_failure_is_retried(self):
        from recommendations.gms import GMSError
        with patch('recommendations.general_search.gms.chat_json',
                   side_effect=[GMSError('HTTP 503'), {'ok': True}]) as call, patch(
                   'recommendations.general_search.time.sleep'):
            self.assertEqual(search_json([{'role': 'user', 'content': 'test'}]), {'ok': True})
        self.assertEqual(call.call_count, 2)

    def test_permanent_provider_failure_is_not_retried(self):
        from recommendations.gms import GMSError
        with patch('recommendations.general_search.gms.chat_json', side_effect=GMSError('HTTP 401')) as call:
            with self.assertRaises(GMSError):
                search_json([{'role': 'user', 'content': 'test'}])
        self.assertEqual(call.call_count, 1)

    def test_tentative_reason_cannot_replace_direct_activity_evidence(self):
        response = {'audits': [{'index': 0, 'verdict': 'supported', 'missing': [],
            'evidence_ids': ['description:0'], 'reason': 'This could imply personal relationships.'}],
            'request_verdict': 'supported'}
        with patch('recommendations.general_search.gms.chat_json', return_value=response):
            result = verify_game(game(1, 'Manage public approval.'),
                                 {'conditions': [condition('개인 관계 형성', ['relationship'])]})
        self.assertEqual(result['checks'][0]['status'], 'unknown')

    def test_speculation_is_not_accepted_as_direct_support(self):
        checks = [{'index': 0, 'status': 'met', 'evidence': [{'quote': 'Unusual weather.'}]}]
        response = {'audits': [{'index': 0, 'verdict': 'supported', 'missing': [],
                                'reason': '날씨를 조작할 수 있음을 암시한다.'}],
                    'request_verdict': 'supported'}
        with patch('recommendations.general_search.gms.chat_json', return_value=response):
            audit_checks({'conditions': [condition('날씨를 조작한다', ['weather'])]}, checks)
        self.assertEqual(checks[0]['status'], 'unknown')

    def test_malformed_candidate_response_is_held_back(self):
        with patch('recommendations.general_search.gms.chat_json', return_value={'audits': []}):
            result = verify_game(game(1, 'Cook food.'), {'conditions': [condition('요리', ['cook'])]})
        self.assertTrue(result['verification_error'])
        self.assertEqual(result['checks'][0]['status'], 'unknown')

    def test_db_filter_words_do_not_demote_semantically_relevant_game(self):
        solo = condition('혼자 가능', ['solo'])
        solo['db_filter'] = {'field': 'is_singleplayer', 'op': 'eq', 'value': True}
        intent = {'conditions': [solo, condition('포털 퍼즐', ['portal', 'puzzle'])]}
        with patch('recommendations.general_search.Game') as model:
            model.objects.order_by.return_value.iterator.return_value = iter([
                game(1, 'A solo puzzle.'), game(2, 'A portal puzzle.')])
            rows = retrieve_candidates(intent)
        self.assertEqual(rows[0][0].game_id, 2)

    def test_missing_background_cannot_be_silently_dropped(self):
        self.assertIn('혹한', uncovered_request('혹한에서 도시를 운영하는 게임', [
            {'source_quote': '도시를 운영하는'}]))
        self.assertEqual(uncovered_request('혹한에서 도시를 운영하는 게임', [
            {'source_quote': '혹한에서'}, {'source_quote': '도시를 운영하는'}]), '')
        self.assertEqual(uncovered_request('농사가 핵심이고 협동도 되면 좋겠어', [
            {'source_quote': '농사가'}, {'source_quote': '협동도 되면 좋겠어'}]), '')

    def test_shared_generic_word_does_not_count_as_all_conditions(self):
        intent = {'conditions': [condition('탐험', ['underwater', 'manage']),
                                 condition('산소', ['oxygen', 'manage']),
                                 condition('식량', ['food', 'manage'])]}
        with patch('recommendations.general_search.Game') as model:
            model.objects.order_by.return_value.iterator.return_value = iter([
                game(1, 'Manage a city.'), game(2, 'Dive underwater and replenish oxygen.')])
            rows = retrieve_candidates(intent)
        self.assertEqual(rows[0][0].game_id, 2)
        self.assertEqual(rows[1][1], [])

    def test_model_can_omit_already_checked_database_condition(self):
        conditions = [condition('가격 제한', ['price']), condition('요리', ['cook'])]
        checks = [{'index': 0, 'status': 'met', 'checked_by': 'database', 'evidence': []},
                  {'index': 1, 'status': 'unknown', 'evidence': []}]
        response = {'audits': [{'index': 1, 'verdict': 'supported', 'missing': [],
                                'evidence_ids': ['description:0']}], 'request_verdict': 'supported'}
        with patch('recommendations.general_search.gms.chat_json', return_value=response):
            audit_checks({'conditions': conditions}, checks,
                         {'description:0': {'id': 'description:0', 'field': 'description', 'quote': 'Cook food.'}})
        self.assertEqual([c['status'] for c in checks], ['met', 'met'])

    def test_cache_reuses_exact_request_and_invalidates_content_and_model(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory, override_settings(SEARCH_CACHE_ENABLED=True, BASE_DIR=directory):
            with patch('recommendations.general_search.gms.chat_json', return_value={'ok': True}) as call:
                first = [{'role': 'user', 'content': 'source A'}]
                search_json(first)
                search_json(first)
                self.assertEqual(call.call_count, 1)
                search_json([{'role': 'user', 'content': 'source B'}])
                self.assertEqual(call.call_count, 2)
                with override_settings(SEARCH_INTENT_MODEL='different-model'):
                    search_json(first)
                self.assertEqual(call.call_count, 3)

    def test_audit_selects_direct_source(self):
        audit = {'audits': [{'index': 0, 'verdict': 'supported', 'missing': [],
                            'evidence_ids': ['description:0'], 'reason': '재배 근거'}],
                 'request_verdict': 'supported'}
        with patch('recommendations.general_search.gms.chat_json', return_value=audit):
            result = verify_game(game(1, 'Grow crops.'), {'conditions': [condition('재배', ['crops'])]})
        self.assertEqual(result['checks'][0]['status'], 'met')
        self.assertEqual(result['checks'][0]['evidence'][0]['quote'], 'Grow crops.')

    def test_price_limit_rejects_expensive_and_unknown(self):
        predicate = validate_predicate({'field': 'final_price', 'op': 'lte', 'value': 10000}, '1만 원 이하')
        c = condition('1만원 이하', ['price'])
        c['db_filter'] = predicate
        intent = {'conditions': [c]}
        for price, expected in [(6500, True), (10000, True), (10001, False), (None, False)]:
            g = game(1, '')
            g.final_price = price
            self.assertEqual(required_db_passes(g, intent), expected)

    def test_price_extraction_cannot_invent_amount(self):
        with self.assertRaises(ValueError):
            validate_predicate({'field': 'final_price', 'op': 'lte', 'value': 1000}, '1만 원 이하')

    def test_optional_coop_does_not_filter_solo_game(self):
        c = condition('협동이면 좋겠다', ['coop'], 'preferred')
        c['db_filter'] = {'field': 'is_coop', 'op': 'eq', 'value': True}
        self.assertTrue(required_db_passes(game(1, ''), {'conditions': [c]}))

    def test_singleplayer_filter_allows_games_also_supporting_coop(self):
        c = condition('혼자 가능', ['single'])
        c['db_filter'] = {'field': 'is_singleplayer', 'op': 'eq', 'value': True}
        g = game(1, '')
        g.is_coop = True
        self.assertTrue(required_db_passes(g, {'conditions': [c]}))
        g.is_singleplayer = False
        self.assertFalse(required_db_passes(g, {'conditions': [c]}))

    def test_metadata_only_verification_uses_no_gms(self):
        c = condition('한국어 지원', ['Korean'])
        c['db_filter'] = {'field': 'is_korean', 'op': 'eq', 'value': True}
        with patch('recommendations.general_search.gms.chat_json') as call:
            result = verify_game(game(1, ''), {'conditions': [c]})
        call.assert_not_called()
        self.assertEqual(result['checks'][0]['status'], 'met')

    @override_settings(RECOMMEND_USE_LLM=True)
    def test_activity_and_preference_preserved(self):
        data = {'conditions': [condition('농사', ['farm', '작물']),
                              condition('협동이면 좋겠다', ['coop'], 'preferred')],
                'unresolved': []}
        with patch('recommendations.general_search.gms.chat_json', return_value=data):
            intent = extract_general_intent('농사, 협동이면 좋겠다')
        self.assertEqual(intent['conditions'][1]['strength'], 'preferred')

    @override_settings(RECOMMEND_USE_LLM=True)
    def test_invented_source_rejected(self):
        data = {'conditions': [condition('농사', ['farm'])], 'unresolved': []}
        with patch('recommendations.general_search.gms.chat_json', return_value=data):
            with self.assertRaises(ValueError):
                extract_general_intent('우주 탐험')

    @override_settings(RECOMMEND_USE_LLM=True)
    def test_understandable_unresolved_request_can_be_repaired(self):
        bad = {'conditions': [], 'unresolved': ['농사']}
        good = {'conditions': [condition('농사', ['farm'])], 'unresolved': []}
        with patch('recommendations.general_search.gms.chat_json', side_effect=[bad, good]) as call:
            out = extract_general_intent('농사')
        self.assertEqual(call.call_count, 2)
        self.assertEqual(out['conditions'][0]['source_quote'], '농사')

    @override_settings(RECOMMEND_USE_LLM=True)
    def test_failed_intent_repair_does_not_drop_unresolved_constraints(self):
        data = {'conditions': [], 'unresolved': ['해석 불가']}
        with patch('recommendations.general_search.gms.chat_json', return_value=data) as call:
            with self.assertRaises(SearchConstraintError):
                extract_general_intent('해석 불가')
        self.assertEqual(call.call_count, 2)

    def test_activity_coverage_ranks_above_single_word(self):
        intent = {'conditions': [condition('재배', ['crops']),
                                 condition('관계 형성', ['relationships'])]}
        with patch('recommendations.general_search.Game') as model:
            model.objects.order_by.return_value.iterator.return_value = iter([
                game(1, 'Transport crops.'),
                game(2, 'Grow crops and build relationships.'),
                game(3, 'Explore space.'),
            ])
            rows = retrieve_candidates(intent)
        self.assertEqual([r[0].game_id for r in rows], [2, 1, 3])

    def test_forged_evidence_becomes_unknown(self):
        response = {'audits': [{'index': 0, 'verdict': 'supported', 'missing': [],
                               'evidence_ids': [], 'quote': 'Grow crops.', 'reason': '농사 가능'}],
                    'request_verdict': 'supported'}
        with patch('recommendations.general_search.gms.chat_json', return_value=response):
            result = verify_game(game(1, 'Explore space.'),
                                 {'conditions': [condition('농사', ['farm'])]})
        self.assertEqual(result['checks'][0]['status'], 'unknown')
        self.assertEqual(result['title_support'], [])

    def test_source_id_preserves_exact_korean_sentence(self):
        g = game(1, 'Grow crops.')
        g.description_ko = '작물을 심고 돌보고, 주민들과 관계를 맺습니다.'
        audit = {'audits': [{'index': 0, 'verdict': 'supported', 'missing': [], 'reason': '직접 근거',
                            'evidence_ids': ['description_ko:0']}],
                 'request_verdict': 'supported'}
        with patch('recommendations.general_search.gms.chat_json', return_value=audit):
            result = verify_game(g, {'conditions': [condition('농사와 교류', ['farm'])]})
        self.assertEqual(result['checks'][0]['status'], 'met')
        self.assertEqual(result['checks'][0]['evidence'][0]['quote'], g.description_ko)
        self.assertEqual(result['checks'][0]['evidence'][0]['field'], 'description_ko')

    def test_invented_source_id_is_rejected(self):
        response = {'audits': [{'index': 0, 'verdict': 'supported', 'missing': [],
                               'evidence_ids': ['description:999'], 'reason': '농사 가능'}],
                    'request_verdict': 'supported'}
        with patch('recommendations.general_search.gms.chat_json', return_value=response):
            result = verify_game(game(1, 'Explore space.'),
                                 {'conditions': [condition('농사', ['farm'])]})
        self.assertEqual(result['checks'][0]['status'], 'unknown')
        self.assertEqual(result['checks'][0]['evidence'], [])

    def test_compound_cooking_phrase_retrieves_cooking(self):
        intent = {'conditions': [condition('온라인 요리', ['co-op cooking', 'cooking with friends'])]}
        with patch('recommendations.general_search.Game') as model:
            model.objects.order_by.return_value.iterator.return_value = iter([
                game(1, 'Solve cooperative tests.'), game(2, 'Cooking online with friends.')])
            rows = retrieve_candidates(intent)
        self.assertEqual(rows[0][0].game_id, 2)

    def test_rules_outweigh_generic_puzzle(self):
        intent = {'conditions': [condition('규칙 변경', ['puzzle game', 'change game rules', 'move blocks'])]}
        with patch('recommendations.general_search.Game') as model:
            model.objects.order_by.return_value.iterator.return_value = iter([
                game(1, 'A puzzle game.'), game(2, 'A puzzle game. Change the rules by moving blocks.')])
            rows = retrieve_candidates(intent)
        self.assertEqual(rows[0][0].game_id, 2)

    def test_partial_evidence_cannot_admit_compound_condition(self):
        checks = [{'index': 0, 'status': 'met', 'evidence': [
            {'quote': 'Two players solve tests together.'}]}]
        intent = {'conditions': [condition('온라인 요리', ['cooking'])]}
        response = {'audits': [{'index': 0, 'verdict': 'insufficient',
                               'missing': ['요리'], 'reason': '협동은 요리를 입증하지 못함'}]}
        with patch('recommendations.general_search.gms.chat_json', return_value=response):
            audit_checks(intent, checks)
        self.assertEqual(checks[0]['status'], 'unknown')

    def test_audit_preserves_indices_when_only_later_condition_passed(self):
        import json
        checks = [{'index': 0, 'status': 'unknown', 'evidence': []},
                  {'index': 1, 'status': 'met', 'evidence': [{'quote': 'A puzzle.'}]}]
        intent = {'conditions': [condition('규칙 변경', ['rules']), condition('퍼즐', ['puzzle'])]}
        response = {'audits': [
            {'index': 0, 'verdict': 'insufficient', 'missing': ['규칙 변경']},
            {'index': 1, 'verdict': 'supported', 'missing': []},
        ]}
        with patch('recommendations.general_search.gms.chat_json', return_value=response) as call:
            audit_checks(intent, checks)
        payload = json.loads(call.call_args.args[0][1]['content'])
        self.assertEqual([item['index'] for item in payload['checks']], [0, 1])
        self.assertEqual(checks[0]['status'], 'unknown')
        self.assertEqual(checks[1]['status'], 'met')

    def test_separate_actions_do_not_prove_causal_relationship(self):
        checks = [{'index': i, 'status': 'met', 'evidence': [{'quote': 'Independent action.'}]}
                  for i in range(2)]
        intent = {'query': '차량으로 건물을 파괴하는 게임', 'conditions': [
            condition('차량 운전', ['drive']), condition('건물 파괴', ['destroy'])]}
        response = {'audits': [{'index': i, 'verdict': 'supported', 'missing': []} for i in range(2)],
                    'request_verdict': 'insufficient', 'request_reason': '수단과 결과의 연결 근거 없음'}
        with patch('recommendations.general_search.gms.chat_json', return_value=response):
            audit_checks(intent, checks)
        self.assertTrue(all(c['status'] == 'unknown' for c in checks))

    def test_required_unknown_excluded_preference_unknown_allowed(self):
        intent = {'conditions': [condition('요리', ['cook']),
                                 condition('편안하면 좋겠다', ['relax'], 'preferred')]}
        rows = [(game(i, 'Cook food.'), [], ()) for i in (1, 2)]
        def verify(g, intent):
            return {'checks': [
                {'status': 'met' if g.game_id == 1 else 'unknown', 'explanation': '요리'},
                {'status': 'unknown', 'explanation': '분위기 불명'},
            ], 'title_support': []}
        with patch('recommendations.general_search.retrieve_candidates', return_value=rows), patch(
            'recommendations.general_search.verify_game', side_effect=verify
        ):
            result = search_general_intent(intent)
        self.assertEqual([r['game_id'] for r in result['results']], [1])
        self.assertEqual(len(result['diagnostics']), 2)

    def test_partial_is_not_reported_as_exhaustive(self):
        intent = {'conditions': [condition('퍼즐', ['puzzle'])]}
        rows = [(game(i, 'Puzzle.'), [], ()) for i in (1, 2)]
        with patch('recommendations.general_search.retrieve_candidates', return_value=rows), patch(
            'recommendations.general_search.verify_game',
            return_value={'checks': [{'status': 'unknown'}], 'title_support': []},
        ):
            result = search_general_intent(intent, max_candidates=1)
        self.assertTrue(result['partial'])
        self.assertEqual(result['unchecked_count'], 1)
        self.assertEqual(result['results'], [])
