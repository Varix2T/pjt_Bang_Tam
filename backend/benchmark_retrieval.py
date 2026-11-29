"""Measure candidate recall, real HTTP requests, tokens and cold/warm latency.

Uses the production service, never writes recommendation logs. Cold mode uses
a new isolated disk cache; existing caches and the game DB are not cleared.
"""
import argparse
import hashlib
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from django.conf import settings
from django.test import override_settings
from recommendations import general_search as engine, gms
from recommendations.services import search_recommendations
from search_eval_cases import CASES

# Frozen before implementation: ordinary paraphrases, not engine-specific IDs.
PARAPHRASES = [
    (101, '씨앗을 심고 수확하면서 마을 사람들과 친해지는 게임', [48]),
    (102, '재료를 캐서 기계로 가공하고 생산 라인을 자동화하는 게임', [604, 792]),
    (103, '노래의 박자에 맞춰 움직이거나 조작하는 게임', [552, 947]),
    (104, '사라진 선원들에게 무슨 일이 있었는지 배 안에서 추리하는 게임', [754]),
    (105, '우주에서 같은 시간이 반복되는 원인을 탐사하며 알아내는 게임', [404]),
    (106, '국경에서 여권과 서류를 대조해서 사람을 통과시킬지 결정하는 게임', [211]),
    (107, '잠수해서 자원을 모으고 산소와 먹을 것을 챙겨 살아남는 게임', [221]),
    (108, '문자로 된 블록의 배치를 바꿔 세계의 규칙을 바꾸는 퍼즐', [996]),
]
ALL_CASES = CASES + [{'number': n, 'query': q, 'expected': ids,
                      'forbidden': [], 'expected_mode': 'all'} for n, q, ids in PARAPHRASES]


def save(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def measure(case, retrieval_only, legacy=False):
    lock = threading.Lock()
    metrics = {'http_calls': 0, 'prompt_tokens': 0, 'completion_tokens': 0,
               'usage_responses': 0, 'http_errors': 0}
    original_post = gms.requests.post
    original_retrieve = engine.retrieve_candidates
    routes = []

    def post(*args, **kwargs):
        with lock:
            metrics['http_calls'] += 1
        response = original_post(*args, **kwargs)
        with lock:
            metrics['http_errors'] += int(not response.ok)
            try:
                usage = response.json().get('usage')
                if usage:
                    metrics['usage_responses'] += 1
                    metrics['prompt_tokens'] += usage.get('prompt_tokens', 0)
                    metrics['completion_tokens'] += usage.get('completion_tokens', 0)
            except (ValueError, AttributeError):
                pass
        return response

    def retrieve(*args, **kwargs):
        rows = original_retrieve(*args, **kwargs)
        routes.append(rows)
        return rows

    started = time.perf_counter()
    row = {'number': case['number'], 'query': case['query'], 'expected': case['expected'],
           'expected_mode': case.get('expected_mode', 'all')}
    with patch.object(gms.requests, 'post', post), patch.object(engine, 'retrieve_candidates', retrieve):
        try:
            if retrieval_only:
                intent = engine.extract_general_intent(case['query'])
                if all(c.get('db_filter') for c in intent['conditions']):
                    pool = engine.retrieve_candidates(intent)
                    ids = [r[0].game_id for r in pool]
                elif hasattr(engine, 'prepare_candidate_pool') and not legacy:
                    pool, metadata = engine.prepare_candidate_pool(intent)
                    ids = metadata['candidate_ids']
                else:
                    original = engine.retrieve_candidates({**intent, 'lexical_only': True})
                    expanded = engine.retrieve_candidates(engine.expand_terms(intent, engine.search_json))
                    pool = engine.merge_candidate_routes(original, expanded)
                    ids = [r[0].game_id for r in pool]
                row['intent'] = intent
            else:
                raw = search_recommendations(case['query'], limit=10)
                row['raw_result'] = raw
                ids = raw.get('retrieval', {}).get('candidate_ids')
                if ids is None:
                    pool = engine.merge_candidate_routes(*routes[:2]) if len(routes) > 1 else routes[0]
                    ids = [r[0].game_id for r in pool]
                returned = [r['game_id'] for r in raw['results']]
                missing = sorted(set(case['expected']) - set(returned))
                if case.get('expected_mode') == 'constraints' or (case.get('expected_mode') == 'any' and set(case['expected']) & set(returned)):
                    missing = []
                row.update(returned_ids=returned, checked_count=raw['checked_count'],
                           forbidden_hits=sorted(set(case.get('forbidden', [])) & set(returned)),
                           final_expected_missing=missing)
            known = case['expected'] if case.get('expected_mode') != 'constraints' else []
            row['candidate_ids'] = ids
            row['expected_ranks'] = {str(pk): ids.index(pk) + 1 if pk in ids else None for pk in known}
            row['missing_at'] = {str(k): [pk for pk in known if pk not in ids[:k]] for k in (20, 30, 60, 100)}
            row['status'] = 'OK'
        except Exception as exc:
            row.update(status='ERROR', error_type=type(exc).__name__, error=str(exc))
    row['elapsed_seconds'] = round(time.perf_counter() - started, 3)
    row['metrics'] = metrics
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', required=True)
    parser.add_argument('--cases', default='all')
    parser.add_argument('--retrieval-only', action='store_true')
    parser.add_argument('--cold', action='store_true')
    parser.add_argument('--legacy-retrieval', action='store_true')
    parser.add_argument('--repeat', type=int, default=1)
    args = parser.parse_args()
    numbers = {int(n) for n in args.cases.split(',')} if args.cases != 'all' else None
    selected = [c for c in ALL_CASES if numbers is None or c['number'] in numbers]
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
    path = Path('evaluation_reports') / f'{stamp}_{args.stage}_benchmark.json'
    path.parent.mkdir(exist_ok=True)
    settings_override = {'SEARCH_WRITE_FEATURES': False}
    if args.cold:
        settings_override['SEARCH_CACHE_DIR'] = str(path.parent / f'.cache-{stamp}')
        settings_override['SEARCH_VERIFICATION_CACHE_DIR'] = str(path.parent / f'.verified-{stamp}')
    report = {'stage': args.stage, 'isolated_cold_cache': args.cold,
              'retrieval_only': args.retrieval_only,
              'limits': {name: getattr(settings, name, None) for name in (
                  'SEARCH_MAX_CANDIDATES', 'SEARCH_MAX_GMS_CALLS', 'SEARCH_MAX_INPUT_TOKENS',
                  'SEARCH_RANKING_RESERVE_TOKENS', 'SEARCH_TIMEOUT_SECONDS')},
              'code_sha256': hashlib.sha256(Path('recommendations/general_search.py').read_bytes()).hexdigest(),
              'records': []}
    print(path, flush=True)
    with override_settings(**settings_override):
        for repeat in range(args.repeat):
            for case in selected:
                row = measure(case, args.retrieval_only, args.legacy_retrieval)
                row['repeat'] = repeat
                report['records'].append(row)
                save(path, report)
                print(json.dumps({k:v for k,v in row.items() if k in ('number','repeat','status','metrics','elapsed_seconds','missing_at','checked_count','error')}, ensure_ascii=False), flush=True)
                if row['status'] == 'ERROR' and row['error_type'] not in ('ValueError', 'SearchConstraintError'):
                    return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
